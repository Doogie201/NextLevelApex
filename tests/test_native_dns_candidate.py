from __future__ import annotations

import base64
import importlib.util
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "native_dns_candidate", ROOT / "scripts/native_dns/candidate.py"
)
assert SPEC is not None and SPEC.loader is not None
candidate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(candidate)


def gravity_fixture(path: Path) -> None:
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE "group" (id INTEGER,enabled INTEGER);
            CREATE TABLE adlist (id INTEGER,enabled INTEGER,type INTEGER);
            CREATE TABLE adlist_by_group (adlist_id INTEGER,group_id INTEGER);
            CREATE TABLE gravity (domain TEXT,adlist_id INTEGER);
            CREATE TABLE domainlist (id INTEGER,type INTEGER,domain TEXT,enabled INTEGER);
            CREATE TABLE domainlist_by_group (domainlist_id INTEGER,group_id INTEGER);
            INSERT INTO "group" VALUES (0,1),(1,1),(2,0);
            INSERT INTO adlist VALUES (1,1,0),(2,0,0),(3,1,0);
            INSERT INTO adlist_by_group VALUES (1,0),(2,0),(3,1);
            INSERT INTO gravity VALUES ('blocked.example',1),('allowed.example',1),
              ('disabled.example',2),('other-group.example',3);
            INSERT INTO domainlist VALUES (1,0,'allowed.example',1),
              (2,1,'explicit.example',1),(3,1,'disabled-domain.example',0);
            INSERT INTO domainlist_by_group VALUES (1,0),(2,0),(3,0);
            """)


def test_export_respects_groups_disabled_lists_and_allow_precedence(tmp_path):
    path = tmp_path / "gravity.db"
    gravity_fixture(path)
    before = path.read_bytes()
    policy = candidate.export_policy(path, [0])
    assert policy["blocked"] == ["blocked.example", "explicit.example"]
    assert policy["allowed"] == ["allowed.example"]
    assert path.read_bytes() == before


@pytest.mark.parametrize("groups", [[], [2], [9], [0, 0]])
def test_export_refuses_unverified_groups(tmp_path, groups):
    path = tmp_path / "gravity.db"
    gravity_fixture(path)
    with pytest.raises(candidate.CandidateError):
        candidate.export_policy(path, groups)


def test_export_refuses_regex_in_selected_group(tmp_path):
    path = tmp_path / "gravity.db"
    gravity_fixture(path)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO domainlist VALUES (4,3,'(ads|track).*',1)")
        db.execute("INSERT INTO domainlist_by_group VALUES (4,0)")
    with pytest.raises(candidate.CandidateError, match="Regex/ABP"):
        candidate.export_policy(path, [0])


def test_export_refuses_live_wal(tmp_path):
    path = tmp_path / "gravity.db"
    gravity_fixture(path)
    Path(str(path) + "-wal").write_bytes(b"pending")
    with pytest.raises(candidate.CandidateError, match="standalone"):
        candidate.export_policy(path, [0])


def test_stamps_contain_fixed_address_and_authenticated_name():
    stamp = candidate.dot_stamp("1.1.1.1", "cloudflare-dns.com")
    encoded = stamp.removeprefix("sdns://")
    data = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    assert data == b"\x03" + bytes(8) + b"\x071.1.1.1\x00\x12cloudflare-dns.com"


def test_candidate_is_loopback_only_exact_and_has_no_plaintext_bootstrap():
    policy = {
        "schema": 1,
        "blocked": ["blocked.example"],
        "allowed": ["allowed.example"],
        "unsupported_rules": [],
    }
    config = candidate.build_config(policy, 16053, 18080)
    assert config["dns"]["bind_hosts"] == ["127.0.0.1"]
    assert config["dns"]["bootstrap_dns"] == []
    assert config["dns"]["local_ptr_upstreams"] == []
    assert config["dns"]["use_private_ptr_resolvers"] is False
    assert config["dns"]["hostsfile_enabled"] is False
    assert all(
        value.startswith("sdns://")
        for value in config["dns"]["upstream_dns"] + config["dns"]["fallback_dns"]
    )
    assert config["filters"] == []
    assert config["user_rules"] == ["blocked.example", "@@|allowed.example|"]
    assert config["filtering"]["protection_enabled"] is True
    assert config["dns"]["cache_ttl_min"] == 0


@pytest.mark.parametrize("port", [53, 5053, 15053, 53053, 65536])
def test_candidate_refuses_existing_runtime_or_privileged_ports(port):
    with pytest.raises(candidate.CandidateError):
        candidate.validate_port(port)


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/file",
        "https://evil.example/file",
        "https://user:password@github.com/file",
    ],
)
def test_download_refuses_transport_downgrade_and_unknown_hosts(url):
    with pytest.raises(candidate.CandidateError):
        candidate.validate_https_url(url)


def test_fetch_refuses_missing_verifier_before_network_or_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(candidate.shutil, "which", lambda _: None)
    destination = tmp_path / "release"
    with pytest.raises(candidate.CandidateError, match="GnuPG"):
        candidate.fetch_release(destination, "gpg")
    assert not destination.exists()

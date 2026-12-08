#!/usr/bin/env python3
"""Author an isolated native DNS candidate; never install or change system DNS."""

from __future__ import annotations

import argparse
import base64
import hashlib
import ipaddress
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

VERSION = "v1.0.2"
ASSET = "AdGuardHome_darwin_arm64.zip"
ARCHIVE_SHA256 = "f812cfa792abbefbd66aca1296e3b971afe6e980e0628bc89a5b046d41e9ca8b"
CHECKSUMS_SHA256 = "02527874affc68ce07b1833c1eddae397542f1deff6a7ea25cbf0e76305e1e15"
SIGNER = "28645AC9776EC4C00BCE2AFC0FE641E7235E2EC6"
KEY_SHA256 = "f7d2a107c4e258f5451002e94ea6ea61aeaa622dbfab03f9f393642915c2fd22"
RELEASE_URL = f"https://github.com/AdguardTeam/AdGuardHome/releases/download/{VERSION}"
KEY_URL = f"https://keys.openpgp.org/vks/v1/by-fingerprint/{SIGNER}"
HTTPS_HOSTS = {"github.com", "release-assets.githubusercontent.com", "keys.openpgp.org"}
RESERVED_PORTS = {53, 5053, 15053, 53053}
DOMAIN = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\.)*[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\Z"
)


class CandidateError(ValueError):
    """A candidate safety or parity requirement was not met."""


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def normalize_domain(value: str) -> str:
    name = value.strip().rstrip(".").lower()
    if not DOMAIN.fullmatch(name):
        raise CandidateError("Unsupported non-literal domain in policy snapshot")
    return name


def dot_stamp(address: str, tls_name: str) -> str:
    """Encode a fixed-IP, authenticated DoT stamp without bootstrap resolvers."""
    ip = ipaddress.ip_address(address)
    if not ip.is_global:
        raise CandidateError("Encrypted upstream IP must be public")
    name = normalize_domain(tls_name)
    addr = f"[{ip}]" if ip.version == 6 else str(ip)
    addr_bytes, name_bytes = addr.encode("ascii"), name.encode("ascii")
    # No informal privacy assertions; empty certificate pins use normal PKI.
    data = b"\x03" + bytes(8) + bytes([len(addr_bytes)]) + addr_bytes
    data += b"\x00" + bytes([len(name_bytes)]) + name_bytes
    return "sdns://" + base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def validate_port(port: int) -> None:
    if not 1024 <= port <= 65535 or port in RESERVED_PORTS:
        raise CandidateError("Candidate requires an unused, non-production high port")


def export_policy(database: Path, groups: list[int]) -> dict[str, Any]:
    """Read a quiescent gravity snapshot using explicit effective client groups.

    Unsupported regex/ABP policies are refused.  A snapshot is required because
    immutable SQLite reads must not ignore a live WAL or a concurrent writer.
    """
    database = database.resolve(strict=True)
    if Path(str(database) + "-wal").exists():
        raise CandidateError(
            "Supply a consistent standalone SQLite backup, not a live WAL database"
        )
    if not groups or len(set(groups)) != len(groups) or any(g < 0 for g in groups):
        raise CandidateError("Explicit, unique effective client group IDs are required")
    source_hash = sha256(database)
    uri = database.as_uri() + "?mode=ro&immutable=1"
    with sqlite3.connect(uri, uri=True) as db:
        db.execute("PRAGMA query_only=ON")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required = {
            "group",
            "adlist",
            "adlist_by_group",
            "gravity",
            "domainlist",
            "domainlist_by_group",
        }
        if not required <= tables:
            raise CandidateError("Unsupported gravity schema: required policy/group tables absent")
        marks = ",".join("?" for _ in groups)
        active = {
            row[0]
            for row in db.execute(
                f'SELECT id FROM "group" WHERE enabled=1 AND id IN ({marks})', groups
            )
        }
        if active != set(groups):
            raise CandidateError("Every supplied effective client group must exist and be enabled")
        entries = list(
            db.execute(
                "SELECT DISTINCT d.type,d.domain FROM domainlist d "
                "JOIN domainlist_by_group m ON m.domainlist_id=d.id "
                f"WHERE d.enabled=1 AND m.group_id IN ({marks})",
                groups,
            )
        )
        if any(kind not in (0, 1) for kind, _ in entries):
            raise CandidateError(
                "Regex/ABP domain rules require explicit semantic parity work; refusing export"
            )
        columns = {row[1] for row in db.execute("PRAGMA table_info(adlist)")}
        type_clause = "AND a.type=0 " if "type" in columns else ""
        gravity = {
            normalize_domain(row[0])
            for row in db.execute(
                "SELECT DISTINCT v.domain FROM gravity v JOIN adlist a ON a.id=v.adlist_id "
                "JOIN adlist_by_group m ON m.adlist_id=a.id "
                f"WHERE a.enabled=1 {type_clause}AND m.group_id IN ({marks})",
                groups,
            )
        }
        allowed = {normalize_domain(domain) for kind, domain in entries if kind == 0}
        denied = {normalize_domain(domain) for kind, domain in entries if kind == 1}
        if "type" in columns:
            allow_adlists = db.execute(
                "SELECT COUNT(*) FROM adlist a JOIN adlist_by_group m ON m.adlist_id=a.id "
                f"WHERE a.enabled=1 AND a.type=1 AND m.group_id IN ({marks})",
                groups,
            ).fetchone()[0]
            if allow_adlists:
                if "antigravity" not in tables:
                    raise CandidateError("Enabled allow adlists require an antigravity snapshot")
                allowed.update(
                    normalize_domain(row[0])
                    for row in db.execute(
                        "SELECT DISTINCT v.domain FROM antigravity v "
                        "JOIN adlist a ON a.id=v.adlist_id "
                        "JOIN adlist_by_group m ON m.adlist_id=a.id "
                        f"WHERE a.enabled=1 AND a.type=1 AND m.group_id IN ({marks})",
                        groups,
                    )
                )
    if sha256(database) != source_hash:
        raise CandidateError("Gravity snapshot changed during export")
    return {
        "schema": 1,
        "qualification": "candidate-only; live Pi-hole differential parity still required",
        "source_sha256": source_hash,
        "effective_groups": sorted(groups),
        "blocked": sorted((gravity | denied) - allowed),
        "allowed": sorted(allowed),
        "unsupported_rules": [],
    }


def build_config(policy: dict[str, Any], dns_port: int, web_port: int) -> dict[str, Any]:
    validate_port(dns_port)
    validate_port(web_port)
    if dns_port == web_port:
        raise CandidateError("DNS and web ports must differ")
    if policy.get("schema") != 1 or policy.get("unsupported_rules") != []:
        raise CandidateError("Unsupported or incomplete policy snapshot")
    blocked = sorted({normalize_domain(name) for name in policy["blocked"]})
    allowed = sorted({normalize_domain(name) for name in policy["allowed"]})
    if set(blocked) & set(allowed):
        raise CandidateError("Policy snapshot contains conflicting exact decisions")
    primary = dot_stamp("1.1.1.1", "cloudflare-dns.com")
    fallback = dot_stamp("185.222.222.222", "dot.sb")
    return {
        "schema_version": 35,
        "http": {"address": f"127.0.0.1:{web_port}", "pprof": {"enabled": False}},
        "users": [],
        "dns": {
            "bind_hosts": ["127.0.0.1"],
            "port": dns_port,
            "serve_plain_dns": True,
            "allowed_clients": ["127.0.0.1"],
            "upstream_dns": [primary],
            "fallback_dns": [fallback],
            "bootstrap_dns": [],
            "upstream_mode": "load_balance",
            "upstream_timeout": "1s",
            "use_private_ptr_resolvers": False,
            "local_ptr_upstreams": [],
            "hostsfile_enabled": False,
            "ratelimit": 0,
            "max_goroutines": 300,
            "cache_enabled": True,
            "cache_size": 4194304,
            "cache_ttl_min": 0,
            "cache_ttl_max": 86400,
            "cache_optimistic": False,
            "enable_dnssec": True,
        },
        "filtering": {
            "protection_enabled": True,
            "filtering_enabled": True,
            "blocking_mode": "null_ip",
            "blocked_response_ttl": 2,
            "safebrowsing_enabled": False,
            "parental_enabled": False,
            "safe_search": {"enabled": False},
        },
        "filters": [],
        "whitelist_filters": [],
        "user_rules": blocked + [f"@@|{name}|" for name in allowed],
        "clients": {
            "persistent": [],
            "runtime_sources": {
                "whois": False,
                "arp": False,
                "rdns": False,
                "dhcp": False,
                "hosts": False,
            },
        },
        "querylog": {"enabled": False},
        "statistics": {"enabled": False},
        "dhcp": {"enabled": False},
        "tls": {"enabled": False},
        "log": {"enabled": True, "verbose": False, "max_size": 5, "max_backups": 2},
    }


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Any:
        validate_https_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def validate_https_url(url: str) -> None:
    parsed = urllib.parse.urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in HTTPS_HOSTS
        or parsed.username
        or parsed.password
    ):
        raise CandidateError("Download must stay on the explicitly trusted HTTPS hosts")


def download(url: str, destination: Path, expected_hash: str, limit: int) -> None:
    validate_https_url(url)
    opener = urllib.request.build_opener(HTTPSRedirect())
    request = urllib.request.Request(
        url, headers={"User-Agent": "NextLevelApex-native-candidate/1"}
    )
    with opener.open(request, timeout=30) as response, destination.open("xb") as output:
        written = 0
        while chunk := response.read(65536):
            written += len(chunk)
            if written > limit:
                raise CandidateError("Release download exceeds pinned size bound")
            output.write(chunk)
    if sha256(destination) != expected_hash:
        raise CandidateError("Release download digest differs from its reviewed pin")


def verify_signature(binary: Path, signature: Path, key: Path, gpg: str) -> None:
    if sha256(key) != KEY_SHA256:
        raise CandidateError("Signing key body differs from reviewed pin")
    with tempfile.TemporaryDirectory(prefix="nla-gpg-") as directory:
        common = [gpg, "--no-options", "--homedir", directory, "--batch", "--no-auto-key-retrieve"]
        shown = subprocess.run(
            [*common, "--with-colons", "--show-keys", str(key)],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        fingerprints = [
            line.split(":")[9] for line in shown.stdout.splitlines() if line.startswith("fpr:")
        ]
        if not fingerprints or fingerprints[0] != SIGNER:
            raise CandidateError("Signing key primary fingerprint mismatch")
        subprocess.run([*common, "--import", str(key)], capture_output=True, check=True, timeout=20)
        checked = subprocess.run(
            [*common, "--status-fd", "1", "--verify", str(signature), str(binary)],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        valid = [
            line.split()
            for line in checked.stdout.splitlines()
            if line.startswith("[GNUPG:] VALIDSIG ")
        ]
        if len(valid) != 1 or SIGNER not in (valid[0][2], valid[0][-1]):
            raise CandidateError(
                "Binary signature does not authenticate the pinned AdGuard signing key"
            )


def fetch_release(
    destination: Path, gpg: str, verifier_python: str | None = None
) -> dict[str, str]:
    if not shutil.which(gpg) and not verifier_python:
        raise CandidateError(
            "GnuPG or an isolated PGPy verifier is required; verification cannot be bypassed"
        )
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    archive, checksums, key = (
        destination / ASSET,
        destination / "checksums.txt",
        destination / "adguard-signing-key.asc",
    )
    download(f"{RELEASE_URL}/{ASSET}", archive, ARCHIVE_SHA256, 13000000)
    download(f"{RELEASE_URL}/checksums.txt", checksums, CHECKSUMS_SHA256, 10000)
    expected_line = f"{ARCHIVE_SHA256}  ./{ASSET}"
    if expected_line not in checksums.read_text().splitlines():
        raise CandidateError("Release checksum manifest does not contain the reviewed asset")
    download(KEY_URL, key, KEY_SHA256, 100000)
    binary, signature = destination / "AdGuardHome", destination / "AdGuardHome.sig"
    with zipfile.ZipFile(archive) as package:
        for name, output in (
            ("AdGuardHome/AdGuardHome", binary),
            ("AdGuardHome/AdGuardHome.sig", signature),
        ):
            info = package.getinfo(name)
            if info.file_size > 50000000 or info.is_dir():
                raise CandidateError("Unexpected release member")
            output.write_bytes(package.read(info))
    if verifier_python:
        subprocess.run(
            [
                verifier_python,
                str(Path(__file__).with_name("verify_release.py")),
                str(binary),
                str(signature),
                str(key),
            ],
            check=True,
            timeout=30,
        )
    else:
        verify_signature(binary, signature, key, gpg)
    binary.chmod(0o700)
    evidence = {
        "version": VERSION,
        "archive_sha256": ARCHIVE_SHA256,
        "binary_sha256": sha256(binary),
        "signing_primary_fingerprint": SIGNER,
        "qualification": "candidate only; not deployment-qualified",
    }
    if verifier_python:
        evidence["verifier"] = "isolated PGPy; pinned primary key and detached signature"
        evidence["verifier_limitations"] = (
            "PGPy does not implement automatic self-signature, revocation or key-flag validation; exact pinned primary key and attached revocations checked"
        )
    write_json(destination / "verification.json", evidence)
    return evidence


def write_json(path: Path, value: dict[str, Any]) -> None:
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, indent=2, sort_keys=True)
        output.write("\n")
    path.chmod(0o600)


def main(argv: list[str] | None = None) -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    export = actions.add_parser(
        "export", help="Read a standalone gravity backup; never contacts Pi-hole"
    )
    export.add_argument("--gravity-snapshot", type=Path, required=True)
    export.add_argument("--group", type=int, action="append", required=True)
    export.add_argument("--output", type=Path, required=True)
    author = actions.add_parser(
        "author", help="Write high-port candidate config; does not start it"
    )
    author.add_argument("--policy", type=Path, required=True)
    author.add_argument("--output", type=Path, required=True)
    author.add_argument("--dns-port", type=int, default=16053)
    author.add_argument("--web-port", type=int, default=18080)
    fetch = actions.add_parser(
        "fetch", help="Download and authenticate the pinned release; never execute"
    )
    fetch.add_argument("--output-dir", type=Path, required=True)
    fetch.add_argument("--gpg", default="gpg")
    fetch.add_argument(
        "--verifier-python",
        help="Isolated interpreter with reviewed, hash-pinned PGPy dependencies",
    )
    args = parser.parse_args(argv)
    try:
        if args.action == "export":
            policy = export_policy(args.gravity_snapshot, args.group)
            write_json(args.output, policy)
            print(
                json.dumps(
                    {
                        "blocked": len(policy["blocked"]),
                        "allowed": len(policy["allowed"]),
                        "qualification": policy["qualification"],
                    }
                )
            )
        elif args.action == "author":
            policy = json.loads(args.policy.read_text(encoding="utf-8"))
            write_json(args.output, build_config(policy, args.dns_port, args.web_port))
            print("Auth-disabled loopback candidate authored; not started or deployment-qualified")
        else:
            print(json.dumps(fetch_release(args.output_dir, args.gpg, args.verifier_python)))
    except (
        CandidateError,
        OSError,
        sqlite3.Error,
        subprocess.SubprocessError,
        KeyError,
        ValueError,
    ) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "dns_root_update", ROOT / "scripts/apply_dns_root_update.py"
)
assert SPEC and SPEC.loader
updater = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(updater)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def expanded_pf_policy() -> list[str]:
    return [
        line.replace("{ tcp udp }", protocol).replace("port ", "port = ")
        for line in updater.PF_POLICY.splitlines()
        for protocol in ("tcp", "udp")
    ]


MAIN_FILTER_RULES = f'anchor "{updater.ANCHOR}" all\nanchor "com.apple/*" all\n'


def manifest_fixture() -> tuple[dict, dict[str, bytes], dict[str, bytes]]:
    policy = updater.PF_POLICY.encode()
    before = {
        "frontdoor": b"# original root Corefile\n",
        "pf_anchor": b"# original anchor\n" + policy + b"\n",
        "pf_guard": b"#!/bin/sh\n# original guard\n",
        "pf_enable": b"#!/bin/sh\n# original enable guard\n",
    }
    after = {
        "frontdoor": (ROOT / "assets/coredns/Corefile-frontdoor").read_bytes(),
        "pf_anchor": b"# corrected explanatory comments\n" + policy + b"\n",
        "pf_guard": b"#!/bin/sh\nexpected_policy='" + policy + b"'\ntrue\n",
        "pf_enable": b"#!/bin/sh\nexpected_policy='" + policy + b"'\ntrue\n",
    }
    manifest = {
        "version": 1,
        "installer_sha256": digest(b"installer"),
        "files": {
            key: {
                "target": name,
                "mode": mode,
                "asset": asset,
                "before_sha256": digest(before[key]),
                "after_sha256": digest(after[key]),
            }
            for key, (name, mode, asset) in updater.TARGETS.items()
        },
        "protected": {name: digest(b"protected\n") for name in updater.PROTECTED},
    }
    return manifest, before, after


@pytest.fixture
def transaction(tmp_path: Path, monkeypatch):
    manifest, before, after = manifest_fixture()
    for key, (name, mode, _) in updater.TARGETS.items():
        path = tmp_path / name.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(before[key])
        path.chmod(mode)
    for name in updater.PROTECTED:
        path = tmp_path / name.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"protected\n")
        path.chmod(0o644)
    for name, data, mode in (
        (updater.BINARY, b"binary", 0o555),
        (updater.TOKEN, b"1234\n", 0o600),
        (updater.LOCK, b"", 0o600),
    ):
        path = tmp_path / name.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(mode)
    backup = tmp_path / updater.BACKUPS.lstrip("/")
    backup.mkdir(parents=True, exist_ok=True)
    backup.chmod(0o700)
    monkeypatch.setattr(updater, "BINARY_SHA256", digest(b"binary"))
    monkeypatch.setattr(updater.time, "sleep", lambda _: None)
    calls = []
    expanded = "\n".join(expanded_pf_policy())

    def runner(args, timeout=15):
        calls.append(args)
        if args[:3] == ["/sbin/pfctl", "-s", "info"]:
            return "Status: Enabled\nmemory 1030\n"
        if args[:3] == ["/sbin/pfctl", "-s", "References"]:
            return "Token: 1234\n"
        if args == ["/sbin/pfctl", "-sr"]:
            return MAIN_FILTER_RULES
        if "-vnf" in args or "-sr" in args:
            return expanded
        if args[0] == "/usr/bin/dig":
            address = "0.0.0.0" if "doubleclick.net" in args else "93.184.216.34"
            return f";; status: NOERROR,\nexample.com. 60 IN A {address}\n"
        if args[:2] == ["/bin/launchctl", "print"]:
            return f"state = running\npid = 4242\n{updater.BINARY}\n{updater.TARGETS['frontdoor'][0]}\n"
        if args[:2] == ["/bin/launchctl", "kickstart"]:
            return "4242\n"
        return ""

    encoded = json.dumps(manifest).encode()
    update = updater.RootUpdate(
        manifest,
        after,
        encoded,
        digest(encoded),
        root=tmp_path,
        runner=runner,
        owner=os.getuid(),
        group=os.getgid(),
    )
    return update, before, after, calls


def assert_preimage(update, before):
    for key, (name, mode, _) in updater.TARGETS.items():
        path = update.path(name)
        assert path.read_bytes() == before[key]
        assert path.stat().st_mode & 0o777 == mode
    for name in updater.PROTECTED:
        assert update.path(name).read_bytes() == b"protected\n"
    assert update.path(updater.TOKEN).read_bytes() == b"1234\n"


def test_success_changes_only_allowlisted_files_and_preserves_pf_owner(transaction):
    update, _, after, calls = transaction
    backup = update.apply()
    for key, (name, _, _) in updater.TARGETS.items():
        assert update.path(name).read_bytes() == after[key]
    assert json.loads((backup / "journal.json").read_text())["status"] == "applied"
    assert ["/bin/launchctl", "kickstart", "-k", "-p", updater.JOB] in calls
    assert not any(arg in ("-E", "-d", "-X") for cmd in calls for arg in cmd)
    assert not any(cmd[:3] == ["/sbin/pfctl", "-f", "/etc/pf.conf"] for cmd in calls)
    assert update.path(updater.TOKEN).read_bytes() == b"1234\n"


def test_durable_recovery_receipt_precedes_first_live_write(transaction, capsys):
    update, before, _, _ = transaction
    original = update.atomic_write
    observed = False

    def inspect(path, data, mode):
        nonlocal observed
        if not observed and path == update.path(updater.TARGETS["pf_guard"][0]):
            observed = True
            assert update.backup is not None
            assert f"PREPARED backup={update.backup}\n" in capsys.readouterr().out
            journal = json.loads((update.backup / "journal.json").read_text())
            assert journal["status"] == "applying"
            for key, (_, _, asset) in updater.TARGETS.items():
                assert (update.backup / ("before-" + asset)).read_bytes() == before[key]
        return original(path, data, mode)

    update.atomic_write = inspect
    update.apply()
    assert observed


def test_interrupted_transaction_grants_rollback_its_own_deadline(transaction):
    update, before, _, _ = transaction
    original = update.atomic_write
    interrupted = False
    resets = []
    update.reset_rollback_deadline = lambda: resets.append("rollback deadline")

    def inject(path, data, mode):
        nonlocal interrupted
        if not interrupted and path == update.path(updater.TARGETS["frontdoor"][0]):
            interrupted = True
            raise InterruptedError("transaction deadline")
        return original(path, data, mode)

    update.atomic_write = inject
    with pytest.raises(InterruptedError, match="transaction deadline"):
        update.apply()
    assert resets == ["rollback deadline"]
    assert_preimage(update, before)
    assert json.loads((update.backup / "journal.json").read_text())["status"] == "rolled_back"


def test_restart_waits_for_replacement_pid_and_listener_after_lost_initial_packet(transaction):
    update, _, _, _ = transaction
    original = update.runner
    job_checks = 0
    udp_checks = 0

    def runner(args, timeout=15):
        nonlocal job_checks, udp_checks
        if args[:2] == ["/bin/launchctl", "kickstart"]:
            return "5151\n"
        if args[:2] == ["/bin/launchctl", "print"]:
            job_checks += 1
            state = original(args, timeout)
            return state if job_checks == 1 else state.replace("4242", "5151")
        if args[0] == "/usr/bin/dig":
            udp_checks += 1
            if udp_checks == 1:
                raise updater.Refused("first startup packet was sent before socket binding")
        return original(args, timeout)

    update.runner = runner
    update.reload(["frontdoor"])
    assert job_checks == 3
    assert udp_checks == 2


def test_readiness_deadline_rolls_back_without_accepting_old_process(transaction, monkeypatch):
    update, before, _, _ = transaction
    original = update.runner
    starts = 0
    elapsed = 0.0

    def monotonic():
        nonlocal elapsed
        elapsed += 5
        return elapsed

    def runner(args, timeout=15):
        nonlocal starts
        if args[:2] == ["/bin/launchctl", "kickstart"]:
            starts += 1
            return "5151\n" if starts == 1 else "4242\n"
        return original(args, timeout)

    monkeypatch.setattr(updater.time, "monotonic", monotonic)
    update.runner = runner
    with pytest.raises(updater.Refused, match="readiness deadline"):
        update.apply()
    assert starts == 2
    assert_preimage(update, before)
    assert json.loads((update.backup / "journal.json").read_text())["status"] == "rolled_back"


@pytest.mark.parametrize("pid_output", ["", "0\n", "123\n456\n", "not a PID\n"])
def test_restart_rejects_missing_or_ambiguous_replacement_identity(transaction, pid_output):
    update, _, _, _ = transaction
    update.runner = lambda args, **kwargs: pid_output
    with pytest.raises(updater.Refused, match="replacement process identity"):
        update.reload(["frontdoor"])


@pytest.mark.parametrize("failed_key", list(updater.TARGETS))
def test_failed_atomic_swap_restores_every_exact_preimage(transaction, failed_key):
    update, before, _, _ = transaction
    original = update.atomic_write
    failed = False

    def inject(path, data, mode):
        nonlocal failed
        if not failed and path == update.path(updater.TARGETS[failed_key][0]):
            failed = True
            raise OSError("injected target write failure")
        return original(path, data, mode)

    update.atomic_write = inject
    with pytest.raises(OSError, match="injected"):
        update.apply()
    assert_preimage(update, before)
    assert json.loads((update.backup / "journal.json").read_text())["status"] == "rolled_back"


def test_failed_filtering_postcondition_restores_files_and_service(transaction):
    update, before, _, calls = transaction
    original = update.behavior_proof
    count = 0

    def fail_after_swap():
        nonlocal count
        count += 1
        if count == 2:
            raise updater.Refused("filtering failed")
        return original()

    update.behavior_proof = fail_after_swap
    with pytest.raises(updater.Refused, match="filtering failed"):
        update.apply()
    assert_preimage(update, before)
    assert calls.count(["/bin/launchctl", "kickstart", "-k", "-p", updater.JOB]) == 2


def test_root_preimage_drift_is_refused_before_backup_or_service_mutation(transaction):
    update, _, _, calls = transaction
    update.path(updater.TARGETS["frontdoor"][0]).write_bytes(b"unrelated edit")
    with pytest.raises(updater.Refused, match="preimage changed"):
        update.apply()
    assert update.backup is None
    assert not any("kickstart" in cmd or "-f" in cmd for cmd in calls)


def test_symlinked_root_target_is_refused(transaction):
    update, _, _, _ = transaction
    path = update.path(updater.TARGETS["frontdoor"][0])
    target = path.with_name("unrelated")
    path.rename(target)
    path.symlink_to(target)
    with pytest.raises(updater.Refused, match="unsafe root file"):
        update.apply()
    assert target.read_bytes() == b"# original root Corefile\n"


def test_manifest_cannot_expand_privileged_write_scope():
    manifest, _, _ = manifest_fixture()
    manifest["files"]["frontdoor"]["target"] = "/etc/sudoers"
    encoded = json.dumps(manifest).encode()
    with pytest.raises(updater.Refused, match="outside the allowlist"):
        updater.parse_manifest(encoded, digest(encoded))


def test_duplicate_manifest_keys_and_unreviewed_digest_are_refused():
    with pytest.raises(updater.Refused, match="duplicate JSON key"):
        encoded = b'{"version":1,"version":1}'
        updater.parse_manifest(encoded, digest(encoded))
    with pytest.raises(updater.Refused, match="reviewed SHA-256"):
        updater.parse_manifest(b"{}", "0" * 64)


def test_stored_backup_restores_exact_preimage_and_rejects_wrong_installer(transaction):
    update, before, _, _ = transaction
    backup = update.apply()
    canonical = updater.BACKUPS + "/" + backup.name
    with pytest.raises(updater.Refused, match="installer differs"):
        updater.restore_backup(
            canonical,
            update.manifest_hash,
            b"wrong",
            root=update.root,
            runner=update.runner,
            owner=os.getuid(),
            group=os.getgid(),
        )
    updater.restore_backup(
        canonical,
        update.manifest_hash,
        b"installer",
        root=update.root,
        runner=update.runner,
        owner=os.getuid(),
        group=os.getgid(),
    )
    assert_preimage(update, before)
    assert json.loads((backup / "journal.json").read_text())["status"] == "rolled_back"


def test_rollback_path_cannot_escape_root_private_backup_set():
    with pytest.raises(updater.Refused, match="canonical root-private backup"):
        updater.restore_backup("/tmp/attacker", "0" * 64, b"installer")


@pytest.mark.parametrize(
    "rules",
    [
        "",
        'anchor "com.apple/*" all\n',
        f'anchor "com.apple/*" all\nanchor "{updater.ANCHOR}" all\n',
        MAIN_FILTER_RULES + f'anchor "{updater.ANCHOR}" all\n',
        f'anchor "{updater.ANCHOR}" on en0 all\nanchor "com.apple/*" all\n',
        f'anchor "{updater.ANCHOR}" all\n',
        MAIN_FILTER_RULES + f'anchor "{updater.ANCHOR}-unexpected" all\n',
        'pass out quick all\n' + MAIN_FILTER_RULES,
    ],
)
def test_preflight_refuses_detached_duplicate_conditional_or_late_parent_hook(transaction, rules):
    update, _, _, calls = transaction
    original = update.runner

    def runner(args, timeout=15):
        if args == ["/sbin/pfctl", "-sr"]:
            return rules
        return original(args, timeout=timeout)

    update.runner = runner
    with pytest.raises(updater.Refused, match="main PF DNS attachment"):
        update.apply()
    assert update.backup is None
    assert not any("kickstart" in command or "-f" in command for command in calls)


def test_parent_attachment_accepts_preceding_apple_scrub_anchors():
    updater.verify_pf_main_attachment(
        'scrub-anchor "com.apple/*" all fragment reassemble\n' + MAIN_FILTER_RULES
    )


@pytest.mark.parametrize("phase", ["postapply", "rollback"])
def test_parent_attachment_is_checked_after_apply_and_during_rollback(transaction, phase):
    update, before, _, _ = transaction
    original = update.runner
    main_reads = 0
    proofs = 0
    original_proof = update.behavior_proof

    def runner(args, timeout=15):
        nonlocal main_reads
        if args == ["/sbin/pfctl", "-sr"]:
            main_reads += 1
            if main_reads == (2 if phase == "postapply" else 3):
                return 'anchor "com.apple/*" all\n'
        return original(args, timeout=timeout)

    def proof():
        nonlocal proofs
        proofs += 1
        if phase == "rollback" and proofs == 2:
            raise updater.Refused("injected behavior failure after PF verification")
        return original_proof()

    update.runner = runner
    update.behavior_proof = proof
    with pytest.raises(updater.Refused, match="main PF DNS attachment"):
        update.apply()
    assert main_reads == 3
    assert_preimage(update, before)
    expected = "rolled_back" if phase == "postapply" else "rollback_failed"
    assert json.loads((update.backup / "journal.json").read_text())["status"] == expected


@pytest.mark.parametrize(
    "rules",
    [
        lambda rows: [rows[-1], *rows[:-1]],
        lambda rows: [*rows, rows[0]],
        lambda rows: [rows[0], rows[0], *rows[2:]],
        lambda rows: [*rows[:8], rows[8], rows[8], *rows[10:]],
        lambda rows: rows[:-1],
        lambda rows: [row.replace("no state", "keep state") for row in rows],
    ],
    ids=[
        "block-before-pass",
        "extra",
        "duplicate-pass",
        "duplicate-block",
        "missing",
        "changed-state",
    ],
)
def test_preflight_refuses_reordered_extra_duplicate_or_changed_child_rules(transaction, rules):
    update, _, _, calls = transaction
    original = update.runner

    def runner(args, timeout=15):
        if args == ["/sbin/pfctl", "-a", updater.ANCHOR, "-sr"]:
            return "\n".join(rules(expanded_pf_policy()))
        return original(args, timeout=timeout)

    update.runner = runner
    with pytest.raises(updater.Refused, match="child PF rules"):
        update.apply()
    assert update.backup is None
    assert not any("kickstart" in command or "-f" in command for command in calls)


def test_optimizer_may_reorder_only_within_pass_and_block_sets(transaction):
    update, _, _, _ = transaction
    original = update.runner
    rows = expanded_pf_policy()
    reordered = "\n".join([*reversed(rows[:8]), *reversed(rows[8:])])

    def runner(args, timeout=15):
        if args == ["/sbin/pfctl", "-a", updater.ANCHOR, "-sr"]:
            return reordered
        return original(args, timeout=timeout)

    update.runner = runner
    backup = update.apply()
    assert json.loads((backup / "journal.json").read_text())["status"] == "applied"

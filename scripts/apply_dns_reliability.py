#!/usr/bin/env python3
"""Activate an externally hash-pinned DNS reliability bundle under its lease."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

LABELS = ("com.nextlevelapex.dns-selfheal", "com.nextlevelapex.dns-health")
PYTHON = "/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/bin/python3.9"
SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
# Both launcher and lease child verify and execute the same captured bytes.
# No hash-then-reopen execution of the user-owned coordinator is permitted.
COORDINATOR_LOADER = r'''
import hashlib, os, stat, sys
path, expected = sys.argv[1:3]
fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
with os.fdopen(fd, "rb") as source:
    meta = os.fstat(source.fileno())
    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > 2000000:
        raise SystemExit("Unsafe coordinator file")
    data = source.read(2000001)
if len(data) > 2000000 or hashlib.sha256(data).hexdigest() != expected:
    raise SystemExit("Coordinator hash mismatch")
sys.argv = [path] + sys.argv[3:]
exec(compile(data, path, "exec"), {
    "__name__": "__main__", "__file__": path,
    "VERIFIED_COORDINATOR_SHA256": expected,
})
'''.strip()


def read_regular(path: Path, limit: int = 2_000_000) -> tuple[bytes, int]:
    """Read through stable directory FDs, rejecting symlinks and special files."""
    if not path.is_absolute() or ".." in path.parts:
        raise RuntimeError("Expected an absolute path without parent traversal")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open("/", directory_flags)
    try:
        for part in path.parts[1:-1]:
            following = os.open(part, directory_flags, dir_fd=directory)
            os.close(directory)
            directory = following
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "rb") as source:
        metadata = os.fstat(source.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or metadata.st_size > limit:
            raise RuntimeError("Unsafe input file: " + str(path))
        data = source.read(limit + 1)
        if len(data) > limit:
            raise RuntimeError("Input exceeds size budget: " + str(path))
        return data, stat.S_IMODE(metadata.st_mode)


def digest(path: Path) -> str:
    return hashlib.sha256(read_regular(path)[0]).hexdigest()


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise RuntimeError("Duplicate plan key: " + key)
        result[key] = value
    return result


def user_targets(home: Path) -> set[Path]:
    base = home / "Library/Application Support/NextLevelApex"
    return {
        *(
            base / "bin" / name
            for name in (
                "dns-stack-healthcheck.sh",
                "dns-stack-selfheal.sh",
                "nextlevelapex-dns-cutover-lease.sh",
                "nextlevelapex-dns-process-supervisor.sh",
            )
        ),
        *(home / "Library/LaunchAgents" / (label + ".plist") for label in LABELS),
        base / "coredns/Corefile",
    }


def validate_bundle(
    bundle: Path, expected_plan_sha256: str
) -> tuple[dict[str, Any], dict[Path, tuple[bytes, int]]]:
    if not SHA_RE.fullmatch(expected_plan_sha256):
        raise RuntimeError("A reviewed external plan SHA-256 is required")
    data, _ = read_regular(bundle / "user-plan.json")
    if hashlib.sha256(data).hexdigest() != expected_plan_sha256:
        raise RuntimeError("Reviewed plan hash mismatch")
    plan = json.loads(data, object_pairs_hook=_unique_keys)
    if not isinstance(plan, dict) or set(plan) != {
        "manifest_sha256",
        "installer_sha256",
        "user_preimages",
        "bundle_hashes",
    }:
        raise RuntimeError("Unexpected plan schema; root command arguments are not accepted")
    if not all(
        isinstance(plan[key], str) and SHA_RE.fullmatch(plan[key])
        for key in ("manifest_sha256", "installer_sha256")
    ):
        raise RuntimeError("Invalid reviewed root hashes")
    hashes = plan["bundle_hashes"]
    if not isinstance(hashes, dict) or not hashes:
        raise RuntimeError("Missing bundle hashes")
    required = {
        "manifest.json": plan["manifest_sha256"],
        "apply_dns_root_update.py": plan["installer_sha256"],
    }
    if any(hashes.get(name) != expected for name, expected in required.items()):
        raise RuntimeError("Root program/manifest pins differ from bundle hashes")
    for relative, expected in hashes.items():
        if not isinstance(relative, str):
            raise RuntimeError("Invalid bundle path")
        path = Path(relative)
        if (
            path.is_absolute()
            or ".." in path.parts
            or str(path) != relative
            or not isinstance(expected, str)
            or not SHA_RE.fullmatch(expected)
            or digest(bundle / path) != expected
        ):
            raise RuntimeError("Reviewed bundle drift: " + str(relative))
    preimages = plan["user_preimages"]
    if not isinstance(preimages, dict) or set(preimages) != {
        str(path) for path in user_targets(Path.home())
    }:
        raise RuntimeError("User preimage targets differ from the fixed install scope")
    snapshots = {}
    for target, expected in preimages.items():
        path = Path(target)
        data, mode = read_regular(path)
        if not isinstance(expected, str) or hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError("User preimage changed: " + target)
        snapshots[path] = (data, mode)
    return plan, snapshots


def root_arguments(bundle: Path, plan: dict[str, Any], *, backup: str | None = None) -> list[str]:
    # The externally pinned plan contributes data hashes, never executable code.
    # Root copies the program as DATA and verifies its root-private snapshot.
    program_hash, manifest_hash = plan["installer_sha256"], plan["manifest_sha256"]
    if not all(SHA_RE.fullmatch(value) for value in (program_hash, manifest_hash)):
        raise RuntimeError("Invalid root bootstrap hashes")
    bootstrap = f'''set -eu
PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH
unset ENV BASH_ENV CDPATH PERL5LIB PERL5OPT PYTHONPATH PYTHONHOME
bundle=$1
mode=$2
private=$(/usr/bin/mktemp -d /private/var/run/nla-dns-installer.XXXXXXXX)
trap '/bin/rm -rf "$private"' EXIT HUP INT TERM
/usr/bin/install -o root -g wheel -m 700 "$bundle/apply_dns_root_update.py" "$private/apply.py"
actual=$(/usr/bin/shasum -a 256 "$private/apply.py" | /usr/bin/awk '{{print $1}}')
[ "$actual" = "{program_hash}" ] || {{ echo 'Installer hash mismatch' >&2; exit 73; }}
case "$mode" in
apply) {PYTHON} -I -S "$private/apply.py" --bundle "$bundle" --manifest-sha256 {manifest_hash} ;;
rollback) {PYTHON} -I -S "$private/apply.py" --rollback-backup "$3" --manifest-sha256 {manifest_hash} ;;
*) exit 64 ;;
esac
'''
    return [
        "/usr/bin/sudo",
        "-n",
        "/bin/sh",
        "-c",
        bootstrap,
        "nla-dns-root-update",
        str(bundle),
        "rollback" if backup else "apply",
        *([backup] if backup else []),
    ]


def run(
    argv: list[str], *, timeout: int = 90, capture: bool = True
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(argv, text=True, capture_output=capture, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(
            f"Command failed ({result.returncode}): {argv!r}"
            + (f"\n{result.stderr}" if capture else "")
        )
    return result


def reload_jobs(home: Path) -> None:
    domain = f"gui/{os.getuid()}"
    for label in LABELS:
        subprocess.run(
            ["/bin/launchctl", "bootout", f"{domain}/{label}"],
            capture_output=True,
            check=False,
            timeout=15,
        )
        run(
            [
                "/bin/launchctl",
                "bootstrap",
                domain,
                str(home / "Library/LaunchAgents" / f"{label}.plist"),
            ]
        )


def _text(output: str | bytes | None) -> str:
    return output.decode("utf-8", errors="replace") if isinstance(output, bytes) else output or ""


def root_receipt(output: str | bytes | None) -> tuple[str | None, bool]:
    matches = re.findall(
        r"^(PREPARED|APPLIED) backup=(/private/var/backups/nla-dns-root-update-[A-Za-z0-9_-]+)$",
        _text(output),
        re.M,
    )
    paths = {path for _, path in matches}
    if len(paths) > 1:
        raise RuntimeError("Conflicting root backup receipts; root state is unverified")
    return next(iter(paths), None), any(status == "APPLIED" for status, _ in matches)


def verify_dns_behavior() -> None:
    """Require working resolution and filtering after the user service restart."""
    deadline = time.monotonic() + 30
    while True:
        try:
            for transport in ([], ["+tcp"]):
                for name, blocked in (("example.com", False), ("doubleclick.net", True)):
                    started = time.monotonic()
                    try:
                        result = run(
                            [
                                "/usr/bin/dig",
                                *transport,
                                "+time=2",
                                "+tries=1",
                                "+noall",
                                "+comments",
                                "+answer",
                                "@127.0.0.2",
                                name,
                                "A",
                            ],
                            timeout=4,
                        )
                        addresses = re.findall(r"\sIN\s+A\s+([0-9.]+)\s*$", result.stdout, re.M)
                        if (
                            "status: NOERROR," not in result.stdout
                            or not addresses
                            or blocked != (set(addresses) == {"0.0.0.0"})
                        ):
                            raise RuntimeError("Final DNS/filtering proof failed: " + name)
                    finally:
                        time.sleep(max(0, 1.01 - (time.monotonic() - started)))
            return
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "Final DNS behavior readiness deadline: " + str(error)
                ) from error


def activate(bundle: Path, expected_plan_sha256: str) -> None:
    if os.geteuid() == 0:
        raise RuntimeError("The activation coordinator must run as the owning user")
    plan, snapshots = validate_bundle(bundle, expected_plan_sha256)
    source = bundle / "assets/bin/dns-watchdog-reconcile.sh"
    home = Path.home()
    sentinel = home / "Library/Application Support/NextLevelApex/.dns-cutover-in-progress"
    if not sentinel.is_file() or not os.environ.get("NEXTLEVELAPEX_DNS_CUTOVER_TOKEN"):
        raise RuntimeError("Canonical cutover lease required")
    backup = Path(
        tempfile.mkdtemp(prefix="dns-reliability-before-", dir=home / "Library/Logs/NextLevelApex")
    )
    originals = {target: backup / str(index) for index, target in enumerate(snapshots)}
    for target, saved in originals.items():
        data, mode = snapshots[target]
        saved.write_bytes(data)
        saved.chmod(mode)
    root_backup = None
    root_stdout = ""
    user_mutated = False
    evidence: dict[str, Any] = {
        "phase": "preflight",
        "user_backup": str(backup),
        "root_state": "unchanged",
    }
    try:
        try:
            root_result = subprocess.run(
                root_arguments(bundle, plan),
                text=True,
                capture_output=True,
                timeout=600,
                check=False,
            )
            root_stdout = root_result.stdout
            for line in root_stdout.splitlines():
                if line.startswith("ROOT_COMMAND_EVIDENCE="):
                    evidence["root_commands"] = json.loads(line.partition("=")[2])
        except subprocess.TimeoutExpired as error:
            root_stdout = _text(error.output)
            evidence["root_state"] = "unverified"
            raise
        root_backup, applied = root_receipt(root_stdout)
        if root_result.returncode:
            raise RuntimeError("Root updater failed: " + root_result.stderr)
        if not applied:
            raise RuntimeError("Root updater did not return an exact APPLIED backup receipt")
        evidence.update(root_backup=root_backup, root_state="applied")
        for target, (data, _) in snapshots.items():
            if read_regular(target)[0] != data:
                raise RuntimeError("User preimage changed during root update: " + str(target))
        user_mutated = True
        run(["/bin/sh", str(source), "--install"], timeout=90)
        corefile = home / "Library/Application Support/NextLevelApex/coredns/Corefile"
        stage = corefile.with_name("Corefile.reliability-stage")
        if stage.exists() or stage.is_symlink():
            raise RuntimeError("Unsafe Corefile staging path already exists")
        shutil.copyfile(bundle / "Corefile-user", stage)
        stage.chmod(0o600)
        stage.replace(corefile)
        run(["/bin/launchctl", "kickstart", "-k", f"gui/{os.getuid()}/com.nextlevelapex.coredns"])
        reload_jobs(home)
        run(["/bin/sh", str(source), "--check"], timeout=90)
        verify_dns_behavior()
        evidence["phase"] = "applied"
    except BaseException as error:
        failures = []
        if root_backup is None:
            try:
                root_backup, _ = root_receipt(root_stdout)
            except RuntimeError as receipt_error:
                evidence["root_state"] = "unverified"
                failures.append("root receipt: " + str(receipt_error))
        if root_backup is not None:
            evidence["root_backup"] = root_backup
            try:
                run(root_arguments(bundle, plan, backup=root_backup), timeout=300)
                evidence["root_state"] = "restored"
            except BaseException as rollback_error:
                evidence["root_state"] = "unverified"
                failures.append("root rollback: " + str(rollback_error))
        if user_mutated:
            for target, saved in originals.items():
                try:
                    stage = target.with_name(target.name + ".reliability-rollback")
                    if stage.exists() or stage.is_symlink():
                        raise RuntimeError("Unsafe user rollback staging path: " + str(stage))
                    shutil.copy2(saved, stage)
                    stage.replace(target)
                except BaseException as rollback_error:
                    failures.append("user rollback: " + str(rollback_error))
            try:
                run(
                    [
                        "/bin/launchctl",
                        "kickstart",
                        "-k",
                        f"gui/{os.getuid()}/com.nextlevelapex.coredns",
                    ]
                )
                reload_jobs(home)
            except BaseException as rollback_error:
                failures.append("user service restore: " + str(rollback_error))
        evidence.update(phase="failed", error=str(error), rollback_failures=failures)
        if failures or evidence["root_state"] == "unverified":
            print("ROLLBACK_UNVERIFIED: " + json.dumps(evidence), file=sys.stderr, flush=True)
        raise
    finally:
        output = bundle / "activation-result.json"
        output.write_text(json.dumps(evidence, indent=2) + "\n")
        output.chmod(0o600)
    print("DNS_RELIABILITY_APPLIED root_backup=" + str(root_backup), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--plan-sha256", required=True)
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Verify bundle and preimages without authentication or changes",
    )
    parser.add_argument("--inside-lease", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    if args.inside_lease:
        activate(bundle, args.plan_sha256)
        return 0
    validate_bundle(bundle, args.plan_sha256)
    if args.check_only:
        print("DNS_BUNDLE_VERIFIED plan_sha256=" + args.plan_sha256)
        return 0
    coordinator_hash = globals().get("VERIFIED_COORDINATOR_SHA256")
    if not isinstance(coordinator_hash, str) or not SHA_RE.fullmatch(coordinator_hash):
        raise RuntimeError("Use the externally reviewed, hash-verifying launcher")
    # Finish password entry before the lease and root transaction. Apply/undo
    # use sudo -n and never wait for another password during a transaction.
    run(["/usr/bin/sudo", "-v"], timeout=600, capture=False)
    lease = bundle / "assets/bin/nextlevelapex-dns-cutover-lease.sh"
    result = subprocess.run(
        [
            "/bin/sh",
            str(lease),
            "--seconds",
            "900",
            "--",
            PYTHON,
            "-I",
            "-S",
            "-c",
            COORDINATOR_LOADER,
            str(bundle / "apply_dns_reliability.py"),
            coordinator_hash,
            "--bundle",
            str(bundle),
            "--plan-sha256",
            args.plan_sha256,
            "--inside-lease",
        ],
        check=False,
    )
    if result.returncode == 0:
        run(["/bin/launchctl", "kickstart", f"gui/{os.getuid()}/com.nextlevelapex.dns-health"])
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())

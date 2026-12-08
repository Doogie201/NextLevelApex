#!/usr/bin/env python3
"""Apply a reviewed four-file DNS root bundle; Python 3.9, standard library only.

Run a hash-verified, root-owned private copy with the root-owned CLT Python,
using -I -S. This program never imports or executes code from the bundle.
It does not change pf.conf, launchd definitions, PF enable references, or user
files. The only service restart is the existing root CoreDNS job. PF loading
is limited to the existing NextLevelApex child anchor.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = 1
CORE_SHA256 = "3dafa298f24e6aa97d11e4970b92b3bd188bede11c371e3e035ebeed3989be98"
BINARY_SHA256 = "b7ac3ea69f86bb837d3892ec9574aae47b0766cc139042a66d0a84dde4565d7e"
BINARY = "/Library/Application Support/NextLevelApex/coredns-frontdoor/coredns"
PYTHON = "/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/bin/python3.9"
JOB = "system/com.nextlevelapex.coredns-frontdoor"
ANCHOR = "com.nextlevelapex.dns"
LOCK = "/private/var/run/com.nextlevelapex.dns-pf-enable.lock"
TOKEN = "/private/var/run/com.nextlevelapex.dns-pf.token"
BACKUPS = "/private/var/backups"
TARGETS = {
    "frontdoor": (
        "/Library/Application Support/NextLevelApex/coredns-frontdoor/Corefile",
        0o644,
        "Corefile-frontdoor",
    ),
    "pf_anchor": ("/private/etc/pf.anchors/com.nextlevelapex.dns", 0o644, "com.nextlevelapex.dns"),
    "pf_guard": (
        "/Library/Application Support/NextLevelApex/bin/dns-pf-ensure.sh",
        0o755,
        "dns-pf-ensure.sh",
    ),
    "pf_enable": (
        "/Library/Application Support/NextLevelApex/bin/dns-pf-enable.sh",
        0o755,
        "dns-pf-enable.sh",
    ),
}
PROTECTED = (
    "/private/etc/pf.conf",
    "/Library/LaunchDaemons/com.nextlevelapex.coredns-frontdoor.plist",
    "/Library/LaunchDaemons/com.nextlevelapex.dns-pf.plist",
    "/Library/LaunchDaemons/com.nextlevelapex.dns-pf-enable.plist",
)
PF_POLICY = """pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.2 port 53 no state
pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.1 port 15053 no state
pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.1 port 5053 no state
pass out quick on bridge100 inet proto { tcp udp } from any to 192.168.64.2 port 53 no state
block return out quick on ! lo0 inet proto { tcp udp } from any to any port 53
block return out quick on ! lo0 inet6 proto { tcp udp } from any to any port 53"""
SHA_RE = re.compile(r"[0-9a-f]{64}\Z")


class Refused(RuntimeError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalized(data: bytes) -> str:
    return "\n".join(
        " ".join(line.split("#", 1)[0].split())
        for line in data.decode("utf-8").splitlines()
        if line.split("#", 1)[0].strip()
    )


def normalized_pf_rules(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Accept optimizer ordering only within the exact pass-then-block phases."""
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    if (
        len(lines) != 12
        or any(not line.startswith("pass ") for line in lines[:8])
        or any(not line.startswith("block ") for line in lines[8:])
    ):
        raise Refused("DNS child PF rules must contain eight passes before four blocks")
    passes, blocks = lines[:8], lines[8:]
    if len(set(passes)) != 8 or len(set(blocks)) != 4:
        raise Refused("DNS child PF rules contain duplicate passes or blocks")
    return tuple(sorted(passes)), tuple(sorted(blocks))


def verify_pf_main_attachment(text: str) -> None:
    """Mirror the health guard's exact, ordered live parent-filter attachment."""
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    custom = {f'anchor "{ANCHOR}"', f'anchor "{ANCHOR}" all'}
    apple = {'anchor "com.apple/*"', 'anchor "com.apple/*" all'}
    custom_positions = [index for index, line in enumerate(lines) if line in custom]
    apple_positions = [index for index, line in enumerate(lines) if line in apple]
    if (
        len(custom_positions) != 1
        or sum(ANCHOR in line for line in lines) != 1
        or not apple_positions
        or custom_positions[0] >= apple_positions[0]
        or any(not line.startswith("scrub-anchor ") for line in lines[: custom_positions[0]])
    ):
        raise Refused("live main PF DNS attachment must be exact, unique, and before filter rules")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise Refused("duplicate JSON key: " + key)
        result[key] = value
    return result


def parse_manifest(data: bytes, expected_hash: str) -> dict[str, Any]:
    if not SHA_RE.fullmatch(expected_hash) or sha256(data) != expected_hash:
        raise Refused("manifest does not match the explicitly reviewed SHA-256")
    manifest: dict[str, Any] = json.loads(
        data.decode("utf-8"), object_pairs_hook=_no_duplicate_keys
    )
    if set(manifest) != {"version", "installer_sha256", "files", "protected"}:
        raise Refused("unknown or missing manifest fields")
    if manifest["version"] != VERSION or not SHA_RE.fullmatch(manifest["installer_sha256"]):
        raise Refused("unsupported manifest or installer hash")
    if not isinstance(manifest["files"], dict) or set(manifest["files"]) != set(TARGETS):
        raise Refused("manifest must contain exactly the four approved root files")
    for key, (target, mode, asset) in TARGETS.items():
        entry = manifest["files"][key]
        if set(entry) != {"target", "mode", "asset", "before_sha256", "after_sha256"}:
            raise Refused("invalid file manifest fields: " + key)
        if (entry["target"], entry["mode"], entry["asset"]) != (target, mode, asset):
            raise Refused("target, mode, or asset is outside the allowlist: " + key)
        if not all(SHA_RE.fullmatch(entry[field]) for field in ("before_sha256", "after_sha256")):
            raise Refused("invalid file digest: " + key)
    if manifest["files"]["frontdoor"]["after_sha256"] != CORE_SHA256:
        raise Refused("front-door configuration differs from the reviewed version")
    if set(manifest["protected"]) != set(PROTECTED):
        raise Refused("protected root configuration set is not exact")
    if not all(SHA_RE.fullmatch(value) for value in manifest["protected"].values()):
        raise Refused("invalid protected configuration digest")
    return manifest


def read_bundle(bundle: str, expected_hash: str) -> tuple[bytes, dict[str, Any], dict[str, bytes]]:
    """Read untrusted inputs as data through stable, no-follow directory FDs."""
    bundle_path = Path(bundle)
    if not bundle_path.is_absolute() or ".." in bundle_path.parts:
        raise Refused("bundle must be an absolute path without parent traversal")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with contextlib.ExitStack() as stack:
        current = os.open("/", flags)
        stack.callback(os.close, current)
        for part in bundle_path.parts[1:]:
            current = os.open(part, flags, dir_fd=current)
            stack.callback(os.close, current)

        def read(name: str) -> bytes:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=current)
            with os.fdopen(fd, "rb") as source:
                meta = os.fstat(source.fileno())
                if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > 2_000_000:
                    raise Refused("unsafe bundle input: " + name)
                return source.read()

        data = read("manifest.json")
        manifest = parse_manifest(data, expected_hash)
        assets = {}
        for key, entry in manifest["files"].items():
            assets[key] = read(entry["asset"])
            if sha256(assets[key]) != entry["after_sha256"]:
                raise Refused("bundle asset changed: " + key)
    if normalized(assets["pf_anchor"]) != PF_POLICY:
        raise Refused("PF semantics must preserve the existing stateless privacy policy")
    for key in ("pf_guard", "pf_enable"):
        contract = re.search(rb"expected_policy='(.*?)'", assets[key], re.S)
        if contract is None or normalized(contract.group(1)) != PF_POLICY:
            raise Refused("PF guard's policy contract differs: " + key)
    return data, manifest, assets


class RootUpdate:
    def __init__(
        self,
        manifest: dict[str, Any],
        assets: dict[str, bytes],
        manifest_bytes: bytes,
        manifest_hash: str,
        *,
        root: Path = Path("/"),
        runner: Callable[..., str] | None = None,
        owner: int = 0,
        group: int = 0,
    ) -> None:
        # Non-default root/owner/runner are used only by unprivileged unit tests.
        self.manifest = manifest
        self.assets = assets
        self.manifest_bytes = manifest_bytes
        self.manifest_hash = manifest_hash
        self.root = root
        self.owner = owner
        self.group = group
        self.runner = runner or self._run
        self.backup: Path | None = None
        self.changed: list[str] = []
        self.token: bytes | None = None
        self.evidence: list[dict[str, Any]] = []
        self.reset_rollback_deadline: Callable[[], None] | None = None

    def path(self, absolute: str) -> Path:
        return self.root / absolute.lstrip("/")

    def secure_path(self, path: Path, mode: int | None = None) -> bytes:
        """Reject symlinks and writable ancestors; only system /var/run is exempt."""
        path = Path(path)
        for parent in reversed(path.parents):
            if parent == self.root or self.root not in parent.parents:
                continue
            meta = parent.lstat()
            run_directory = parent == self.path("/private/var/run")
            if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != self.owner:
                raise Refused("unsafe root directory: " + str(parent))
            if stat.S_IMODE(meta.st_mode) & (0o002 if run_directory else 0o022):
                raise Refused("writable root directory: " + str(parent))
        meta = path.lstat()
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise Refused("unsafe root file: " + str(path))
        if meta.st_uid != self.owner or meta.st_gid != self.group:
            raise Refused("unsafe root file ownership: " + str(path))
        if mode is not None and stat.S_IMODE(meta.st_mode) != mode:
            raise Refused("unsafe root file mode: " + str(path))
        if stat.S_IMODE(meta.st_mode) & 0o022:
            raise Refused("writable root file: " + str(path))
        return path.read_bytes()

    def _run(self, args: list[str], timeout: int = 15) -> str:
        started = time.monotonic()
        # The root-owned interpreter is Python 3.9, which predates datetime.UTC.
        started_at = datetime.now(timezone.utc).isoformat()  # noqa: UP017
        result = subprocess.run(
            args,
            text=True,
            capture_output=True,
            timeout=timeout,
            env={
                "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                "LC_ALL": "C",
                "HOME": "/private/var/root",
            },
        )
        self.evidence.append(
            {
                "argv": args,
                "started_at": started_at,
                "elapsed_seconds": round(time.monotonic() - started, 6),
                "exit": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
            }
        )
        if result.returncode:
            raise Refused("system command failed: " + repr(args))
        return result.stdout

    def verify_protected(self) -> None:
        for name, digest in self.manifest["protected"].items():
            if sha256(self.secure_path(self.path(name), 0o644)) != digest:
                raise Refused("protected configuration changed: " + name)
        if sha256(self.secure_path(self.path(BINARY), 0o555)) != BINARY_SHA256:
            raise Refused("installed CoreDNS binary changed")
        if self.token is not None and self.secure_path(self.path(TOKEN), 0o600) != self.token:
            raise Refused("PF ownership token changed")

    def verify_pf(self) -> None:
        assert self.token is not None
        info = self.runner(["/sbin/pfctl", "-s", "info"])
        if not re.search(r"^Status:\s+Enabled", info, re.M):
            raise Refused("PF must already be enabled")
        references = self.runner(["/sbin/pfctl", "-s", "References"])
        if self.token.decode("ascii").strip() not in re.findall(r"\b[0-9]+\b", references):
            raise Refused("existing PF token is absent from kernel references")
        verify_pf_main_attachment(self.runner(["/sbin/pfctl", "-sr"]))
        nat = self.runner(["/sbin/pfctl", "-a", ANCHOR, "-sn"])
        if nat.strip():
            raise Refused("the DNS anchor unexpectedly contains NAT rules")
        anchor_path = self.path(TARGETS["pf_anchor"][0])
        if normalized(self.secure_path(anchor_path, 0o644)) != PF_POLICY:
            raise Refused("root PF anchor does not contain the exact stateless DNS policy")
        desired = self.runner(["/sbin/pfctl", "-vnf", str(anchor_path)])
        actual = self.runner(["/sbin/pfctl", "-a", ANCHOR, "-sr"])
        if normalized_pf_rules(actual) != normalized_pf_rules(desired):
            raise Refused("live child PF rules differ from the canonical root anchor")

    def verify_job(self, expected_pid: int | None = None) -> None:
        state = self.runner(["/bin/launchctl", "print", JOB])
        if not re.search(r"^\s*state = running\s*$", state, re.M):
            raise Refused("existing root CoreDNS job is not running")
        if BINARY not in state or TARGETS["frontdoor"][0] not in state:
            raise Refused("root CoreDNS job identity is not canonical")
        if expected_pid is not None and re.findall(r"^\s*pid = ([0-9]+)\s*$", state, re.M) != [
            str(expected_pid)
        ]:
            raise Refused("root CoreDNS job has not reached the reported replacement PID")

    def wait_ready(self, expected_pid: int) -> None:
        """Liveness can precede socket binding; retry the lost first UDP packet."""
        deadline = time.monotonic() + 25
        while True:
            try:
                self.verify_job(expected_pid)
                answer = self.runner(
                    [
                        "/usr/bin/dig",
                        "+time=1",
                        "+tries=1",
                        "+noall",
                        "+comments",
                        "+answer",
                        "@127.0.0.2",
                        "example.com",
                        "A",
                    ],
                    timeout=3,
                )
                addresses = re.findall(r"\sIN\s+A\s+([0-9.]+)\s*$", answer, re.M)
                if "status: NOERROR," not in answer or not addresses or "0.0.0.0" in addresses:
                    raise Refused("replacement root DNS listener is not ready")
                return
            except (Refused, subprocess.TimeoutExpired) as error:
                if time.monotonic() >= deadline:
                    raise Refused("root CoreDNS readiness deadline: " + str(error)) from error
                time.sleep(1.01)

    def behavior_proof(self) -> None:
        for transport in ([], ["+tcp"]):
            for name, blocked in (("example.com", False), ("doubleclick.net", True)):
                start = time.monotonic()
                answer = self.runner(
                    [
                        "/usr/bin/dig",
                        *transport,
                        "+time=5",
                        "+tries=1",
                        "+noall",
                        "+comments",
                        "+answer",
                        "@127.0.0.2",
                        name,
                        "A",
                    ],
                    timeout=8,
                )
                addresses = re.findall(r"\sIN\s+A\s+([0-9.]+)\s*$", answer, re.M)
                if "status: NOERROR," not in answer or not addresses:
                    raise Refused("front-door DNS proof failed: " + name)
                if blocked != (set(addresses) == {"0.0.0.0"}):
                    raise Refused("front-door filtering proof failed: " + name)
                time.sleep(max(0, 1.01 - (time.monotonic() - start)))

    def preflight(self) -> None:
        self.token = self.secure_path(self.path(TOKEN), 0o600)
        if not re.fullmatch(rb"[0-9]+\n?", self.token):
            raise Refused("invalid existing PF token")
        self.verify_protected()
        for key, (name, mode, _) in TARGETS.items():
            data = self.secure_path(self.path(name), mode)
            if sha256(data) != self.manifest["files"][key]["before_sha256"]:
                raise Refused("root preimage changed: " + name)
            if key == "pf_anchor" and normalized(data) != PF_POLICY:
                raise Refused("live PF policy is not the expected stateless policy")
        self.verify_pf()
        self.verify_job()
        self.behavior_proof()

    @contextlib.contextmanager
    def locked(self) -> Iterator[None]:
        path = self.path(LOCK)
        self.secure_path(path, 0o600)
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
        try:
            deadline = time.monotonic() + 15
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise Refused("PF ownership lock is busy") from None
                    time.sleep(0.1)
            yield
        finally:
            os.close(fd)

    def atomic_write(self, path: Path, data: bytes, mode: int) -> None:
        fd, temporary = tempfile.mkstemp(prefix=".nla-root-update-", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as output:
                os.fchmod(output.fileno(), mode)
                os.fchown(output.fileno(), self.owner, self.group)
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            Path(temporary).replace(path)
            directory = os.open(str(path.parent), os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.lexists(temporary):
                Path(temporary).unlink()

    def journal(self, status: str, errors: list[str] | None = None) -> None:
        assert self.backup is not None
        data = {
            "version": VERSION,
            "status": status,
            "manifest_sha256": self.manifest_hash,
            "changed": self.changed,
            "errors": errors or [],
        }
        self.atomic_write(
            self.backup / "journal.json",
            (json.dumps(data, sort_keys=True, indent=2) + "\n").encode(),
            0o600,
        )

    def reload(self, keys: list[str]) -> None:
        if "pf_anchor" in keys:
            self.runner(
                ["/sbin/pfctl", "-a", ANCHOR, "-f", str(self.path(TARGETS["pf_anchor"][0]))]
            )
        if "frontdoor" in keys:
            output = self.runner(["/bin/launchctl", "kickstart", "-k", "-p", JOB])
            if not re.fullmatch(r"\s*[0-9]+\s*", output) or int(output) <= 1:
                raise Refused("launchctl did not return one replacement process identity")
            self.wait_ready(int(output))

    def rollback(self) -> None:
        assert self.backup is not None
        if self.reset_rollback_deadline is not None:
            self.reset_rollback_deadline()
        errors = []
        for key in reversed(self.changed):
            try:
                name, mode, asset = TARGETS[key]
                data = self.secure_path(self.backup / ("before-" + asset), mode)
                if sha256(data) != self.manifest["files"][key]["before_sha256"]:
                    raise Refused("backup preimage changed: " + key)
                current = self.secure_path(self.path(name), mode)
                if sha256(current) not in {
                    self.manifest["files"][key]["before_sha256"],
                    self.manifest["files"][key]["after_sha256"],
                }:
                    raise Refused("refusing to overwrite an unrelated root change: " + key)
                self.atomic_write(self.path(name), data, mode)
            except BaseException as exc:
                errors.append(str(exc))
        for key in ("pf_anchor", "frontdoor"):
            if key in self.changed:
                try:
                    self.reload([key])
                except BaseException as exc:
                    errors.append(str(exc))
        try:
            self.verify_protected()
            self.verify_pf()
            self.verify_job()
            self.behavior_proof()
        except BaseException as exc:
            errors.append(str(exc))
        self.journal("rollback_failed" if errors else "rolled_back", errors)
        if errors:
            raise Refused("rollback incomplete: " + "; ".join(errors))

    def apply(self, check_only: bool = False) -> Path:
        with self.locked():
            self.preflight()
            backup_root = self.path(BACKUPS)
            # The backup root itself, unlike its normal ancestors, is private.
            meta = backup_root.lstat()
            if (
                not stat.S_ISDIR(meta.st_mode)
                or meta.st_uid != self.owner
                or stat.S_IMODE(meta.st_mode) != 0o700
            ):
                raise Refused("unsafe root-private backup directory")
            self.backup = Path(
                tempfile.mkdtemp(prefix="nla-dns-root-update-", dir=str(backup_root))
            )
            self.atomic_write(self.backup / "manifest.json", self.manifest_bytes, 0o600)
            for key, (name, mode, asset) in TARGETS.items():
                self.atomic_write(
                    self.backup / ("before-" + asset), self.secure_path(self.path(name), mode), mode
                )
                self.atomic_write(self.backup / ("after-" + asset), self.assets[key], mode)
            # Parse only root-private, hash-verified data. Never run bundle scripts.
            parsed = self.runner(
                ["/sbin/pfctl", "-vnf", str(self.backup / "after-com.nextlevelapex.dns")]
            )
            for asset in ("dns-pf-ensure.sh", "dns-pf-enable.sh"):
                self.runner(["/bin/sh", "-n", str(self.backup / ("after-" + asset))])
            if check_only:
                self.journal("checked")
                return self.backup
            self.journal("applying")
            # Publish the durable recovery path before the first live write.
            # The coordinator can recover it even from partial timeout output.
            print("PREPARED backup=" + str(self.backup), flush=True)
            try:
                for key in ("pf_guard", "pf_enable", "pf_anchor", "frontdoor"):
                    name, mode, _ = TARGETS[key]
                    entry = self.manifest["files"][key]
                    if entry["before_sha256"] == entry["after_sha256"]:
                        continue
                    if sha256(self.secure_path(self.path(name), mode)) != entry["before_sha256"]:
                        raise Refused("root preimage changed before atomic swap: " + key)
                    self.changed.append(key)
                    self.journal("applying")
                    self.atomic_write(self.path(name), self.assets[key], mode)
                self.reload(self.changed)
                self.verify_protected()
                self.verify_pf()
                self.verify_job()
                actual = self.runner(["/sbin/pfctl", "-a", ANCHOR, "-sr"])

                if normalized_pf_rules(actual) != normalized_pf_rules(parsed):
                    raise Refused("live child PF rules differ from the parsed reviewed anchor")
                for key, (name, mode, _) in TARGETS.items():
                    if (
                        sha256(self.secure_path(self.path(name), mode))
                        != self.manifest["files"][key]["after_sha256"]
                    ):
                        raise Refused("installed root hash mismatch: " + key)
                self.behavior_proof()
                self.journal("applied")
            except BaseException as error:
                try:
                    self.rollback()
                except BaseException as rollback_error:
                    raise Refused(f"apply failed: {error}; {rollback_error}") from error
                raise
        assert self.backup is not None
        return self.backup


def verify_interpreter() -> None:
    if (
        Path(sys.executable).resolve() != Path(PYTHON)
        or not sys.flags.isolated
        or not sys.flags.no_site
    ):
        raise Refused("use the verified CLT framework interpreter with -I -S")
    checker = RootUpdate({}, {}, b"", "")
    checker.secure_path(Path(PYTHON), 0o755)
    for entry in sys.path:
        path = Path(entry)
        if path.exists():
            if path.is_dir():
                for parent in (path, *path.parents):
                    meta = parent.lstat()
                    if (
                        not stat.S_ISDIR(meta.st_mode)
                        or meta.st_uid != 0
                        or stat.S_IMODE(meta.st_mode) & 0o022
                    ):
                        raise Refused("unsafe standard-library path: " + str(parent))
            else:
                checker.secure_path(path)


def restore_backup(
    directory: str,
    expected_hash: str,
    own: bytes,
    *,
    root: Path = Path("/"),
    runner: Callable[..., str] | None = None,
    owner: int = 0,
    group: int = 0,
) -> Path:
    """Restore a verified transaction preimage; never trust user-supplied paths."""
    requested = Path(directory)
    if requested.parent != Path(BACKUPS) or not re.fullmatch(
        r"nla-dns-root-update-[A-Za-z0-9_-]+", requested.name
    ):
        raise Refused("rollback must name one canonical root-private backup")
    backup = root / requested.relative_to("/")
    metadata = backup.lstat()
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_uid != owner
        or stat.S_IMODE(metadata.st_mode) != 0o700
    ):
        raise Refused("unsafe rollback directory")
    checker = RootUpdate({}, {}, b"", "", root=root, runner=runner, owner=owner, group=group)
    data = checker.secure_path(backup / "manifest.json", 0o600)
    manifest = parse_manifest(data, expected_hash)
    if sha256(own) != manifest["installer_sha256"]:
        raise Refused("rollback installer differs from the reviewed transaction")
    journal = json.loads(checker.secure_path(backup / "journal.json", 0o600))
    changed = journal.get("changed")
    if (
        journal.get("manifest_sha256") != expected_hash
        or journal.get("status") not in {"applied", "applying", "rollback_failed", "rolled_back"}
        or not isinstance(changed, list)
        or any(not isinstance(key, str) or key not in TARGETS for key in changed)
        or len(set(changed)) != len(changed)
    ):
        raise Refused("rollback journal does not match the reviewed transaction")
    update = RootUpdate(
        manifest, {}, data, expected_hash, root=root, runner=runner, owner=owner, group=group
    )
    update.backup = backup
    update.changed = changed
    update.token = update.secure_path(update.path(TOKEN), 0o600)
    with update.locked():
        update.verify_protected()
        update.verify_pf()
        update.rollback()
    update.atomic_write(
        backup / "rollback-commands.json",
        (json.dumps(update.evidence, indent=2) + "\n").encode(),
        0o600,
    )
    return backup


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--bundle")
    action.add_argument("--rollback-backup")
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        raise Refused("must run as root using the reviewed private bootstrap")
    verify_interpreter()
    checker = RootUpdate({}, {}, b"", "")
    own = checker.secure_path(Path(__file__), 0o700)
    if args.rollback_backup:
        if args.check_only:
            raise Refused("check-only does not apply to rollback")
        backup = restore_backup(args.rollback_backup, args.manifest_sha256, own)
        print("RESTORED backup=" + str(backup), flush=True)
        return
    data, manifest, assets = read_bundle(args.bundle, args.manifest_sha256)
    if sha256(own) != manifest["installer_sha256"]:
        raise Refused("private installer does not match the reviewed manifest")
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGALRM):
        signal.signal(
            sig,
            lambda signum, frame: (_ for _ in ()).throw(
                InterruptedError("interrupted by signal " + str(signum))
            ),
        )
    update = RootUpdate(manifest, assets, data, args.manifest_sha256)

    def reset_rollback_deadline() -> None:
        signal.alarm(180)

    update.reset_rollback_deadline = reset_rollback_deadline
    signal.alarm(180)
    try:
        backup = update.apply(check_only=args.check_only)
        print(("CHECKED" if args.check_only else "APPLIED") + " backup=" + str(backup), flush=True)
    finally:
        signal.alarm(0)
        if update.backup:
            update.atomic_write(
                update.backup / "commands.json",
                (json.dumps(update.evidence, indent=2) + "\n").encode(),
                0o600,
            )
            # This fixed command set contains public DNS probes and service/PF
            # state. Return its evidence so an unprivileged caller can diagnose
            # failures without another privileged log-collection step.
            print("ROOT_COMMAND_EVIDENCE=" + json.dumps(update.evidence), flush=True)


if __name__ == "__main__":
    try:
        main()
    except BaseException as error:
        print("REFUSED/FAILED: " + str(error), file=sys.stderr)
        sys.exit(1)

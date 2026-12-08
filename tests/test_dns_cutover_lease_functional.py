from __future__ import annotations

import os
import shlex
import signal
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LEASE_SOURCE = ROOT / "assets" / "bin" / "nextlevelapex-dns-cutover-lease.sh"


pytestmark = pytest.mark.skipif(
    os.uname().sysname != "Darwin",
    reason="the production lease protocol intentionally uses macOS ps/date/stat/lockf",
)


@dataclass(frozen=True)
class IsolatedLease:
    script: Path
    sentinel: Path
    quarantine: Path
    temp_root: Path
    env: dict[str, str]


@pytest.fixture
def isolated_lease(tmp_path: Path) -> IsolatedLease:
    state_dir = tmp_path / "state"
    lock_root = tmp_path / "locks"
    temp_root = tmp_path / "tmp"
    state_dir.mkdir(mode=0o700)
    temp_root.mkdir(mode=0o700)
    sentinel = state_dir / ".dns-cutover-in-progress"

    content = LEASE_SOURCE.read_text(encoding="utf-8")
    sentinel_line = (
        'readonly SENTINEL="$HOME/Library/Application Support/NextLevelApex/'
        '.dns-cutover-in-progress"'
    )
    lock_line = 'readonly LOCK_ROOT="$HOME/Library/Logs/NextLevelApex/locks"'
    assert sentinel_line in content
    assert lock_line in content
    assert "readonly MIN_LEASE_SECONDS=60" in content
    content = (
        content.replace(
            sentinel_line,
            f"readonly SENTINEL={shlex.quote(str(sentinel))}",
            1,
        )
        .replace(
            lock_line,
            f"readonly LOCK_ROOT={shlex.quote(str(lock_root))}",
            1,
        )
        .replace(
            "readonly MIN_LEASE_SECONDS=60",
            "readonly MIN_LEASE_SECONDS=2",
            1,
        )
    )

    script = tmp_path / "nextlevelapex-dns-cutover-lease.sh"
    script.write_text(content, encoding="utf-8")
    script.chmod(0o700)
    environment = os.environ.copy()
    environment["TMPDIR"] = str(temp_root)
    environment.pop("NLX_DNS_CUTOVER_LOCK_PHASE", None)
    environment.pop("NLX_DNS_CUTOVER_ALL_LOCKS_HELD", None)
    return IsolatedLease(
        script=script,
        sentinel=sentinel,
        quarantine=state_dir / "dns-cutover-quarantine",
        temp_root=temp_root,
        env=environment,
    )


def _run(
    lease: IsolatedLease,
    *command: str,
    seconds: int = 5,
    timeout: float = 15,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(lease.script), "--seconds", str(seconds), "--", *command],
        text=True,
        capture_output=True,
        timeout=timeout,
        env=lease.env if env is None else env,
        check=False,
    )


def _wait_until(predicate, timeout: float = 8.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("condition did not become true before the deadline")


def _pid_exists(pid: int) -> bool:
    outcome = subprocess.run(
        ["ps", "-p", str(pid), "-o", "state="],
        text=True,
        capture_output=True,
        check=False,
    )
    state = outcome.stdout.strip()
    return outcome.returncode == 0 and bool(state)


def _process_group_exists(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    return True


def _sentinel_values(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines())


def _term_ignoring_tree(pid_file: Path) -> list[str]:
    program = r'''
trap '' TERM
/bin/sh -c 'trap "" TERM; printf "%s\n" "$$" > "$1"; while :; do sleep 1; done' child "$1" &
while :; do sleep 1; done
'''.strip()
    return ["/bin/sh", "-c", program, "tree", str(pid_file)]


def _setsid_term_ignoring_tree(pid_file: Path, *, hold_parent: bool) -> list[str]:
    parent_action = "while (1) { select(undef, undef, undef, 1) }" if hold_parent else "exit 0"
    program = rf'''
use POSIX qw(setsid _exit);
my $intermediate = fork();
die "first fork failed: $!" unless defined $intermediate;
if ($intermediate == 0) {{
    my $child = fork();
    die "second fork failed: $!" unless defined $child;
    _exit(0) if $child != 0;
    setsid() >= 0 or die "setsid failed: $!";
    open(my $record, '>', $ARGV[0]) or die "record failed: $!";
    print {{$record}} "$$ " . getpgrp() . "\n";
    close($record);
    open(STDIN, '<', '/dev/null') or die "stdin failed: $!";
    open(STDOUT, '>', '/dev/null') or die "stdout failed: $!";
    open(STDERR, '>', '/dev/null') or die "stderr failed: $!";
    $SIG{{TERM}} = 'IGNORE';
    while (1) {{ select(undef, undef, undef, 1) }}
    _exit(0);
}}
{parent_action};
'''.strip()
    return ["/usr/bin/perl", "-e", program, str(pid_file)]


def _pid_and_group(path: Path) -> tuple[int, int]:
    pid_text, pgid_text = path.read_text(encoding="utf-8").split()
    return int(pid_text), int(pgid_text)


def _single_scope_file(lease: IsolatedLease) -> Path:
    scope_files = list(lease.temp_root.glob("nlx-dns-cutover.*/command-scope"))
    assert len(scope_files) == 1
    return scope_files[0]


def _scope_holder_pids(scope_file: Path) -> set[int]:
    outcome = subprocess.run(
        ["/usr/sbin/lsof", "-n", "-P", "-F", "p", "--", str(scope_file)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert outcome.returncode == 0, outcome.stderr
    return {int(line[1:]) for line in outcome.stdout.splitlines() if line.startswith("p")}


def _start_tree(lease: IsolatedLease, pid_file: Path, seconds: int = 20) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [
            str(lease.script),
            "--seconds",
            str(seconds),
            "--",
            *_term_ignoring_tree(pid_file),
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=lease.env,
    )


def _finish_process(process: subprocess.Popen[str]) -> tuple[int, str, str]:
    stdout, stderr = process.communicate(timeout=15)
    return process.returncode, stdout, stderr


def test_normal_status_and_only_public_lease_identity_reach_wrapped_command(
    isolated_lease: IsolatedLease,
    tmp_path: Path,
) -> None:
    evidence = tmp_path / "environment"
    environment = isolated_lease.env.copy()
    environment["NLX_DNS_CUTOVER_LOCK_PHASE"] = "held"
    environment["NLX_DNS_CUTOVER_ALL_LOCKS_HELD"] = "1"
    program = r'''
if env | grep -Eq '^NLX_DNS_CUTOVER_(LOCK_PHASE|ALL_LOCKS_HELD)='; then exit 90; fi
test -n "$NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID"
test -n "$NEXTLEVELAPEX_DNS_CUTOVER_TOKEN"
printf 'public_identity=present\n' > "$1"
exit 23
'''.strip()

    outcome = _run(
        isolated_lease,
        "/bin/sh",
        "-c",
        program,
        "command",
        str(evidence),
        seconds=5,
        env=environment,
    )

    assert outcome.returncode == 23, outcome.stderr
    assert evidence.read_text(encoding="utf-8") == "public_identity=present\n"
    assert not isolated_lease.sentinel.exists()


def test_shell_invocation_survives_nonexecutable_source_recursion(
    isolated_lease: IsolatedLease,
) -> None:
    isolated_lease.script.chmod(0o600)

    outcome = subprocess.run(
        [
            "/bin/sh",
            str(isolated_lease.script),
            "--seconds",
            "5",
            "--",
            "/usr/bin/true",
        ],
        text=True,
        capture_output=True,
        timeout=15,
        env=isolated_lease.env,
        check=False,
    )

    assert outcome.returncode == 0, outcome.stderr
    assert not isolated_lease.sentinel.exists()


def test_status_published_during_liveness_check_is_authenticated(
    isolated_lease: IsolatedLease,
    tmp_path: Path,
) -> None:
    gate = tmp_path / "allow-command-exit"
    observed = tmp_path / "status-published-before-group-check"
    original = '''parent_command_group_active()
{
    [ -n "$command_pgid" ] && process_group_is_active "$command_pgid"
}'''
    # The command waits until the loop has already observed no status.  Publish
    # and exit during the liveness check, then exercise the real dead-group path.
    controlled = '''parent_command_group_active()
{
    : > @GATE@
    race_attempt=0
    while [ "$race_attempt" -lt 100 ]; do
        if [ -f "$command_status_file" ] &&
            ! process_group_is_active "$command_pgid"; then
            : > @OBSERVED@
            return 1
        fi
        sleep 0.01
        race_attempt=$(( race_attempt + 1 ))
    done
    return 1
}'''.replace("@GATE@", shlex.quote(str(gate))).replace("@OBSERVED@", shlex.quote(str(observed)))
    source = isolated_lease.script.read_text(encoding="utf-8")
    assert source.count(original) == 1
    isolated_lease.script.write_text(source.replace(original, controlled, 1), encoding="utf-8")

    outcome = _run(
        isolated_lease,
        "/bin/sh",
        "-c",
        'while [ ! -f "$1" ]; do sleep 0.01; done; exit 23',
        "status-race",
        str(gate),
        seconds=15,
        timeout=25,
    )

    assert observed.exists(), outcome.stderr
    assert outcome.returncode == 23, outcome.stderr
    assert not isolated_lease.sentinel.exists()


def test_normal_completion_drains_setsid_descendant_before_releasing_lease(
    isolated_lease: IsolatedLease,
    tmp_path: Path,
) -> None:
    escaped_record = tmp_path / "normal-setsid-child"

    outcome = _run(
        isolated_lease,
        *_setsid_term_ignoring_tree(escaped_record, hold_parent=False),
        seconds=15,
        timeout=25,
    )

    escaped_pid, escaped_pgid = _pid_and_group(escaped_record)
    assert escaped_pid == escaped_pgid
    assert outcome.returncode == 0, outcome.stderr
    _wait_until(lambda: not _pid_exists(escaped_pid), timeout=12)
    _wait_until(lambda: not _process_group_exists(escaped_pgid), timeout=12)
    assert not isolated_lease.sentinel.exists()


def test_parent_sigkill_holder_drains_setsid_descendant_before_sentinel_removal(
    isolated_lease: IsolatedLease,
    tmp_path: Path,
) -> None:
    escaped_record = tmp_path / "sigkill-setsid-child"
    process = subprocess.Popen(
        [
            str(isolated_lease.script),
            "--seconds",
            "20",
            "--",
            *_setsid_term_ignoring_tree(escaped_record, hold_parent=True),
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=isolated_lease.env,
    )
    escaped_pid: int | None = None
    escaped_pgid: int | None = None
    try:
        _wait_until(lambda: escaped_record.exists() and isolated_lease.sentinel.exists())
        escaped_pid, escaped_pgid = _pid_and_group(escaped_record)
        assert escaped_pid == escaped_pgid
        assert _pid_exists(escaped_pid)
        scope_file = _single_scope_file(isolated_lease)
        assert stat.S_IMODE(scope_file.stat().st_mode) == 0o600
        assert scope_file.stat().st_nlink == 1
        assert escaped_pid in _scope_holder_pids(scope_file)

        process.kill()
        process.communicate(timeout=20)

        assert process.returncode == -signal.SIGKILL
        _wait_until(lambda: not _pid_exists(escaped_pid), timeout=12)
        _wait_until(lambda: not _process_group_exists(escaped_pgid), timeout=12)
        _wait_until(lambda: not isolated_lease.sentinel.exists(), timeout=12)
        retry = _run(isolated_lease, "/usr/bin/true", seconds=5, timeout=20)
        assert retry.returncode == 0, retry.stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)
        if escaped_pgid is not None and _process_group_exists(escaped_pgid):
            os.killpg(escaped_pgid, signal.SIGKILL)


def test_command_runner_sigkill_drains_double_fork_setsid_descendant(
    isolated_lease: IsolatedLease,
    tmp_path: Path,
) -> None:
    escaped_record = tmp_path / "runner-sigkill-setsid-child"
    process = subprocess.Popen(
        [
            str(isolated_lease.script),
            "--seconds",
            "20",
            "--",
            *_setsid_term_ignoring_tree(escaped_record, hold_parent=True),
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=isolated_lease.env,
    )
    escaped_pid: int | None = None
    escaped_pgid: int | None = None
    try:
        _wait_until(lambda: escaped_record.exists() and isolated_lease.sentinel.exists())
        escaped_pid, escaped_pgid = _pid_and_group(escaped_record)
        owner_files = list(isolated_lease.temp_root.glob("nlx-dns-cutover.*/command-owner"))
        assert len(owner_files) == 1
        runner_pid = int(_sentinel_values(owner_files[0])["pid"])
        assert escaped_pid in _scope_holder_pids(_single_scope_file(isolated_lease))

        os.kill(runner_pid, signal.SIGKILL)
        _, stderr = process.communicate(timeout=20)

        assert process.returncode == 75, stderr
        _wait_until(lambda: not _pid_exists(escaped_pid), timeout=12)
        _wait_until(lambda: not _process_group_exists(escaped_pgid), timeout=12)
        _wait_until(lambda: not isolated_lease.sentinel.exists(), timeout=12)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)
        if escaped_pgid is not None and _process_group_exists(escaped_pgid):
            os.killpg(escaped_pgid, signal.SIGKILL)


def test_ambiguous_scope_failure_retains_blocking_sentinel_evidence(
    isolated_lease: IsolatedLease,
    tmp_path: Path,
) -> None:
    escaped_record = tmp_path / "ambiguous-scope-child"
    process = subprocess.Popen(
        [
            str(isolated_lease.script),
            "--seconds",
            "20",
            "--",
            *_setsid_term_ignoring_tree(escaped_record, hold_parent=True),
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=isolated_lease.env,
    )
    escaped_pid: int | None = None
    escaped_pgid: int | None = None
    try:
        _wait_until(lambda: escaped_record.exists() and isolated_lease.sentinel.exists())
        escaped_pid, escaped_pgid = _pid_and_group(escaped_record)
        scope_file = _single_scope_file(isolated_lease)
        assert escaped_pid in _scope_holder_pids(scope_file)

        scope_file.chmod(0o644)
        _, stderr = process.communicate(timeout=15)

        assert process.returncode == 75, stderr
        assert _pid_exists(escaped_pid)
        assert isolated_lease.sentinel.exists()
        assert stat.S_IMODE(isolated_lease.sentinel.stat().st_mode) == 0o400
        blocked = _run(isolated_lease, "/usr/bin/true", seconds=5)
        assert blocked.returncode == 73
        assert "unsafe or ambiguous" in blocked.stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)
        if escaped_pgid is not None and _process_group_exists(escaped_pgid):
            os.killpg(escaped_pgid, signal.SIGKILL)
            _wait_until(lambda: not _pid_exists(escaped_pid), timeout=12)
        isolated_lease.sentinel.unlink(missing_ok=True)


def test_internal_holder_cannot_be_spoofed_by_legacy_environment_flag(
    isolated_lease: IsolatedLease,
    tmp_path: Path,
) -> None:
    session = tmp_path / "forged-session"
    session.mkdir(mode=0o700)
    environment = isolated_lease.env.copy()
    environment["NLX_DNS_CUTOVER_ALL_LOCKS_HELD"] = "1"
    token = "a" * 32

    outcome = subprocess.run(
        [
            str(isolated_lease.script),
            "--hold",
            token,
            "2",
            str(session / "ready"),
            str(os.getpid()),
            "1",
            str(session / "command-owner"),
            str(session),
            str(session / "command-scope"),
            "1",
            "1",
        ],
        text=True,
        capture_output=True,
        timeout=5,
        env=environment,
        check=False,
    )

    assert outcome.returncode == 73
    assert not isolated_lease.sentinel.exists()


def test_expiry_kills_term_ignoring_command_group_and_releases_all_locks(
    isolated_lease: IsolatedLease,
    tmp_path: Path,
) -> None:
    child_pid_file = tmp_path / "expiry-child.pid"

    outcome = _run(
        isolated_lease,
        *_term_ignoring_tree(child_pid_file),
        seconds=5,
        timeout=15,
    )

    assert outcome.returncode == 75, outcome.stderr
    child_pid = int(child_pid_file.read_text(encoding="utf-8"))
    _wait_until(lambda: not _pid_exists(child_pid))
    assert not isolated_lease.sentinel.exists()
    retry = _run(isolated_lease, "/usr/bin/true", seconds=5)
    assert retry.returncode == 0, retry.stderr


def test_wrapper_termination_kills_entire_group_and_second_lease_succeeds(
    isolated_lease: IsolatedLease,
    tmp_path: Path,
) -> None:
    child_pid_file = tmp_path / "termination-child.pid"
    process = _start_tree(isolated_lease, child_pid_file)
    try:
        _wait_until(lambda: child_pid_file.exists() and isolated_lease.sentinel.exists())
        child_pid = int(child_pid_file.read_text(encoding="utf-8"))
        process.terminate()
        status, _, stderr = _finish_process(process)
        assert status == 130, stderr
        _wait_until(lambda: not _pid_exists(child_pid))
        _wait_until(lambda: not isolated_lease.sentinel.exists())
        retry = _run(isolated_lease, "/usr/bin/true", seconds=5)
        assert retry.returncode == 0, retry.stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)


def test_holder_loss_is_cleaned_by_original_wrapper_after_exact_drain(
    isolated_lease: IsolatedLease,
    tmp_path: Path,
) -> None:
    child_pid_file = tmp_path / "holder-loss-child.pid"
    process = _start_tree(isolated_lease, child_pid_file)
    try:
        _wait_until(lambda: child_pid_file.exists() and isolated_lease.sentinel.exists())
        holder_pid = int(_sentinel_values(isolated_lease.sentinel)["owner_pid"])
        child_pid = int(child_pid_file.read_text(encoding="utf-8"))
        os.kill(holder_pid, signal.SIGKILL)
        status, _, stderr = _finish_process(process)
        assert status == 75, stderr
        _wait_until(lambda: not _pid_exists(child_pid))
        _wait_until(lambda: not isolated_lease.sentinel.exists())

        retry = _run(isolated_lease, "/usr/bin/true", seconds=5)
        assert retry.returncode == 0, retry.stderr
        assert not isolated_lease.sentinel.exists()
        assert not isolated_lease.quarantine.exists()
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)


def test_parent_sigkill_is_recovered_by_holder_without_process_escape(
    isolated_lease: IsolatedLease,
    tmp_path: Path,
) -> None:
    child_pid_file = tmp_path / "parent-loss-child.pid"
    process = _start_tree(isolated_lease, child_pid_file)
    try:
        _wait_until(lambda: child_pid_file.exists() and isolated_lease.sentinel.exists())
        child_pid = int(child_pid_file.read_text(encoding="utf-8"))
        process.kill()
        process.communicate(timeout=20)
        assert process.returncode == -signal.SIGKILL
        _wait_until(lambda: not _pid_exists(child_pid), timeout=12)
        _wait_until(lambda: not isolated_lease.sentinel.exists(), timeout=8)
        retry = _run(isolated_lease, "/usr/bin/true", seconds=5)
        assert retry.returncode == 0, retry.stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)


@pytest.mark.parametrize("corruption", ["mode", "mtime", "duplicate"])
def test_ambiguous_or_corrupt_active_sentinel_stops_command_and_remains_blocked(
    isolated_lease: IsolatedLease,
    corruption: str,
) -> None:
    process = subprocess.Popen(
        [str(isolated_lease.script), "--seconds", "20", "--", "/bin/sleep", "30"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=isolated_lease.env,
    )
    try:
        _wait_until(lambda: isolated_lease.sentinel.exists())
        values = _sentinel_values(isolated_lease.sentinel)
        if corruption == "mode":
            isolated_lease.sentinel.chmod(0o644)
        elif corruption == "mtime":
            changed = int(values["created_epoch"]) - 120
            os.utime(isolated_lease.sentinel, (changed, changed))
        else:
            with isolated_lease.sentinel.open("a", encoding="utf-8") as stream:
                stream.write(f"lease_token={values['lease_token']}\n")

        status, _, stderr = _finish_process(process)
        assert status == 75, stderr
        assert isolated_lease.sentinel.exists()
        blocked = _run(isolated_lease, "/usr/bin/true", seconds=5)
        assert blocked.returncode == 73
        assert "unsafe or ambiguous" in blocked.stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)
        isolated_lease.sentinel.unlink(missing_ok=True)


def test_expired_dead_exact_sentinel_is_quarantined_and_persistently_blocked(
    isolated_lease: IsolatedLease,
) -> None:
    now = int(time.time())
    created = now - 10
    sentinel = isolated_lease.sentinel
    sentinel.write_text(
        "\n".join(
            [
                "version=1",
                "owner_pid=99999999",
                f"owner_started_epoch={created - 1}",
                f"lease_token={'b' * 32}",
                f"created_epoch={created}",
                f"expires_epoch={created + 2}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    sentinel.chmod(stat.S_IRUSR | stat.S_IWUSR)
    os.utime(sentinel, (created, created))

    outcome = _run(isolated_lease, "/usr/bin/true", seconds=5)

    assert outcome.returncode == 73, outcome.stderr
    assert "stale sentinel quarantined but remains blocked" in outcome.stderr
    assert sentinel.exists()
    assert "state=unresolved_stale_lease" in sentinel.read_text(encoding="utf-8")
    raw = [
        path
        for path in isolated_lease.quarantine.glob("sentinel.*")
        if not path.name.endswith(".evidence")
    ]
    evidence = list(isolated_lease.quarantine.glob("sentinel.*.evidence"))
    assert len(raw) == 1
    assert len(evidence) == 1
    assert raw[0].read_text(encoding="utf-8").startswith("version=1\n")
    evidence_text = evidence[0].read_text(encoding="utf-8")
    assert "reason=expired_owner_dead" in evidence_text
    assert "source_sha256=" in evidence_text

    second = _run(isolated_lease, "/usr/bin/true", seconds=5)
    assert second.returncode == 73
    assert "unsafe or ambiguous" in second.stderr


def test_second_lease_is_refused_while_first_owns_kernel_locks(
    isolated_lease: IsolatedLease,
) -> None:
    first = subprocess.Popen(
        [str(isolated_lease.script), "--seconds", "20", "--", "/bin/sleep", "30"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=isolated_lease.env,
    )
    try:
        _wait_until(lambda: isolated_lease.sentinel.exists())
        second = _run(isolated_lease, "/usr/bin/true", seconds=5)
        assert second.returncode == 75
        assert "repair worker is active" in second.stderr
    finally:
        if first.poll() is None:
            first.terminate()
        first.communicate(timeout=10)

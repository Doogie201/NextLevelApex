from __future__ import annotations

import fcntl
import os
import plistlib
import re
import select
import signal
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SUPERVISOR = ROOT / "assets" / "bin" / "nextlevelapex-dns-process-supervisor.sh"
HEALTH_PLIST = ROOT / "assets" / "launch_agents" / "com.nextlevelapex.dns-health.plist.j2"
RECONCILER = ROOT / "assets" / "bin" / "dns-watchdog-reconcile.sh"
SYSTEM_PERL = Path("/usr/bin/perl")


pytestmark = pytest.mark.skipif(
    os.name != "posix" or not SYSTEM_PERL.exists(),
    reason="the process-group supervisor requires the macOS system Perl runtime",
)


def _run_supervisor(
    timeout: int, command: list[str], *, subprocess_timeout: float = 10
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(SUPERVISOR), "--timeout", str(timeout), "--", *command],
        check=False,
        capture_output=True,
        text=True,
        timeout=subprocess_timeout,
    )


def _field(output: str, name: str) -> int:
    match = re.search(rf"(?:^|\s){re.escape(name)}=([0-9]+)(?:\s|$)", output)
    assert match is not None, f"missing {name}=... in {output!r}"
    return int(match.group(1))


def _group_exists(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    return True


def _pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _assert_group_absent(pgid: int) -> None:
    assert pgid > 1
    assert pgid != os.getpgrp()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if not _group_exists(pgid):
            return
        time.sleep(0.05)
    pytest.fail(f"process group {pgid} leaked after supervisor exit")


def _assert_pid_absent(pid: int) -> None:
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if not _pid_exists(pid):
            return
        time.sleep(0.05)
    pytest.fail(f"process {pid} leaked after supervisor exit")


def test_fast_success_and_nonzero_status_are_preserved() -> None:
    success = _run_supervisor(3, ["/bin/sh", "-c", "exit 0"])
    failure = _run_supervisor(3, ["/bin/sh", "-c", "exit 37"])

    assert success.returncode == 0, success.stderr
    assert failure.returncode == 37, failure.stderr


def test_direct_child_status_waits_for_same_group_descendant() -> None:
    payload = r'''
        $| = 1;
        print "LEADER=$$ PGID=" . getpgrp() . "\n";
        my $child = fork();
        die "fork failed: $!" unless defined $child;
        if ($child == 0) {
            select(undef, undef, undef, 0.8);
            exit 0;
        }
        exit 23;
    '''
    started = time.monotonic()
    result = _run_supervisor(4, [str(SYSTEM_PERL), "-e", payload])
    elapsed = time.monotonic() - started

    leader = _field(result.stdout, "LEADER")
    pgid = _field(result.stdout, "PGID")
    assert leader == pgid
    assert result.returncode == 23, result.stderr
    assert elapsed >= 0.65
    _assert_group_absent(pgid)


def test_deadline_kills_term_ignoring_grandchild_and_returns_124() -> None:
    payload = r'''
        $| = 1;
        my $child = fork();
        die "fork failed: $!" unless defined $child;
        if ($child == 0) {
            $SIG{TERM} = 'IGNORE';
            $SIG{HUP} = 'IGNORE';
            $SIG{INT} = 'IGNORE';
            print "GRANDCHILD=$$ PGID=" . getpgrp() . "\n";
            while (1) { select(undef, undef, undef, 1) }
        }
        print "LEADER=$$ PGID=" . getpgrp() . "\n";
        exit 0;
    '''
    started = time.monotonic()
    result = _run_supervisor(
        1,
        [str(SYSTEM_PERL), "-e", payload],
        subprocess_timeout=8,
    )
    elapsed = time.monotonic() - started

    leader = _field(result.stdout, "LEADER")
    grandchild = _field(result.stdout, "GRANDCHILD")
    pgid = _field(result.stdout, "PGID")
    assert leader == pgid
    assert result.returncode == 124, result.stderr
    assert 2.8 <= elapsed < 6
    assert "deadline of 1s exceeded" in result.stderr
    _assert_group_absent(pgid)
    _assert_pid_absent(grandchild)


def test_supervisor_term_drains_entire_group_without_leaks(tmp_path: Path) -> None:
    lock_path = tmp_path / "payload.lock"
    payload = r'''
        $| = 1;
        $SIG{TERM} = 'IGNORE';
        $SIG{HUP} = 'IGNORE';
        $SIG{INT} = 'IGNORE';
        open(my $lock, '>', $ARGV[0]) or die "open lock failed: $!";
        flock($lock, 2) or die "lock failed: $!";
        my $child = fork();
        die "fork failed: $!" unless defined $child;
        if ($child == 0) {
            while (1) { select(undef, undef, undef, 1) }
        }
        print "LEADER=$$ CHILD=$child PGID=" . getpgrp() . "\n";
        while (1) { select(undef, undef, undef, 1) }
    '''
    process = subprocess.Popen(
        [
            str(SUPERVISOR),
            "--timeout",
            "20",
            "--",
            str(SYSTEM_PERL),
            "-e",
            payload,
            str(lock_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None
    assert process.stderr is not None
    pgid: int | None = None
    child: int | None = None
    try:
        readable, _, _ = select.select([process.stdout.fileno()], [], [], 4)
        assert readable, "payload did not report its process group"
        ready_line = process.stdout.readline().decode()
        leader = _field(ready_line, "LEADER")
        child = _field(ready_line, "CHILD")
        pgid = _field(ready_line, "PGID")
        assert leader == pgid
        assert os.getsid(leader) == leader

        os.kill(process.pid, signal.SIGTERM)
        stdout_tail, stderr = process.communicate(timeout=7)
        assert stdout_tail == b""
        assert process.returncode == 128 + signal.SIGTERM, stderr.decode()
        assert "received signal 15" in stderr.decode()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=2)
        if pgid is not None and _group_exists(pgid):
            os.killpg(pgid, signal.SIGKILL)

    assert pgid is not None
    assert child is not None
    _assert_group_absent(pgid)
    _assert_pid_absent(child)
    with lock_path.open("a") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_launch_agent_and_reconciler_install_the_bounded_supervisor() -> None:
    supervisor_path = (
        "/Users/test/Library/Application Support/NextLevelApex/bin/"
        "nextlevelapex-dns-process-supervisor.sh"
    )
    health_path = (
        "/Users/test/Library/Application Support/NextLevelApex/bin/" "dns-stack-healthcheck.sh"
    )
    rendered = (
        HEALTH_PLIST.read_text()
        .replace("{{ SUPERVISOR_PATH }}", supervisor_path)
        .replace("{{ HEALTHCHECK_PATH }}", health_path)
        .replace("{{ WORKING_DIRECTORY }}", "/Users/test")
        .replace(
            "{{ LOG_PATH }}",
            "/Users/test/Library/Logs/NextLevelApex/dns-health.launchd.log",
        )
    )
    parsed = plistlib.loads(rendered.encode())

    assert parsed["ProgramArguments"] == [
        supervisor_path,
        "--timeout",
        "270",
        "--",
        "/bin/zsh",
        health_path,
    ]
    assert int(parsed["ProgramArguments"][2]) < parsed["StartInterval"]

    reconciler = RECONCILER.read_text()
    assert "/bin/sleep" not in SUPERVISOR.read_text()
    assert 'check_script "$SOURCE_SUPERVISOR" "$INSTALLED_SUPERVISOR"' in reconciler
    assert 'install_atomic "$SOURCE_SUPERVISOR" "$INSTALLED_SUPERVISOR" 700' in reconciler
    assert "SUPERVISOR_SHA256=%s" in reconciler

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


def _assert_pid_absent(pid: int, timeout: float = 2) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pid_exists(pid):
            return
        time.sleep(0.05)
    pytest.fail(f"process {pid} leaked after supervisor exit")


def _perl_string(value: str | Path) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def _write_hanging_probe(
    tmp_path: Path,
    *,
    command: str = "/usr/sbin/lsof",
    outer_parent_only: bool = False,
    close_stdout: bool = False,
) -> tuple[Path, Path]:
    probe = tmp_path / "hanging-probe"
    record = tmp_path / "probe.pid"
    condition = "getpgrp() != getppid()" if outer_parent_only else "1"
    probe.write_text(
        "#!/usr/bin/perl\n"
        "use strict; use warnings; use Fcntl qw(O_CREAT O_EXCL O_WRONLY);\n"
        f"if ({condition} && sysopen(my $record, {_perl_string(record)}, "
        "O_CREAT | O_EXCL | O_WRONLY, 0600)) {\n"
        "    print {$record} \"$$\\n\"; close($record);\n"
        "    $SIG{TERM} = 'IGNORE'; $SIG{HUP} = 'IGNORE'; $SIG{INT} = 'IGNORE';\n"
        + ("    close(STDOUT);\n" if close_stdout else "")
        + "    while (1) { select(undef, undef, undef, 1) }\n"
        "}\n"
        f"exec {{{_perl_string(command)}}} {_perl_string(command)}, @ARGV;\n",
        encoding="utf-8",
    )
    probe.chmod(0o700)
    return probe, record


def _wait_for_pid_record(record: Path, timeout: float = 4) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if record.exists() and record.read_text().strip():
            return int(record.read_text().strip())
        time.sleep(0.02)
    pytest.fail(f"probe did not record its pid: {record}")


@pytest.mark.parametrize("close_stdout", [False, True])
def test_system_probe_read_and_post_eof_wait_are_bounded(
    tmp_path: Path, close_stdout: bool
) -> None:
    probe, record = _write_hanging_probe(tmp_path, close_stdout=close_stdout)
    harness = tmp_path / "capture-harness.pl"
    prefix = SUPERVISOR.read_text().split("my $parent_received_signal = 0;", 1)[0]
    harness.write_text(
        prefix
        + f"my ($output, $status) = capture_system_output({_perl_string(probe)});\n"
        + 'print defined($output) ? "defined=1\\n" : "defined=0\\n";\n',
        encoding="utf-8",
    )
    started = time.monotonic()
    try:
        result = subprocess.run(
            [str(SYSTEM_PERL), str(harness), "--timeout", "20", "--", "/usr/bin/true"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        elapsed = time.monotonic() - started

        assert result.returncode == 0, result.stderr
        assert result.stdout == "defined=0\n"
        assert "system probe failed" in result.stderr
        assert 2 <= elapsed < 4
        _assert_pid_absent(int(record.read_text()))
    finally:
        if record.exists() and record.read_text().strip():
            pid = int(record.read_text().strip())
            if _pid_exists(pid):
                os.kill(pid, signal.SIGKILL)


@pytest.mark.parametrize(
    ("probe_kind", "timeout", "stop_signal", "expected_status"),
    [
        ("lsof", 20, None, 125),
        ("lsof", 20, signal.SIGTERM, 128 + signal.SIGTERM),
        ("lsof", 20, signal.SIGKILL, -signal.SIGKILL),
        ("lsof", 1, None, 124),
        ("ps", 20, None, 125),
        ("ps", 20, signal.SIGTERM, 128 + signal.SIGTERM),
        ("ps", 20, signal.SIGKILL, -signal.SIGKILL),
    ],
)
def test_hanging_guardian_or_parent_probe_drains_and_preserves_status(
    tmp_path: Path,
    probe_kind: str,
    timeout: int,
    stop_signal: int | None,
    expected_status: int,
) -> None:
    real_command = "/bin/ps" if probe_kind == "ps" else "/usr/sbin/lsof"
    probe, record = _write_hanging_probe(
        tmp_path, command=real_command, outer_parent_only=probe_kind == "ps"
    )
    isolated = tmp_path / "nextlevelapex-dns-process-supervisor.sh"
    source = SUPERVISOR.read_text()
    if probe_kind == "ps":
        source = source.replace("'/bin/ps', '-p'", f"{_perl_string(probe)}, '-p'", 1)
    else:
        source = source.replace(
            "my $LSOF = '/usr/sbin/lsof';", f"my $LSOF = {_perl_string(probe)};", 1
        )
    isolated.write_text(source, encoding="utf-8")
    isolated.chmod(0o700)
    scope_dir = tmp_path / "scopes"
    scope_dir.mkdir(mode=0o700)
    payload_record = tmp_path / "payload.pid"
    payload = (
        "$SIG{TERM} = 'IGNORE'; "
        f"open(my $record, '>', {_perl_string(payload_record)}) or die $!; "
        'print {$record} "$$\\n"; close($record); '
        "while (1) { select(undef, undef, undef, 1) }"
    )
    process = subprocess.Popen(
        [str(isolated), "--timeout", str(timeout), "--", str(SYSTEM_PERL), "-e", payload],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "TMPDIR": str(scope_dir)},
    )
    probe_pid: int | None = None
    try:
        probe_pid = _wait_for_pid_record(record)
        if stop_signal is not None:
            os.kill(process.pid, stop_signal)
        _, stderr = process.communicate(timeout=10)
        assert process.returncode == expected_status, stderr
        _assert_pid_absent(probe_pid, timeout=5)
        if payload_record.exists():
            _assert_pid_absent(int(payload_record.read_text()))
        assert not list(scope_dir.iterdir()), stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=2)
        for candidate in (record, payload_record):
            if candidate.exists() and candidate.read_text().strip():
                pid = int(candidate.read_text().strip())
                if _pid_exists(pid):
                    os.kill(pid, signal.SIGKILL)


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


def test_direct_child_status_waits_for_double_forked_setsid_descendant() -> None:
    payload = r'''
        use POSIX qw(_exit setsid);
        $| = 1;
        my $child = fork();
        die "fork failed: $!" unless defined $child;
        if ($child == 0) {
            setsid() >= 0 or die "setsid failed: $!";
            my $grandchild = fork();
            die "fork failed: $!" unless defined $grandchild;
            _exit(0) if $grandchild != 0;
            print "DETACHED=$$ PGID=" . getpgrp() . "\n";
            select(undef, undef, undef, 0.8);
            _exit(0);
        }
        exit 23;
    '''
    started = time.monotonic()
    result = _run_supervisor(4, [str(SYSTEM_PERL), "-e", payload])
    elapsed = time.monotonic() - started

    detached = _field(result.stdout, "DETACHED")
    detached_pgid = _field(result.stdout, "PGID")
    assert detached != detached_pgid
    assert result.returncode == 23, result.stderr
    assert 0.65 <= elapsed < 3
    _assert_pid_absent(detached)


def test_deadline_drains_double_forked_setsid_descendant() -> None:
    payload = r'''
        use POSIX qw(_exit setsid);
        $| = 1;
        my $child = fork();
        die "fork failed: $!" unless defined $child;
        if ($child == 0) {
            setsid() >= 0 or die "setsid failed: $!";
            my $grandchild = fork();
            die "fork failed: $!" unless defined $grandchild;
            _exit(0) if $grandchild != 0;
            $SIG{TERM} = 'IGNORE';
            $SIG{HUP} = 'IGNORE';
            $SIG{INT} = 'IGNORE';
            print "DETACHED=$$ PGID=" . getpgrp() . "\n";
            while (1) { select(undef, undef, undef, 1) }
        }
        exit 0;
    '''
    result = _run_supervisor(
        1,
        [str(SYSTEM_PERL), "-e", payload],
        subprocess_timeout=8,
    )

    detached = _field(result.stdout, "DETACHED")
    assert result.returncode == 124, result.stderr
    assert "deadline of 1s exceeded" in result.stderr
    _assert_pid_absent(detached)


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


def test_parent_sigkill_guardian_drains_double_forked_setsid_descendant() -> None:
    payload = r'''
        use POSIX qw(_exit setsid);
        $| = 1;
        $SIG{TERM} = 'IGNORE';
        $SIG{HUP} = 'IGNORE';
        $SIG{INT} = 'IGNORE';
        my $child = fork();
        die "fork failed: $!" unless defined $child;
        if ($child == 0) {
            setsid() >= 0 or die "setsid failed: $!";
            my $grandchild = fork();
            die "fork failed: $!" unless defined $grandchild;
            _exit(0) if $grandchild != 0;
            $SIG{TERM} = 'IGNORE';
            $SIG{HUP} = 'IGNORE';
            $SIG{INT} = 'IGNORE';
            print "DETACHED=$$ PGID=" . getpgrp() . "\n";
            while (1) { select(undef, undef, undef, 1) }
        }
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
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None
    assert process.stderr is not None
    detached: int | None = None
    try:
        readable, _, _ = select.select([process.stdout.fileno()], [], [], 4)
        assert readable, "detached payload did not report its identity"
        ready_line = process.stdout.readline().decode()
        detached = _field(ready_line, "DETACHED")

        os.kill(process.pid, signal.SIGKILL)
        _, stderr = process.communicate(timeout=8)
        assert process.returncode == -signal.SIGKILL
        assert "parent liveness lost" in stderr.decode()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=2)
        if detached is not None and _pid_exists(detached):
            os.kill(detached, signal.SIGKILL)

    assert detached is not None
    _assert_pid_absent(detached)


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
    assert (
        'stage_install "$SOURCE_SUPERVISOR" "$INSTALLED_SUPERVISOR" 700 ' '"$SUPERVISOR_STAGE"'
    ) in reconciler
    assert "SUPERVISOR_SHA256=%s" in reconciler

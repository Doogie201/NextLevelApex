"""Execute the production transaction against a file-backed PF test double."""

import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets/bin/dns-pf-enable.sh"
STOCK = '''scrub-anchor "com.apple/*"
nat-anchor "com.apple/*"
rdr-anchor "com.apple/*"
dummynet-anchor "com.apple/*"
anchor "com.apple/*"
load anchor "com.apple" from "/etc/pf.anchors/com.apple"
'''
LIVE = '''scrub-anchor "com.apple/*" all fragment reassemble
scrub-anchor "com.apple.internet-sharing" all fragment reassemble
anchor "com.apple/*" all
anchor "com.apple.internet-sharing" all
'''
NAT = 'nat-anchor "com.apple/*" all\nrdr-anchor "com.apple.internet-sharing" all\n'


@pytest.fixture
def recovery(tmp_path):
    source = SOURCE.read_text()
    functions = source[source.index("normalized_config()") : source.index("token_in_references()")]
    # File ownership and PF syscalls are the mocked boundaries. The production
    # classifier, staging, rollback, and postcondition code execute unchanged.
    functions = functions.replace("/sbin/pfctl", str(tmp_path / "pfctl"))
    functions = functions.replace("/usr/bin/stat", str(tmp_path / "stat"))
    functions = functions.replace("/usr/bin/install", str(tmp_path / "install"))
    (tmp_path / "pfctl").write_text(f"#!{sys.executable}\n" + '''
import os, pathlib, sys
p = pathlib.Path(os.environ["PF_TEST"])
a = sys.argv[1:]
def read(n): return (p/n).read_text()
def write(n, s): (p/n).write_text(s)
if a[:1] == ["-vnf"]:
    if a[1] == str(p/"anchor"):
        print("pass quick on lo0 all\\nblock return out quick on ! lo0 all")
    sys.exit(0)
if a == ["-sr"]: print(read("filter"), end="")
elif a == ["-sn"]: print(read("nat"), end="")
elif a[:2] == ["-a", "com.nextlevelapex.dns"]:
    if a[2] == "-sr": print(read("child"), end="")
    elif a[2] == "-sn": print(read("childnat"), end="")
    elif a[2] == "-f":
        if os.environ.get("FAIL_CHILD"): sys.exit(1)
        write("child", "pass quick on lo0 all\\nblock return out quick on ! lo0 all\\n")
    else: sys.exit(99)
elif a[:2] == ["-R", "-f"]:
    if os.environ.get("FAIL_LOAD") and a[2].endswith("filter.after"): sys.exit(1)
    write("filter", pathlib.Path(a[2]).read_text())
    if os.environ.get("BAD_AFTER") and a[2].endswith("filter.after"):
        write("nat", "unexpected NAT change\\n")
    with (p/"mutations").open("a") as f: f.write("filter-load\\n")
else: sys.exit(99)
''')
    (tmp_path / "stat").write_text(
        '#!/bin/sh\nif [ -d "$3" ]; then echo root:wheel:700; else echo root:wheel:600; fi\n'
    )
    (tmp_path / "install").write_text('#!/bin/sh\n/bin/cp "$7" "$8"\n')
    for name in ("pfctl", "stat", "install"):
        (tmp_path / name).chmod(0o755)
    (tmp_path / "main").write_text(STOCK)
    (tmp_path / "filter").write_text(LIVE)
    (tmp_path / "nat").write_text(NAT)
    (tmp_path / "child").write_text("")
    (tmp_path / "childnat").write_text("")
    (tmp_path / "anchor").write_text((ROOT / "assets/pf/com.nextlevelapex.dns").read_text())
    harness = '''#!/bin/sh
set -eu
umask 077
MAIN_FILE="$PF_TEST/main"
ANCHOR_FILE="$PF_TEST/anchor"
ANCHOR_NAME=com.nextlevelapex.dns
REPAIR_DIR="$PF_TEST/backup"
repair_pending=false
repair_disk_changed=false
repair_live_changed=false
log() { printf '%s\\n' "$*"; }
fail() { printf 'ERROR: %s\\n' "$*" >&2; exit 1; }
validate_root_file() { [ -f "$1" ] && [ ! -L "$1" ] || fail unsafe; }
'''
    harness += functions + '\ntrap rollback_attachment EXIT\nrepair_missing_attachment\n'
    (tmp_path / "run.sh").write_text(harness)

    def run(**env):
        return subprocess.run(
            ["/bin/sh", str(tmp_path / "run.sh")],
            env={**os.environ, "PF_TEST": str(tmp_path), **env},
            capture_output=True,
            text=True,
            timeout=8,
        )

    return tmp_path, run


def test_missing_repaired_and_repeat_is_noop(recovery):
    p, run = recovery
    result = run()
    assert result.returncode == 0, result.stderr
    assert (p / "main").read_text().replace(
        'anchor "com.nextlevelapex.dns"\nload anchor "com.nextlevelapex.dns" from "/etc/pf.anchors/com.nextlevelapex.dns"\n',
        "",
    ) == STOCK
    assert (p / "filter").read_text().replace('anchor "com.nextlevelapex.dns" all\n', "") == LIVE
    assert (p / "nat").read_text() == NAT
    before = {x.name: x.read_bytes() for x in (p / "backup").iterdir()}
    assert run().returncode == 0
    assert (p / "mutations").read_text() == "filter-load\n"
    assert before == {x.name: x.read_bytes() for x in (p / "backup").iterdir()}


@pytest.mark.parametrize(
    "target,extra",
    [
        ("main", 'anchor "com.nextlevelapex.dns"\n'),
        ("main", 'anchor "vpn"\n'),
        ("filter", 'anchor "vpn" all\n'),
        ("filter", 'anchor "com.nextlevelapex.dns" all\n'),
        ("child", 'block all\n'),
        ("childnat", 'nat on en0 all -> 1.2.3.4\n'),
    ],
)
def test_ambiguous_input_refused_without_mutation(recovery, target, extra):
    p, run = recovery
    with (p / target).open("a") as f:
        f.write(extra)
    before = {n: (p / n).read_bytes() for n in ("main", "filter", "nat", "child")}
    assert run().returncode != 0
    assert before == {n: (p / n).read_bytes() for n in before}
    assert not (p / "mutations").exists()


@pytest.mark.parametrize("failure", ["FAIL_CHILD", "FAIL_LOAD", "BAD_AFTER"])
def test_failure_rolls_back_and_latches(recovery, failure):
    p, run = recovery
    result = run(**{failure: "1"})
    assert result.returncode != 0
    assert (p / "main").read_text() == STOCK
    assert (p / "filter").read_text() == LIVE
    assert (p / "backup/status").read_text().startswith("failed")
    if failure == "BAD_AFTER":
        assert "rollback_ok=false" in (p / "backup/status").read_text()
    else:
        assert "rollback_ok=true" in (p / "backup/status").read_text()
    second = run()
    assert second.returncode != 0
    assert "automatic retry blocked" in second.stderr


def test_backup_symlink_refused(recovery):
    p, run = recovery
    (p / "backup").symlink_to(p, target_is_directory=True)
    assert run().returncode != 0
    assert (p / "main").read_text() == STOCK


def test_live_only_loss_recovers_from_healthy_disk(recovery):
    p, run = recovery
    assert run().returncode == 0
    (p / "filter").write_text(LIVE)
    assert run().returncode == 0
    assert (p / "filter").read_text().count('anchor "com.nextlevelapex.dns" all') == 1


def test_disk_only_loss_does_not_reload_main_filter(recovery):
    p, run = recovery
    assert run().returncode == 0
    (p / "main").write_text(STOCK)
    assert run().returncode == 0
    assert (p / "mutations").read_text() == "filter-load\n"


@pytest.mark.parametrize(
    "state,expected",
    [
        ("missing", "missing"),
        ("badconfig", "configuration-mismatch"),
        ("failed", "loaded-but-failing"),
        ("running_failed", "loaded-but-failing"),
        ("healthy", "ok"),
    ],
)
def test_health_guard_classification(tmp_path, state, expected):
    health = (ROOT / "assets/bin/dns-stack-healthcheck.sh").read_text()
    function = health.split("test_pf_guard() {", 1)[1].split(
        "\ntest_pf_enable_token_reference()", 1
    )[0]
    program = tmp_path / "guard"
    program.touch(mode=0o700)
    loaded = f'''path = {tmp_path}/guard.plist
program = {program}
arguments = {{
{program}
}}
run interval = 300 seconds
stdout path = {tmp_path}/guard.log
stderr path = {tmp_path}/guard.log
last exit code = {0 if state == "healthy" else 1}
'''
    if state == "running_failed":
        loaded += "state = running\n"
    if state == "badconfig":
        loaded = loaded.replace("run interval = 300", "run interval = 10")
    launch_body = "return 1" if state == "missing" else "printf '%s\\n' " + shlex.quote(loaded)
    script = f'''PF_GUARD_SCRIPT='{program}'
PF_GUARD_PLIST='{tmp_path}/guard.plist'
PF_GUARD_LOG='{tmp_path}/guard.log'
PF_GUARD_LABEL=com.nextlevelapex.dns-pf
root_owned_not_writable_by_others() {{ return 0; }}
sha256_is_exact() {{ return 0; }}
plist_has_label() {{ return 0; }}
plist_arg_equals() {{ return 0; }}
plist_arg_absent() {{ return 0; }}
plutil() {{ case "$2" in StartInterval) echo 300;; RunAtLoad) echo true;; ProcessType) echo Background;; *) echo "$PF_GUARD_LOG";; esac; }}
launchctl() {{ {launch_body}; }}
test_pf_guard() {{{function}
test_pf_guard
printf '%s\\n' "$PF_GUARD_REASON"
'''
    result = subprocess.run(
        ["/bin/zsh", "-f", "-c", script], capture_output=True, text=True, timeout=5
    )
    assert result.stdout.strip() == expected, result.stderr

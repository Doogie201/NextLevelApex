from __future__ import annotations

import shlex
import stat
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
RECONCILER = ROOT / "assets" / "bin" / "dns-watchdog-reconcile.sh"


def _function(name: str) -> str:
    marker = f"{name}()\n{{"
    source = RECONCILER.read_text(encoding="utf-8")
    return marker + source.split(marker, 1)[1].split("\n}\n", 1)[0] + "\n}\n"


def _loaded_root_job_program(variant: str) -> str:
    frontdoor_bin = "/Library/Application Support/NextLevelApex/coredns-frontdoor/coredns"
    frontdoor_config = "/Library/Application Support/NextLevelApex/coredns-frontdoor/Corefile"
    frontdoor_plist = "/Library/LaunchDaemons/com.nextlevelapex.coredns-frontdoor.plist"
    alias_plist = "/Library/LaunchDaemons/com.nextlevelapex.lo0-alias.plist"
    pf_guard = "/Library/Application Support/NextLevelApex/bin/dns-pf-ensure.sh"
    pf_plist = "/Library/LaunchDaemons/com.nextlevelapex.dns-pf.plist"
    alias_command = (
        '/sbin/ifconfig lo0 | /usr/bin/grep -q "inet 127.0.0.2 " || '
        "/sbin/ifconfig lo0 alias 127.0.0.2 up"
    )
    frontdoor_state = f"""path = {frontdoor_plist}
state = running
program = {frontdoor_bin}
arguments = {{
  {frontdoor_bin}
  -conf
  {frontdoor_config}
}}
"""
    alias_state = f"""path = {alias_plist}
state = not running
program = /bin/sh
arguments = {{
  /bin/sh
  -c
  {alias_command}
}}
last exit code = 0
run interval = 300 seconds
"""
    pf_state = f"""path = {pf_plist}
state = not running
program = {pf_guard}
arguments = {{
  {pf_guard}
}}
last exit code = 0
run interval = 300 seconds
"""

    missing_label = ""
    if variant == "missing_frontdoor":
        missing_label = "system/com.nextlevelapex.coredns-frontdoor"
    elif variant == "stale_frontdoor_program":
        frontdoor_state = frontdoor_state.replace(
            f"program = {frontdoor_bin}", "program = /tmp/stale-coredns", 1
        )
    elif variant == "missing_alias":
        missing_label = "system/com.nextlevelapex.lo0-alias"
    elif variant == "stale_alias_arguments":
        alias_state = alias_state.replace(alias_command, "/bin/false")
    elif variant == "missing_pf":
        missing_label = "system/com.nextlevelapex.dns-pf"
    elif variant == "stale_pf_interval":
        pf_state = pf_state.replace("run interval = 300", "run interval = 301")
    elif variant == "failing_pf":
        pf_state = pf_state.replace("last exit code = 0", "last exit code = 1")
    elif variant != "healthy":
        raise AssertionError(f"unknown variant: {variant}")

    assignments = {
        "INSTALLED_FRONTDOOR_BIN": frontdoor_bin,
        "INSTALLED_FRONTDOOR_CONFIG": frontdoor_config,
        "INSTALLED_FRONTDOOR_PLIST": frontdoor_plist,
        "INSTALLED_ALIAS_PLIST": alias_plist,
        "INSTALLED_PF_GUARD": pf_guard,
        "INSTALLED_PF_GUARD_PLIST": pf_plist,
        "FRONTDOOR_STATE": frontdoor_state,
        "ALIAS_STATE": alias_state,
        "PF_STATE": pf_state,
        "MISSING_LABEL": missing_label,
    }
    shell_assignments = "\n".join(
        f"{name}={shlex.quote(value)}" for name, value in assignments.items()
    )
    return (
        "set -eu\n"
        + shell_assignments
        + "\n"
        + _function("check_system_job_loaded_state")
        + _function("check_root_loaded_state")
        + "fail() { printf '%s\\n' \"$*\" >&2; exit 1; }\n"
        + "launchctl() {\n"
        + '  [ "$1" = print ] || return 64\n'
        + '  [ "$2" != "$MISSING_LABEL" ] || return 1\n'
        + '  case "$2" in\n'
        + '    system/com.nextlevelapex.coredns-frontdoor) printf "%s" "$FRONTDOOR_STATE" ;;\n'
        + '    system/com.nextlevelapex.lo0-alias) printf "%s" "$ALIAS_STATE" ;;\n'
        + '    system/com.nextlevelapex.dns-pf) printf "%s" "$PF_STATE" ;;\n'
        + "    *) return 64 ;;\n"
        + "  esac\n"
        + "}\n"
        + "check_root_loaded_state\n"
    )


@pytest.mark.parametrize("committed_before_failure", range(1, 7))
def test_install_failure_restores_exact_preimage_after_every_rename(
    tmp_path: Path, committed_before_failure: int
) -> None:
    install_bin = tmp_path / "installed" / "bin"
    launch_agents = tmp_path / "installed" / "LaunchAgents"
    backup_dir = tmp_path / "backup"
    temp_dir = tmp_path / "temp"
    install_bin.mkdir(parents=True)
    launch_agents.mkdir(parents=True)
    backup_dir.mkdir()
    temp_dir.mkdir()

    targets = [
        install_bin / "nextlevelapex-dns-process-supervisor.sh",
        install_bin / "dns-stack-selfheal.sh",
        install_bin / "nextlevelapex-dns-cutover-lease.sh",
        launch_agents / "com.nextlevelapex.dns-selfheal.plist",
        launch_agents / "com.nextlevelapex.dns-health.plist",
        install_bin / "dns-stack-healthcheck.sh",
    ]
    variable_names = [
        "INSTALLED_SUPERVISOR",
        "INSTALLED_SELFHEAL",
        "INSTALLED_LEASE",
        "INSTALLED_SELFHEAL_PLIST",
        "INSTALLED_PLIST",
        "INSTALLED_HEALTH",
    ]
    stage_names = [
        "SUPERVISOR_STAGE",
        "SELFHEAL_STAGE",
        "LEASE_STAGE",
        "SELFHEAL_PLIST_STAGE",
        "PLIST_STAGE",
        "HEALTH_STAGE",
    ]

    expected: dict[Path, tuple[bytes, int] | None] = {}
    for index, target in enumerate(targets):
        backup = backup_dir / target.name
        if index == 2:
            (backup_dir / f".absent-{target.name}").write_bytes(b"")
            expected[target] = None
        else:
            payload = f"preimage-{index}\n".encode()
            mode = 0o700 if target.suffix == ".sh" else 0o644
            target.write_bytes(payload)
            target.chmod(mode)
            backup.write_bytes(payload)
            backup.chmod(mode)
            expected[target] = (payload, mode)

    stages: list[Path] = []
    for index, target in enumerate(targets):
        stage = target.with_name(f"{target.name}.tmp.test")
        stage.write_text(f"replacement-{index}\n", encoding="utf-8")
        stage.chmod(0o600)
        stages.append(stage)

    assignments = [
        f"backup_dir={shlex.quote(str(backup_dir))}",
        f"TEMP_DIR={shlex.quote(str(temp_dir))}",
        "INSTALL_TRANSACTION_ACTIVE=false",
        "INSTALL_ROLLBACK_FAILED=false",
        "lease_checks=0",
    ]
    for variable, target in zip(variable_names, targets, strict=True):
        assignments.append(f"{variable}={shlex.quote(str(target))}")
    for variable, stage in zip(stage_names, stages, strict=True):
        assignments.append(f"{variable}={shlex.quote(str(stage))}")

    # For the first five cases, lose the lease immediately before the next
    # rename. After the sixth rename, inject the same failure shape as a final
    # check_content rejection.
    fail_on_lease_check = committed_before_failure + 1 if committed_before_failure < 6 else 0
    assignments.append(f"fail_on_lease_check={fail_on_lease_check}")

    commits = "\n".join(
        f'commit_staged_target "${stage}" "${target}"'
        for stage, target in zip(stage_names, variable_names, strict=True)
    )
    injected_failure = (
        'fail "injected post-commit validation failure"'
        if committed_before_failure == 6
        else 'fail "lease-loss injection was not reached"'
    )
    program = (
        "set -eu\numask 077\n"
        + "\n".join(assignments)
        + "\n"
        + _function("cleanup")
        + _function("restore_installed_target")
        + _function("rollback_install_transaction")
        + _function("commit_staged_target")
        + "fail() { printf '%s\\n' \"$*\" >&2; exit 1; }\n"
        + "test_cutover_lease() {\n"
        + "  lease_checks=$((lease_checks + 1))\n"
        + '  [ "$fail_on_lease_check" -eq 0 ] || '
        + '[ "$lease_checks" -ne "$fail_on_lease_check" ]\n'
        + "}\n"
        + "trap cleanup EXIT\n"
        + "trap 'exit 129' HUP\ntrap 'exit 130' INT\ntrap 'exit 143' TERM\n"
        + "INSTALL_TRANSACTION_ACTIVE=true\n"
        + commits
        + "\n"
        + injected_failure
        + "\n"
    )

    result = subprocess.run(["/bin/sh", "-c", program], text=True, capture_output=True, check=False)

    assert result.returncode == 1, result.stderr
    assert "prior installed set restored" in result.stderr
    for target, preimage in expected.items():
        if preimage is None:
            assert not target.exists()
        else:
            payload, mode = preimage
            assert target.read_bytes() == payload
            assert stat.S_IMODE(target.stat().st_mode) == mode
    assert all(not stage.exists() for stage in stages)


def test_loaded_root_job_contract_accepts_the_exact_three_jobs() -> None:
    result = subprocess.run(
        ["/bin/sh", "-c", _loaded_root_job_program("healthy")],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_install_proves_root_recovery_plane_before_and_after_renames() -> None:
    source = RECONCILER.read_text(encoding="utf-8")
    install_start = source.index('fail "--install requires a live canonical cutover lease"')
    transaction_start = source.index("INSTALL_TRANSACTION_ACTIVE=true", install_start)
    final_rename = source.index(
        'commit_staged_target "$HEALTH_STAGE" "$INSTALLED_HEALTH"',
        transaction_start,
    )
    transaction_commit = source.index("INSTALL_TRANSACTION_ACTIVE=false", final_rename)

    for proof in (
        "check_root_frontdoor",
        "check_root_pf_assets",
        "check_root_loaded_state",
        "check_pf_enable_loaded_state",
    ):
        assert install_start < source.index(proof, install_start) < transaction_start
    assert final_rename < source.index("check_content", final_rename) < transaction_commit
    assert final_rename < source.index("check_root_loaded_state", final_rename) < transaction_commit
    assert (
        final_rename
        < source.index("check_pf_enable_loaded_state", final_rename)
        < transaction_commit
    )


@pytest.mark.parametrize(
    "variant",
    [
        "missing_frontdoor",
        "stale_frontdoor_program",
        "missing_alias",
        "stale_alias_arguments",
        "missing_pf",
        "stale_pf_interval",
        "failing_pf",
    ],
)
def test_loaded_root_job_contract_rejects_each_absent_or_stale_job(
    variant: str,
) -> None:
    result = subprocess.run(
        ["/bin/sh", "-c", _loaded_root_job_program(variant)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0, variant

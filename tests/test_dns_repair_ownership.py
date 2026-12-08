from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HEALTH = ROOT / "assets/bin/dns-stack-healthcheck.sh"
SELFHEAL = ROOT / "assets/bin/dns-stack-selfheal.sh"
CONTAINER_ID = "a" * 64


def _function(path: Path, name: str) -> str:
    marker = f"{name}() {{"
    return marker + path.read_text().split(marker, 1)[1].split("\n}\n", 1)[0] + "\n}\n"


def _run(program: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/zsh", "-c", "set -u\nset -o pipefail\n" + program],
        capture_output=True,
        text=True,
        check=False,
        timeout=8,
    )


@pytest.mark.parametrize("script", [HEALTH, SELFHEAL], ids=lambda path: path.stem)
@pytest.mark.parametrize("evidence", ["both", "query_only", "forward_only"])
def test_binary_pihole_log_preserves_exact_query_and_forward_proof(
    script: Path, evidence: str, tmp_path: Path
) -> None:
    log = tmp_path / "pihole.log"
    records = "printf 'old\\000binary data\\n' > \"$TEST_LOG\"\n"
    if evidence in {"both", "query_only"}:
        records += 'printf \'query[A] %s from 192.168.64.1\\n\' "$5" >> "$TEST_LOG"\n'
    if evidence in {"both", "forward_only"}:
        records += 'printf \'forwarded %s to 192.168.5.2#5053\\n\' "$5" >> "$TEST_LOG"\n'
    program = (
        f"TEST_LOG={shlex.quote(str(log))}\n"
        f"pihole_container_id_by_name() {{ printf '{CONTAINER_ID}'; }}\n"
        "sleep() { :; }\nbounded_sleep() { :; }\n"
        "dscacheutil() {\n" + records + "}\n"
        "docker_colima() {\n"
        '  [ "$1" = exec ] || return 99\n'
        "  shift 2\n"
        '  [ "$1" = grep ] || return 99\n'
        "  shift\n"
        '  command grep "$1" "$2" "$TEST_LOG"\n'
        "}\n"
        + _function(script, "test_system_pihole_correlation")
        + "test_system_pihole_correlation\n"
    )
    result = _run(program)
    assert result.returncode == (0 if evidence == "both" else 1), result.stderr
    assert b"\0" in log.read_bytes()


def _repair_harness(
    trace: Path,
    *,
    dig_rc: int = 0,
    bridge_ok: bool = True,
    correlation_ok: bool = True,
    filtering_ok: bool = True,
    spec_ok: bool = True,
    health: str = "healthy",
) -> str:
    functions = "\n".join(
        _function(SELFHEAL, name)
        for name in (
            "test_pihole_internal_dns",
            "classify_repair_mode",
            "prepare_pihole_mutation_target",
            "run_worker",
        )
    )
    # All host/service/privileged boundaries are test doubles. Production
    # classification, target recheck and worker mutation dispatch run unchanged.
    return f"""
TEST_TRACE={shlex.quote(str(trace))}
COLIMA_LABEL=colima-test
WORKER_LOCK_OWNER_FILE=unused-test-file
WORKER_DEADLINE_EPOCH=1
USER_PRIVACY_FRONT_READY=true
MUTATION_ATTEMPT_COMMITTED=false
mutation_refusal_detail=test
pihole_container_id_by_name() {{ printf '{CONTAINER_ID}'; }}
colima_bounded() {{ return 0; }}
launchctl() {{ return 0; }}
test_pihole_static_contract() {{ return {0 if spec_ok else 1}; }}
test_pihole_contract() {{ return {0 if bridge_ok else 1}; }}
test_system_pihole_correlation() {{ return {0 if correlation_ok else 1}; }}
test_pihole_filtering() {{ return {0 if filtering_ok else 1}; }}
docker_colima() {{
  case "$1" in
    info) return 0 ;;
    inspect)
      case "$*" in
        *State.Running*) printf true ;;
        *State.Health*) printf '{health}' ;;
        *) return 99 ;;
      esac ;;
    exec)
      printf 'probe %s\\n' "$*" >> "$TEST_TRACE"
      [ {dig_rc} -eq 0 ] && printf '"dnsmasq-pi-hole"\\n'
      return {dig_rc} ;;
    restart) printf 'restart %s\\n' "$2" >> "$TEST_TRACE" ;;
    *) return 99 ;;
  esac
}}
process_start_epoch() {{ printf 1; }}
write_owner_metadata() {{ return 0; }}
worker_release_owner() {{ :; }}
worker_deadline_exceeded() {{ exit 124; }}
arm_worker_deadline() {{ return 0; }}
log_human() {{ :; }}
refuse_mutation_during_cutover() {{ return 0; }}
repair_privacy_services() {{ return 0; }}
test_local_private_path() {{ return 1; }}
mutation_preflight() {{ return 0; }}
run_repair_mutation() {{
  shift 2
  MUTATION_ATTEMPT_COMMITTED=true
  "$@"
}}
verify_recovery() {{ return 0; }}
worker_result_and_exit() {{ printf 'result=%s\\n' "$1"; exit "$3"; }}
{functions}
"""


@pytest.mark.parametrize(
    ("settings", "expected_mode"),
    [
        ({"correlation_ok": False}, "system_correlation_unproven"),
        ({"bridge_ok": False}, "pihole_bridge_unproven"),
        ({"filtering_ok": False}, "filtering_unproven"),
        ({"health": "unhealthy"}, "pihole_healthcheck_unproven"),
        ({"dig_rc": 124}, "pihole_internal_unproven"),
        ({"dig_rc": 127}, "pihole_internal_unproven"),
        ({"spec_ok": False}, "spec_drift"),
    ],
)
def test_external_or_unproven_failure_cannot_restart_healthy_pihole(
    settings: dict[str, object], expected_mode: str, tmp_path: Path
) -> None:
    trace = tmp_path / "calls"
    program = _repair_harness(trace, **settings)
    program += "printf 'mode=%s\\n' \"$(classify_repair_mode)\"\n"
    # A stale worker request must also be refused after reclassification.
    program += "run_worker pihole_path_unhealthy\n"
    result = _run(program)
    assert result.returncode == 0, result.stderr
    assert f"mode={expected_mode}\n" in result.stdout
    assert "result=fallback_safe_repair_failed" in result.stdout
    assert "restart " not in (trace.read_text() if trace.exists() else "")


@pytest.mark.parametrize(
    ("health", "expected_mode"),
    [("healthy", "pihole_path_unhealthy"), ("unhealthy", "pihole_unhealthy")],
)
def test_proven_in_container_dns_failure_permits_exact_container_repair(
    health: str, expected_mode: str, tmp_path: Path
) -> None:
    trace = tmp_path / "calls"
    program = _repair_harness(trace, dig_rc=9, health=health)
    program += 'mode="$(classify_repair_mode)"\nprintf \'mode=%s\\n\' "$mode"\nrun_worker "$mode"\n'
    result = _run(program)
    assert result.returncode == 0, result.stderr
    assert f"mode={expected_mode}\n" in result.stdout
    assert "result=recovered" in result.stdout
    calls = trace.read_text().splitlines()
    assert calls.count(f"restart {CONTAINER_ID}") == 1
    # Classification and the immediate mutation-target recheck each prove failure.
    assert len([call for call in calls if call.startswith("probe ")]) >= 3


def test_recovered_local_listener_refuses_stale_restart_target(tmp_path: Path) -> None:
    trace = tmp_path / "calls"
    program = _repair_harness(trace, correlation_ok=False)
    program += "prepare_pihole_mutation_target pihole_path_unhealthy\n"
    result = _run(program)
    assert result.returncode == 1, result.stderr
    calls = trace.read_text()
    assert "restart " not in calls
    assert "+tcp" in calls


@pytest.mark.parametrize(
    ("udp_output", "tcp_rc", "expected_rc"),
    [("dnsmasq-pi-hole", 0, 0), ("dnsmasq-pi-hole", 9, 1), ("other-server", 0, 2)],
)
def test_internal_probe_checks_both_transports_without_using_an_upstream(
    udp_output: str, tcp_rc: int, expected_rc: int, tmp_path: Path
) -> None:
    trace = tmp_path / "internal-calls"
    program = f"""
TEST_TRACE={shlex.quote(str(trace))}
docker_colima() {{
  printf '%s\\n' "$*" >> "$TEST_TRACE"
  case "$*" in
    *+tcp*)
      printf 'dnsmasq-pi-hole\\n'
      return {tcp_rc} ;;
    *) printf '%s\\n' {shlex.quote(udp_output)} ;;
  esac
}}
{_function(SELFHEAL, "test_pihole_internal_dns")}
test_pihole_internal_dns {CONTAINER_ID}
"""
    result = _run(program)
    assert result.returncode == expected_rc, result.stderr
    calls = trace.read_text().splitlines()
    assert len(calls) == (1 if expected_rc == 2 else 2)
    for call in calls:
        assert "@127.0.0.1 -p 53 version.bind CH TXT" in call
        assert "+time=2 +tries=1" in call

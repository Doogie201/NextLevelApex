from __future__ import annotations

import hashlib
import os
import plistlib
import re
import shlex
import signal
import stat
import subprocess
import time
from contextlib import suppress
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
HEALTHCHECK = ASSETS / "bin" / "dns-stack-healthcheck.sh"
SELFHEAL = ASSETS / "bin" / "dns-stack-selfheal.sh"
LEASE = ASSETS / "bin" / "nextlevelapex-dns-cutover-lease.sh"
RECONCILER = ASSETS / "bin" / "dns-watchdog-reconcile.sh"
PF_GUARD = ASSETS / "bin" / "dns-pf-ensure.sh"
HEALTH_PLIST = ASSETS / "launch_agents" / "com.nextlevelapex.dns-health.plist.j2"
SELFHEAL_PLIST = ASSETS / "launch_agents" / "com.nextlevelapex.dns-selfheal.plist.j2"
PRIMARY_PF = ASSETS / "pf" / "com.nextlevelapex.dns"
FALLBACK_PF = ASSETS / "pf" / "com.nextlevelapex.dns-fallback"
PF_GUARD_PLIST = ASSETS / "launch_daemons" / "com.nextlevelapex.dns-pf.plist"
PF_ENABLE = ASSETS / "bin" / "dns-pf-enable.sh"
PF_ENABLE_PLIST = ASSETS / "launch_daemons" / "com.nextlevelapex.dns-pf-enable.plist"
LOOPBACK_ALIAS_PLIST = ASSETS / "launch_daemons" / "com.nextlevelapex.lo0-alias.plist"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _active_lines(path: Path) -> list[str]:
    return [
        line.strip()
        for line in _text(path).splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _shell_function(path: Path, name: str) -> str:
    marker = f"{name}() {{"
    content = _text(path)
    return marker + content.split(marker, 1)[1].split("\n}\n", 1)[0] + "\n}\n"


def _posix_shell_function(path: Path, name: str) -> str:
    marker = f"{name}()\n{{"
    content = _text(path)
    return marker + content.split(marker, 1)[1].split("\n}\n", 1)[0] + "\n}\n"


def _exact_sleep_pids(seconds: int) -> set[int]:
    result = subprocess.run(
        ["ps", "-axo", "pid=,command="],
        text=True,
        capture_output=True,
        check=True,
    )
    expected = f"/bin/sleep {seconds}"
    pids: set[int] = set()
    for line in result.stdout.splitlines():
        fields = line.strip().split(maxsplit=1)
        if len(fields) == 2 and fields[1] == expected:
            pids.add(int(fields[0]))
    return pids


def test_bounded_command_substitution_cancels_timer_without_pipe_or_sleep_leak() -> None:
    timeout_seconds = 5

    for script in (HEALTHCHECK, SELFHEAL):
        program = (
            "set -u\n"
            "WORKER_DEADLINE_EPOCH=0\n"
            + _shell_function(script, "run_bounded")
            + "\n"
            + f'result="$(run_bounded {timeout_seconds} /usr/bin/printf bounded-ok)"\n'
            + 'printf "%s\\n" "$result"\n'
        )
        sleepers_before = _exact_sleep_pids(timeout_seconds)
        started = time.monotonic()
        result = subprocess.run(
            ["/bin/zsh", "-c", program],
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout_seconds + 3,
        )
        elapsed = time.monotonic() - started
        leaked_sleepers = _exact_sleep_pids(timeout_seconds) - sleepers_before
        for pid in leaked_sleepers:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)

        assert result.returncode == 0, result.stderr
        assert result.stdout == "bounded-ok\n"
        assert elapsed < 2.0, f"{script.name} retained its {timeout_seconds}s timer pipe"
        assert not leaked_sleepers, f"{script.name} left timer sleepers: {leaked_sleepers}"


def test_bounded_timeout_escalates_and_returns_124_without_timer_sleep_leak() -> None:
    timeout_seconds = 1
    grace_seconds = 2

    for script in (HEALTHCHECK, SELFHEAL):
        program = (
            "set -u\n"
            "WORKER_DEADLINE_EPOCH=0\n"
            + _shell_function(script, "run_bounded")
            + "\n"
            + "run_bounded 1 /usr/bin/perl -e "
            + """'$SIG{TERM} = "IGNORE"; sleep 30'\n"""
        )
        sleepers_before = _exact_sleep_pids(timeout_seconds) | _exact_sleep_pids(grace_seconds)
        started = time.monotonic()
        result = subprocess.run(
            ["/bin/zsh", "-c", program],
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout_seconds + grace_seconds + 3,
        )
        elapsed = time.monotonic() - started
        sleepers_after = _exact_sleep_pids(timeout_seconds) | _exact_sleep_pids(grace_seconds)
        leaked_sleepers = sleepers_after - sleepers_before
        for pid in leaked_sleepers:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)

        assert result.returncode == 124, result.stderr
        assert (
            timeout_seconds + grace_seconds - 0.5 <= elapsed < timeout_seconds + grace_seconds + 2
        )
        assert not leaked_sleepers, f"{script.name} left timer sleepers: {leaked_sleepers}"


def test_homebrew_binary_identity_checks_real_target_metadata_and_hash(
    tmp_path: Path,
) -> None:
    target = tmp_path / "Cellar" / "example" / "1.0" / "bin" / "example"
    target.parent.mkdir(parents=True)
    target.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    target.chmod(0o555)
    link = tmp_path / "bin" / "example"
    link.parent.mkdir()
    link.symlink_to(target)
    expected_sha256 = _sha256(target)

    for script in (HEALTHCHECK, SELFHEAL):
        program = (
            _shell_function(script, "sha256_is_exact")
            + _shell_function(script, "homebrew_binary_is_exact")
            + '\nhomebrew_binary_is_exact "$1" "$2" "$3"\n'
        )

        def check(
            candidate: Path,
            digest: str,
            program: str = program,
        ) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [
                    "/bin/zsh",
                    "-c",
                    program,
                    "zsh",
                    str(candidate),
                    str(target),
                    digest,
                ],
                text=True,
                capture_output=True,
                check=False,
            )

        assert check(link, expected_sha256).returncode == 0
        assert check(link, "0" * 64).returncode == 1
        assert check(target, expected_sha256).returncode == 1

        target.chmod(0o575)
        assert check(link, expected_sha256).returncode == 1
        target.chmod(0o555)


def test_root_recovery_is_user_plane_independent_but_local_private_is_not() -> None:
    selfheal = _text(SELFHEAL)
    proof = selfheal.split("prove_root_frontdoor_recovery_plane_direct() {", 1)[1].split(
        "\n}\n\nprove_encrypted_recovery_plane_now()", 1
    )[0]

    ordered_gates = [
        "test_frontdoor_identity",
        "test_frontdoor_local_upstreams_trusted_or_nonanswering",
        "test_frontdoor_runtime",
        "dns_status_is_servfail",
        "test_direct_frontdoor_internet_reachability",
        "test_pf_source_exact",
        "test_pf_guard",
        "test_pf_enable_owner",
        "test_pf_live_privileged",
        "test_plaintext_block_behavior",
        "test_colima_bridge_dns_policy",
    ]
    positions = [proof.index(gate) for gate in ordered_gates]
    assert positions == sorted(positions)
    assert "test_dnscrypt" not in proof
    assert "test_direct_encrypted_internet_reachability" not in proof

    local_private = selfheal.split("test_local_private_path() {", 1)[1].split(
        "\n}\n\nrefuse_mutation_during_cutover()", 1
    )[0]
    for gate in (
        "test_dnscrypt_identity",
        "test_dnscrypt_runtime",
        "test_direct_encrypted_internet_reachability",
        "test_coredns_identity",
        "test_coredns_runtime",
        "prove_encrypted_recovery_plane_now",
    ):
        assert gate in local_private


def test_tunnel_dns_parser_rejects_every_tunnel_bound_resolver() -> None:
    parser = _shell_function(SELFHEAL, "dns_state_has_tunnel_resolver")

    def parser_status(payload: str) -> int:
        result = subprocess.run(
            ["/bin/zsh", "-c", parser + "\ndns_state_has_tunnel_resolver"],
            input=payload,
            text=True,
            capture_output=True,
            check=False,
        )
        assert result.returncode in {0, 1, 2}, result.stderr
        return result.returncode

    tunnel_resolvers = (
        "resolver #1\n"
        "  flags    : 0x00000010 (Scoped, Request A records)\n"
        "  reach    : 0x00000002 (Reachable)\n"
        "  if_index : 17 (utun4)\n",
        "resolver #1\n"
        "  flags    : 0x00000002 (Supplemental, Request A records)\n"
        "  reach    : 0x00000002 (Reachable)\n"
        "  if_index : 18 (tun0)\n",
        "resolver #1\n"
        "  flags    : 0x00000000 (Request A records)\n"
        "  reach    : 0x00000000 (Not Reachable)\n"
        "  if_index : 19 (tap7)\n",
        "resolver #1\n  flags    : 0x00000000 (Request A records)\n  interface : ppp0\n",
        "resolver #1\n  flags    : 0x00000010 (Scoped, Request A records)\n  interface : ipsec2\n",
    )
    for payload in tunnel_resolvers:
        assert parser_status(payload) == 0

    assert (
        parser_status(
            "resolver #1\n"
            "  flags    : 0x00000010 (Scoped, Request A records)\n"
            "  reach    : 0x00000002 (Reachable)\n"
            "  if_index : 6 (en0)\n"
            "inactive interface inventory: utun9\n"
        )
        == 1
    )
    assert parser_status("") == 2
    assert parser_status("resolver #broken\n  if_index : 17 (utun4)\n") == 2
    assert parser_status("resolver #1\n  if_index : malformed\n") == 2

    selfheal = _text(SELFHEAL)
    transaction = selfheal.split("repair_resolver_drift_for_active_physical_service() {", 1)[
        1
    ].split("\n}\n\nnormalize_pf_source()", 1)[0]
    assert transaction.count("test_no_tunnel_dns_resolver") >= 3
    assert transaction.index("test_no_tunnel_dns_resolver") < transaction.index(
        "resolver_snapshot="
    )
    final_tunnel_guard = transaction.rindex("test_no_tunnel_dns_resolver")
    resolver_mutation = transaction.index("sudo -n /usr/sbin/networksetup -setdnsservers")
    assert transaction.index("refuse_mutation_during_cutover") < final_tunnel_guard
    assert final_tunnel_guard < resolver_mutation


def test_shell_tunnel_guard_accepts_mdns_blocks_but_vetoes_bound_tunnels() -> None:
    parser = _shell_function(SELFHEAL, "dns_state_has_tunnel_resolver")
    local_mdns_state = (
        "DNS configuration\n\n"
        "resolver #1\n"
        "  search domain[0] : mynetworksettings.com\n"
        "  nameserver[0] : 127.0.0.2\n"
        "  flags    : Request A records, Request AAAA records\n\n"
        "resolver #2\n"
        "  domain   : local\n"
        "  options  : mdns\n"
        "  timeout  : 5\n"
        "  flags    : Request A records, Request AAAA records\n"
        "  reach    : 0x00000000 (Not Reachable)\n"
        "  order    : 300000\n\n"
        "DNS configuration (for scoped queries)\n\n"
        "resolver #1\n"
        "  nameserver[0] : 127.0.0.2\n"
        "  if_index : 15 (en0)\n"
        "  flags    : Scoped, Request A records, Request AAAA records\n"
        "  reach    : 0x00000002 (Reachable)\n"
    )

    def parser_status(payload: str) -> int:
        result = subprocess.run(
            ["/bin/zsh", "-c", parser + "\ndns_state_has_tunnel_resolver"],
            input=payload,
            text=True,
            capture_output=True,
            check=False,
        )
        assert result.returncode in {0, 1, 2}, result.stderr
        return result.returncode

    assert parser_status(local_mdns_state) == 1

    for interface_line in (
        "if_index : 17 (utun4)",
        "if_index : 18 (tun0)",
        "if_index : 19 (tap7)",
        "interface : ppp0",
        "interface : ipsec2",
    ):
        tunnel_state = (
            local_mdns_state
            + "\nresolver #2\n"
            + "  nameserver[0] : 10.0.0.53\n"
            + f"  {interface_line}\n"
            + "  flags    : Supplemental, Request A records\n"
        )
        assert parser_status(tunnel_state) == 0


def test_dns_controls_never_target_apple_peer_discovery_or_daemons() -> None:
    apple_multicast_targets = (
        "5353",
        "224.0.0.251",
        "ff02::fb",
        "awdl",
        "llw",
        "p2p",
    )
    for policy in (PRIMARY_PF, FALLBACK_PF):
        rules = _active_lines(policy)
        assert rules
        for rule in rules:
            ports = re.findall(r"\bport\s+(\d+)\b", rule)
            assert len(ports) == 1
            assert ports[0] in {"53", "15053", "5053"}
            if ports[0] != "53":
                assert "on lo0" in rule
                assert "to 127.0.0.1" in rule
        normalized = "\n".join(rules).lower()
        for target in apple_multicast_targets:
            assert target.lower() not in normalized

    apple_daemons = (
        "mDNSResponder",
        "sharingd",
        "rapportd",
        "SidecarRelay",
        "AirPlayXPCHelper",
        "bluetoothd",
    )
    daemon_pattern = "|".join(re.escape(name) for name in apple_daemons)
    mutating_apple_patterns = (
        rf"\b(?:killall|pkill|kill)\b[^\n]*(?:{daemon_pattern})",
        r"\blaunchctl\s+(?:bootout|bootstrap|kickstart|load|unload)\b[^\n]*com\.apple",
        r"\bifconfig\s+(?:awdl|llw|p2p)[0-9]*\b",
    )
    for script in (HEALTHCHECK, SELFHEAL, PF_GUARD):
        content = _text(script)
        for pattern in mutating_apple_patterns:
            assert re.search(pattern, content, re.IGNORECASE) is None
        normalized = "\n".join(_active_lines(script)).lower()
        for target in apple_multicast_targets:
            assert target.lower() not in normalized


def test_tunnel_dns_guard_vetoes_scutil_command_failure() -> None:
    program = (
        _shell_function(SELFHEAL, "dns_state_has_tunnel_resolver")
        + _shell_function(SELFHEAL, "test_no_tunnel_dns_resolver")
        + "\nSPLIT_TUNNEL_PROBE_TIMEOUT_SECONDS=1\n"
        + "run_bounded() { return 9; }\n"
        + "test_no_tunnel_dns_resolver\n"
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 2, result.stderr


def test_shell_active_service_mappers_refuse_ambiguous_enabled_matches() -> None:
    for script in (HEALTHCHECK, SELFHEAL):
        program = (
            _shell_function(script, "normalize_dns_servers")
            + _shell_function(script, "detect_active_network_service")
            + "\nroute() { /usr/bin/printf '   interface: en0\\n'; }\n"
            + "networksetup() {\n"
            + "  if [ \"$1\" = '-listnetworkserviceorder' ]; then\n"
            + "    /usr/bin/printf '%s\\n' '(1) First Wi-Fi' "
            + "'(Hardware Port: Wi-Fi, Device: en0)' '(2) Second Wi-Fi' "
            + "'(Hardware Port: USB LAN, Device: en0)'\n"
            + "    return 0\n"
            + "  fi\n"
            + "  /usr/bin/printf 'unexpected DNS lookup\\n' >&2\n"
            + "  return 99\n"
            + "}\n"
            + "detect_active_network_service\n"
        )

        result = subprocess.run(
            ["/bin/zsh", "-c", program],
            text=True,
            capture_output=True,
            check=False,
        )

        assert result.returncode == 1, (script, result.stderr)
        assert "unexpected DNS lookup" not in result.stderr


def test_shell_active_service_mappers_accept_one_enabled_match() -> None:
    for script in (HEALTHCHECK, SELFHEAL):
        program = (
            _shell_function(script, "normalize_dns_servers")
            + _shell_function(script, "detect_active_network_service")
            + "\nroute() { /usr/bin/printf '   interface: en0\\n'; }\n"
            + "networksetup() {\n"
            + "  if [ \"$1\" = '-listnetworkserviceorder' ]; then\n"
            + "    /usr/bin/printf '%s\\n' '(1) Studio Uplink' "
            + "'(Hardware Port: Wi-Fi, Device: en0)' '(*) Disabled Duplicate' "
            + "'(Hardware Port: USB LAN, Device: en0)'\n"
            + "    return 0\n"
            + "  fi\n"
            + "  [ \"$1\" = '-getdnsservers' ] && [ \"$2\" = 'Studio Uplink' ] || "
            + "return 98\n"
            + "  /usr/bin/printf '127.0.0.2\\n'\n"
            + "}\n"
            + "detect_active_network_service || exit $?\n"
            + "/usr/bin/printf '%s|%s\\n' \"$ACTIVE_NETWORK_SERVICE\" "
            + '"$ACTIVE_SERVICE_RESOLVERS"\n'
        )

        result = subprocess.run(
            ["/bin/zsh", "-c", program],
            text=True,
            capture_output=True,
            check=False,
        )

        assert result.returncode == 0, (script, result.stderr)
        assert result.stdout == "Studio Uplink|127.0.0.2\n"


def test_filtering_only_failure_enters_existing_pihole_path_restart_mode() -> None:
    container_id = "a" * 64
    stubs = (
        f"\npihole_container_id_by_name() {{ /usr/bin/printf '{container_id}'; }}\n"
        + "colima_bounded() { [ \"$1\" = 'status' ]; }\n"
        + "docker_colima() {\n"
        + '  case "$*" in\n'
        + "    info) return 0 ;;\n"
        + "    *State.Running*) /usr/bin/printf 'true' ;;\n"
        + "    *State.Health*) /usr/bin/printf 'healthy' ;;\n"
        + "    *) return 99 ;;\n"
        + "  esac\n"
        + "}\n"
        + "test_pihole_static_contract() { return 0; }\n"
        + "launchctl() { return 0; }\n"
        + "test_pihole_contract() { return 0; }\n"
        + "test_system_pihole_correlation() { return 0; }\n"
        + "test_pihole_filtering() { return 1; }\n"
    )
    program = _shell_function(SELFHEAL, "classify_repair_mode") + stubs
    program += "classify_repair_mode\n"

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "pihole_path_unhealthy"


def test_filtering_failure_is_rechecked_immediately_before_pihole_restart() -> None:
    container_id = "b" * 64
    program = (
        _shell_function(SELFHEAL, "prepare_pihole_mutation_target")
        + f"\npihole_container_id_by_name() {{ /usr/bin/printf '{container_id}'; }}\n"
        + "test_pihole_static_contract() { return 0; }\n"
        + "docker_colima() {\n"
        + '  case "$*" in\n'
        + "    *State.Running*) /usr/bin/printf 'true' ;;\n"
        + "    *State.Health*) /usr/bin/printf 'healthy' ;;\n"
        + "    *) return 99 ;;\n"
        + "  esac\n"
        + "}\n"
        + "test_pihole_contract() { return 0; }\n"
        + "test_system_pihole_correlation() { return 0; }\n"
        + "filtering_calls=0\n"
        + "test_pihole_filtering() { filtering_calls=$((filtering_calls + 1)); return 1; }\n"
        + "pihole_mutation_id=''\n"
        + "prepare_pihole_mutation_target pihole_path_unhealthy\n"
        + "rc=$?\n"
        + '/usr/bin/printf \'%s|%s|%s\\n\' "$rc" "$filtering_calls" '
        + '"$pihole_mutation_id"\n'
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"0|1|{container_id}\n"


def test_selfheal_deadline_is_single_inherited_absolute_cap() -> None:
    initializer = _shell_function(SELFHEAL, "initialize_selfheal_deadline")
    program = (
        "set -u\n"
        "WORKER_MAX_SECONDS=240\n"
        "WORKER_DEADLINE_EPOCH=0\n"
        "unset NLX_DNS_SELFHEAL_DEADLINE_EPOCH\n"
        + initializer
        + "initialize_selfheal_deadline || exit $?\n"
        + "first=$WORKER_DEADLINE_EPOCH\n"
        + "WORKER_DEADLINE_EPOCH=0\n"
        + "initialize_selfheal_deadline || exit $?\n"
        + "second=$WORKER_DEADLINE_EPOCH\n"
        + "NLX_DNS_SELFHEAL_DEADLINE_EPOCH=0\n"
        + "export NLX_DNS_SELFHEAL_DEADLINE_EPOCH\n"
        + "initialize_selfheal_deadline; zero_rc=$?\n"
        + "NLX_DNS_SELFHEAL_DEADLINE_EPOCH=$(($(date +%s) + 1000))\n"
        + "export NLX_DNS_SELFHEAL_DEADLINE_EPOCH\n"
        + "initialize_selfheal_deadline; extended_rc=$?\n"
        + '/usr/bin/printf \'%s|%s|%s|%s\\n\' "$first" "$second" '
        + '"$zero_rc" "$extended_rc"\n'
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    first, second, zero_rc, extended_rc = result.stdout.strip().split("|")
    assert first == second
    assert zero_rc == "124"
    assert extended_rc == "70"


def _selfheal_mutation_gate_program(*, final_proof_succeeds: bool) -> str:
    proof_status = "0" if final_proof_succeeds else "1"
    return (
        "set -u\n"
        "MUTATION_ATTEMPT_COMMITTED=false\n"
        "mutation_refusal_detail=''\n"
        "mode_window_started=0\n"
        "mode_attempts=0\n"
        "mode_mutation_last_attempt=0\n"
        "last_attempt=0\n"
        "last_result=none\n"
        "last_mode=none\n"
        "HUMAN_LOG=/dev/null\n"
        "write_calls=0\n"
        "command_calls=0\n"
        "proof_calls=0\n"
        "load_state() { return 0; }\n"
        "mode_budget_available() { return 0; }\n"
        "save_mode_budget() { return 0; }\n"
        "write_state() { write_calls=$((write_calls + 1)); return 0; }\n"
        "worker_deadline_ok() { return 0; }\n"
        "test_dnscrypt_identity() { return 0; }\n"
        "test_dnscrypt_runtime() { return 0; }\n"
        "test_direct_encrypted_internet_reachability() { return 0; }\n"
        "test_coredns_identity() { return 0; }\n"
        "test_coredns_runtime() { return 0; }\n"
        f"prove_encrypted_recovery_plane_now() {{ proof_calls=$((proof_calls + 1)); return {proof_status}; }}\n"
        "refuse_mutation_during_cutover() { return 0; }\n"
        "log_human() { return 0; }\n"
        "mutation_command() { command_calls=$((command_calls + 1)); return 0; }\n"
        + _shell_function(SELFHEAL, "commit_mutation_attempt")
        + _shell_function(SELFHEAL, "run_repair_mutation")
    )


def test_failed_final_mutation_proof_consumes_zero_attempts() -> None:
    program = (
        _selfheal_mutation_gate_program(final_proof_succeeds=False)
        + "run_repair_mutation stopped rejected mutation_command; rc=$?\n"
        + '/usr/bin/printf \'%s|%s|%s|%s|%s\\n\' "$rc" "$mode_attempts" '
        + '"${MUTATION_ATTEMPT_COMMITTED}" "$write_calls" "$command_calls"\n'
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1|0|false|0|0\n"


def test_pihole_target_drift_consumes_zero_attempts_and_runs_no_command() -> None:
    program = (
        "set -u\n"
        "WORKER_LOCK_OWNER_FILE=/dev/null\n"
        "WORKER_DEADLINE_PID=''\n"
        "WORKER_DEADLINE_EPOCH=1\n"
        "MUTATION_ATTEMPT_COMMITTED=false\n"
        "mode_attempts=0\n"
        "command_calls=0\n"
        "USER_PRIVACY_FRONT_READY=true\n"
        "process_start_epoch() { /usr/bin/printf 1; }\n"
        "write_owner_metadata() { return 0; }\n"
        "worker_release_owner() { return 0; }\n"
        "worker_deadline_exceeded() { exit 124; }\n"
        "arm_worker_deadline() { return 0; }\n"
        "log_human() { return 0; }\n"
        "refuse_mutation_during_cutover() { return 0; }\n"
        "repair_privacy_services() { return 0; }\n"
        "test_local_private_path() { return 1; }\n"
        "classify_repair_mode() { /usr/bin/printf pihole_stopped; }\n"
        "mutation_preflight() { return 0; }\n"
        "prepare_pihole_mutation_target() { return 1; }\n"
        "run_repair_mutation() { command_calls=$((command_calls + 1)); return 0; }\n"
        "worker_result_and_exit() {\n"
        "  /usr/bin/printf '%s|%s|%s\\n' \"${MUTATION_ATTEMPT_COMMITTED}\" "
        '"$mode_attempts" "$command_calls"\n'
        "  exit 0\n"
        "}\n" + _shell_function(SELFHEAL, "run_worker") + "run_worker pihole_stopped\n"
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "false|0|0\n"


def test_first_actual_mutation_consumes_once_and_followups_reprove_without_recount() -> None:
    program = (
        _selfheal_mutation_gate_program(final_proof_succeeds=True)
        + "run_repair_mutation stopped first mutation_command || exit $?\n"
        + "run_repair_mutation stopped followup mutation_command || exit $?\n"
        + "/usr/bin/printf '%s|%s|%s|%s|%s\\n' \"$mode_attempts\" "
        + '"${MUTATION_ATTEMPT_COMMITTED}" "$write_calls" '
        + '"$command_calls" "$proof_calls"\n'
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1|true|1|2|2\n"


def test_followup_mutation_is_blocked_when_recovery_proof_changes() -> None:
    program = (
        _selfheal_mutation_gate_program(final_proof_succeeds=True)
        + "prove_encrypted_recovery_plane_now() {\n"
        + "  proof_calls=$((proof_calls + 1))\n"
        + '  [ "$proof_calls" -eq 1 ]\n'
        + "}\n"
        + "run_repair_mutation stopped first mutation_command || exit $?\n"
        + "run_repair_mutation stopped rejected-followup mutation_command; second_rc=$?\n"
        + '/usr/bin/printf \'%s|%s|%s|%s|%s\\n\' "$second_rc" "$mode_attempts" '
        + '"$write_calls" "$command_calls" "$proof_calls"\n'
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1|1|1|1|2\n"


def test_selfheal_revalidates_targets_before_committing_each_repair_mode() -> None:
    worker = _shell_function(SELFHEAL, "run_worker")
    assert "commit_mutation_attempt" not in worker
    for mode, target_check in (
        ("stopped", 'latest_mode="$(classify_repair_mode || true)"'),
        ("running_no_docker", 'latest_mode="$(classify_repair_mode || true)"'),
        ("orphaned_vz", 'latest_mode="$(classify_repair_mode || true)"'),
        ("missing_persistence", 'latest_mode="$(classify_repair_mode || true)"'),
        ("pihole_stopped", 'prepare_pihole_mutation_target "$repair_mode"'),
        ("pihole_unhealthy", 'prepare_pihole_mutation_target "$repair_mode"'),
        ("pihole_path_unhealthy", 'prepare_pihole_mutation_target "$repair_mode"'),
    ):
        branch = worker.split(f"    {mode})", 1)[1].split("      ;;", 1)[0]
        assert branch.index("mutation_preflight") < branch.index(target_check)
        mutator = next(
            candidate
            for candidate in (
                "run_repair_mutation",
                'start_existing_profile "$repair_mode"',
                'restart_running_profile "$repair_mode"',
                'repair_orphaned_vz "$repair_mode"',
            )
            if candidate in branch
        )
        assert branch.index(target_check) < branch.index(mutator)


def test_selfheal_worker_is_synchronous_and_cannot_reset_its_deadline() -> None:
    source = _text(SELFHEAL)
    coordinator_tail = source.rsplit("if ! refuse_mutation_during_cutover; then", 1)[1]
    active_worker_branch = source.split("if worker_is_active; then", 1)[1].split(
        ': > "$HUMAN_LOG"', 1
    )[0]

    assert 'nohup "$0" --worker' not in source
    assert '"$0" --worker "$repair_mode"' in coordinator_tail
    assert "write_state" not in active_worker_branch
    assert "result_and_exit" not in active_worker_branch
    assert 'export NLX_DNS_SELFHEAL_DEADLINE_EPOCH="$WORKER_DEADLINE_EPOCH"' in source
    assert "WORKER_DEADLINE_EPOCH=$(( $(date +%s) + WORKER_MAX_SECONDS ))" not in source


def test_successful_selfheal_job_kickstart_is_only_reported_as_requested() -> None:
    program = (
        _shell_function(HEALTHCHECK, "trigger_selfheal_async")
        + _shell_function(HEALTHCHECK, "selfheal_notification_status")
        + "\nSELFHEAL_LABEL=com.nextlevelapex.dns-selfheal\n"
        + "notes=()\n"
        + "selfheal_request_state=not-requested\n"
        + "test_selfheal_launch_agent_contract() { return 0; }\n"
        + "selfheal_coordinator_is_active() { return 1; }\n"
        + "selfheal_worker_is_active() { return 1; }\n"
        + 'launchctl() { [ "$#" -eq 2 ] && [ "$1" = kickstart ] && '
        + '[ "$2" = "gui/$(id -u)/$SELFHEAL_LABEL" ]; }\n'
        + "trigger_selfheal_async || exit $?\n"
        + "/usr/bin/printf '%s|%s|%s\\n' \"$selfheal_request_state\" "
        + '"$(selfheal_notification_status)" "${notes[*]}"\n'
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "requested|Repair was requested.|selfheal_job_requested\n"
    assert "running" not in result.stdout.lower()


def test_selfheal_notification_claims_running_only_from_authoritative_lock() -> None:
    program = (
        _shell_function(HEALTHCHECK, "trigger_selfheal_async")
        + _shell_function(HEALTHCHECK, "selfheal_notification_status")
        + "\nSELFHEAL_SCRIPT=/usr/bin/false\n"
        + "notes=()\n"
        + "selfheal_request_state=not-requested\n"
        + "test_selfheal_launch_agent_contract() { return 0; }\n"
        + "selfheal_coordinator_is_active() { return 0; }\n"
        + "selfheal_worker_is_active() { return 1; }\n"
        + "launchctl() { print -u2 unexpected-kickstart; return 99; }\n"
        + "trigger_selfheal_async || exit $?\n"
        + "/usr/bin/printf '%s|%s|%s\\n' \"$selfheal_request_state\" "
        + '"$(selfheal_notification_status)" "${notes[*]}"\n'
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "running|Repair is running.|selfheal_already_running\n"
    assert result.stderr == ""


def test_missing_or_rejected_selfheal_job_is_never_reported_as_requested() -> None:
    for contract_status, expected_note, expected_calls in (
        (1, "selfheal_job_missing_or_stale", 0),
        (0, "selfheal_job_request_failed", 1),
    ):
        program = (
            _shell_function(HEALTHCHECK, "trigger_selfheal_async")
            + _shell_function(HEALTHCHECK, "selfheal_notification_status")
            + "\nSELFHEAL_LABEL=com.nextlevelapex.dns-selfheal\nnotes=()\njob_calls=0\n"
            + f"test_selfheal_launch_agent_contract() {{ return {contract_status}; }}\n"
            + "selfheal_coordinator_is_active() { return 1; }\n"
            + "selfheal_worker_is_active() { return 1; }\n"
            + "launchctl() { job_calls=$((job_calls + 1)); return 1; }\n"
            + "if trigger_selfheal_async; then exit 99; fi\n"
            + "printf '%s|%s|%s|%s\\n' \"$selfheal_request_state\" "
            + '"$(selfheal_notification_status)" "${notes[*]}" "$job_calls"\n'
        )
        result = subprocess.run(
            ["/bin/zsh", "-c", program], text=True, capture_output=True, check=False
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout == (
            "unavailable|Automated repair could not be requested.|"
            f"{expected_note}|{expected_calls}\n"
        )


def test_watchdogs_pin_exact_privileged_pf_asset_hashes() -> None:
    expected = {
        "PF_ANCHOR_SHA256": _sha256(PRIMARY_PF),
        "PF_GUARD_SCRIPT_SHA256": _sha256(PF_GUARD),
        "PF_GUARD_PLIST_SHA256": _sha256(PF_GUARD_PLIST),
        "PF_ENABLE_SCRIPT_SHA256": _sha256(PF_ENABLE),
        "PF_ENABLE_PLIST_SHA256": _sha256(PF_ENABLE_PLIST),
    }

    for script in (HEALTHCHECK, SELFHEAL):
        content = _text(script)
        for variable, digest in expected.items():
            assert f'{variable}="{digest}"' in content
        assert 'sha256_is_exact "$PF_ANCHOR_FILE" "$PF_ANCHOR_SHA256"' in content
        assert 'sha256_is_exact "$PF_GUARD_SCRIPT" "$PF_GUARD_SCRIPT_SHA256"' in content
        assert 'sha256_is_exact "$PF_GUARD_PLIST" "$PF_GUARD_PLIST_SHA256"' in content
        assert 'sha256_is_exact "$PF_ENABLE_SCRIPT" "$PF_ENABLE_SCRIPT_SHA256"' in content
        assert 'sha256_is_exact "$PF_ENABLE_PLIST" "$PF_ENABLE_PLIST_SHA256"' in content
        assert "test_pf_enable_token_reference" in content
        assert 'sudo -n /bin/cat "$PF_ENABLE_TOKEN_FILE"' in content
        assert "sudo -n /sbin/pfctl -s References" in content
        assert "test_pf_enable_owner" in content

    selfheal_proof = (
        _text(SELFHEAL)
        .split("prove_root_frontdoor_recovery_plane_direct() {", 1)[1]
        .split("\n}\n\nprove_encrypted_recovery_plane_now()", 1)[0]
    )
    assert "test_pf_enable_owner" in selfheal_proof


def test_reconciler_byte_compares_all_privileged_pf_assets() -> None:
    content = _text(RECONCILER)

    assert (
        'INSTALLED_PF_GUARD="/Library/Application Support/NextLevelApex/bin/dns-pf-ensure.sh"'
    ) in content
    assert (
        'INSTALLED_PF_ENABLE="/Library/Application Support/NextLevelApex/bin/dns-pf-enable.sh"'
    ) in content
    assert 'SOURCE_PF_ANCHOR="$ASSETS_DIR/pf/com.nextlevelapex.dns"' in content
    assert 'SOURCE_PF_GUARD="$SCRIPT_DIR/dns-pf-ensure.sh"' in content
    assert (
        'SOURCE_PF_GUARD_PLIST="$ASSETS_DIR/launch_daemons/com.nextlevelapex.dns-pf.plist"'
    ) in content
    assert 'check_root_asset "$SOURCE_PF_ANCHOR" "$INSTALLED_PF_ANCHOR" 644' in content
    assert 'check_root_asset "$SOURCE_PF_GUARD" "$INSTALLED_PF_GUARD" 755' in content
    assert 'check_root_asset "$SOURCE_PF_GUARD_PLIST" "$INSTALLED_PF_GUARD_PLIST" 644' in content
    assert 'check_root_asset "$SOURCE_PF_ENABLE" "$INSTALLED_PF_ENABLE" 755' in content
    assert 'check_root_asset "$SOURCE_PF_ENABLE_PLIST" "$INSTALLED_PF_ENABLE_PLIST" 644' in content
    assert 'sudo -n /bin/cat "$PF_ENABLE_TOKEN_FILE"' in content
    assert "sudo -n /sbin/pfctl -s References" in content
    assert "check_pf_enable_loaded_state" in content
    root_asset_check = content.split("check_root_asset()", 1)[1].split("check_root_frontdoor()", 1)[
        0
    ]
    assert 'cmp -s "$source_file" "$installed_file"' in root_asset_check


def test_watchdogs_encode_the_canonical_root_frontdoor_contract() -> None:
    for script in (HEALTHCHECK, SELFHEAL):
        content = _text(script)
        assert 'EXPECTED_RESOLVER="127.0.0.2"' in content
        assert 'FRONTDOOR_ADDRESS="127.0.0.2"' in content
        assert 'FRONTDOOR_PORT="53"' in content
        assert 'FRONTDOOR_LABEL="com.nextlevelapex.coredns-frontdoor"' in content
        assert 'COREDNS_VERSION="1.14.6"' in content
        assert 'COREDNS_BIN="/opt/homebrew/bin/coredns"' in content
        assert 'COREDNS_BIN_REAL="/opt/homebrew/Cellar/coredns/1.14.6/bin/coredns"' in content
        assert (
            'COREDNS_BIN_SHA256="b7ac3ea69f86bb837d3892ec9574aae47b0766cc139042a66d0a84dde4565d7e"'
            in content
        )
        assert 'COREDNS_LABEL="com.nextlevelapex.coredns"' in content
        assert 'COREDNS_PORT="15053"' in content
        assert 'PRIMARY_ADDRESS="192.168.64.2"' in content
        assert 'PRIMARY_PORT="53"' in content
        assert 'DNSCRYPT_PORT="5053"' in content
        assert 'EXPECTED_PIHOLE_UPSTREAM="host.docker.internal#5053"' in content
        assert (
            "pihole/pihole@sha256:ee348529cea9601df86ad94d62a39cad26117e1eac9e82d8876aa0ec7fe1ba27"
            in content
        )
        assert 'COLIMA_LABEL="sh.brew.colima"' in content
        assert 'PLAINTEXT_IPV6_PROBE_TARGET="2606:4700:4700::1111"' in content
        assert "pass out quick on bridge100 inet proto { tcp udp }" in content
        assert "keep state (if-bound)" in content
        assert "rdr on lo0 inet proto { tcp udp }" not in content
        assert "pass quick on lo0 inet proto { tcp udp }" in content
        assert "tcp.first 8" in content
        assert "udp.multiple 8" in content
        assert "block return out quick on ! lo0 inet proto { tcp udp }" in content
        assert "block return out quick on ! lo0 inet6 proto { tcp udp }" in content
        assert 'StartInterval raw -o - "$PF_GUARD_PLIST"' in content
        assert '= "300" ]' in content
        assert "failover SERVFAIL" not in content
        assert r"listen_addresses = [\"127.0.0.1:5053\"]" in content
        assert "server_names = ['cloudflare-doh-1', 'cloudflare-doh-2']" in content
        assert "sdns://AgcAAAAAAAAABzEuMC4wLjEAEmRucy5jbG91ZGZsYXJlLmNvbQovZG5zLXF1ZXJ5" in (
            content
        )
        assert "dns_uncached_probe" in content
        assert 'DNSCRYPT_VERSION="2.1.16"' in content
        assert 'DNSCRYPT_BIN="/opt/homebrew/sbin/dnscrypt-proxy"' in content
        assert (
            'DNSCRYPT_BIN_REAL="/opt/homebrew/Cellar/dnscrypt-proxy/2.1.16/sbin/'
            'dnscrypt-proxy"' in content
        )
        assert (
            'DNSCRYPT_BIN_SHA256="7450bd312c579070c50c6a4e599b9d6fbda8121865f8bfd2376ca1cb2c895cd4"'
            in content
        )
        assert "homebrew_binary_is_exact()" in content
        assert 'resolved="$(/bin/realpath "$candidate"' in content
        assert '[ "$resolved" = "$expected_target" ]' in content
        assert '[ "$target_type" = "Regular File" ]' in content
        assert 'sha256_is_exact "$resolved" "$expected_sha256"' in content
        assert '"$DNSCRYPT_BIN" "$DNSCRYPT_BIN_REAL" "$DNSCRYPT_BIN_SHA256"' in content
        assert '"$COREDNS_BIN" "$COREDNS_BIN_REAL" "$COREDNS_BIN_SHA256"' in content
        assert 'plist_key_count_equals "$DNSCRYPT_PLIST" "6"' in content
        assert "local path=" not in content
        assert "local status" not in content
        assert 'docker --context colima "$@"' in content
        assert "test_pihole_static_contract" in content
        assert "/usr/bin/lockf -s -t 0 -k" in content
        assert "${LOCK_UID}.lockf" in content
        assert 'LOCK_ROOT="$LOG_DIR/locks"' in content
        assert "acquire_lock" not in content
        assert "test_pf_config_attachments" in content
        assert "n_nlx_reference_lines == 2 + n_rdr" in content
        assert "n_apple_rdr == 1" in content
        assert "n_apple_filter == 1" in content
        assert "nlx_rdr_line < apple_rdr_line" in content
        assert "nlx_filter_line < apple_filter_line" in content
        assert "{{json .HostConfig.CapAdd}}" in content
        assert '[ "$cap_add" = "null" ]' in content
        assert "{{json .HostConfig.ExtraHosts}}" in content
        assert '[ "$extra_hosts" = "null" ]' in content
        assert content.count("awk 'NF' | LC_ALL=C sort") >= 3
        assert '[ "$dns_override" = "[]" ]' in content
        assert '[ "$entrypoint" = \'["start.sh"]\' ]' in content
        assert "detect_active_network_service" in content
        assert "route -n get default" in content
        assert "networksetup -listnetworkserviceorder" in content
        assert 'networksetup -getdnsservers "$ACTIVE_NETWORK_SERVICE"' in content
        assert r"/^\((\*|[0-9]+)\)[[:space:]]/" in content
        assert "Wi-Fi" not in content
        assert "FTLCONF_dns_upstreams=${EXPECTED_PIHOLE_UPSTREAM}" in content
        assert "WEBPASSWORD_FILE=pihole_admin_password" in content
        assert "WEBPASSWORD=" not in content
        assert "DNS1=" not in content
        assert "DNS2=" not in content
        assert '[ "$loaded_path" = "$PF_GUARD_PLIST" ]' in content
        assert '[ "$loaded_program" = "$PF_GUARD_SCRIPT" ]' in content
        assert '[ "$loaded_interval" = "300" ]' in content
        assert "test_pf_live_privileged" in content
        assert "test_pf_live_main_attachment_order" in content
        assert 'line == custom || line == custom " all"' in content
        assert 'line == apple || line == apple " all"' in content
        assert "index($0, apple)" not in content
        assert "sudo -n /sbin/pfctl -s info" in content
        assert "sudo -n /sbin/pfctl -sn" in content
        assert "sudo -n /sbin/pfctl -sr" in content
        assert 'sudo -n /sbin/pfctl -a "$PF_ANCHOR" -sn' in content
        assert 'sudo -n /sbin/pfctl -a "$PF_ANCHOR" -sr' in content
        assert "custom_reference_count == 1" in content
        assert "custom_line < apple_line" in content
        assert 'desired_rules="$(/sbin/pfctl -vnf "$PF_ANCHOR_FILE"' in content
        assert '[ "$nat_rules" = "$expected_nat_rules" ]' in content
        assert '[ "$filter_rules" = "$expected_filter_rules" ]' in content
        assert "com.nextlevelapex.dns-front" not in content
        assert "cloudflared" not in content
        assert "docker rm" not in content
        assert "colima delete" not in content
        for rule in _active_lines(PRIMARY_PF) + _active_lines(FALLBACK_PF):
            assert rule in content

    health = _text(HEALTHCHECK)
    assert 'dns_mode="local-private"' in health
    assert 'dns_mode="encrypted-fallback"' in health
    assert 'dns_mode="fail-closed"' in health
    assert "PLAINTEXT_DNS_IPV6=" in health
    assert '"network_service":"%s"' in health
    assert "test_system_endpoint" in health
    assert '[ "$frontdoor" = "ok" ]' in health
    assert "trigger_selfheal_async" in health
    assert "test_cutover_lease" in health
    assert "sudo -n true" not in health
    assert "networksetup -setdnsservers" not in health
    assert '[ "$pf_live_read" = "enabled-exact" ]' in health
    assert '[ "$pf_live_read" = "unprivileged" ] && ! $coredns_runtime_ok' not in health
    assert 'FILTER_PROBE_DOMAIN="doubleclick.net"' in health
    assert "test_pihole_filtering" in health
    assert "dns_answer_is_exact_block" in health
    assert "dns_answer_has_only_public_ipv4" in health
    assert "test_internet_ai_reachability" in health
    assert "https://api.openai.com/v1/models" in health
    assert "https://api.anthropic.com/v1/models" in health
    assert "test_ai_https_endpoint" in health
    assert "ai_api_endpoints_unreachable_or_unexpected_status" in health
    assert "reachability to both OpenAI and Anthropic" in health
    assert "openai_api_unreachable_or_unexpected_status" not in health
    assert "credential-free OpenAI API request" not in health
    assert '"internet_ai":"%s"' in health
    assert "401|403" in health

    selfheal = _text(SELFHEAL)
    assert (
        "REPAIR_ORDER=root_frontdoor_then_dnscrypt_then_coredns_then_resolver_then_colima"
        in selfheal
    )
    assert 'launchctl kickstart "gui/$(id -u)/${SELFHEAL_LABEL}"' in health
    assert "test_selfheal_launch_agent_contract" in health
    assert 'nohup "$SELFHEAL_SCRIPT"' not in health
    assert '"missing_persistence"' in selfheal
    assert '"pihole_stopped"' in selfheal
    assert '"pihole_unhealthy"' in selfheal
    assert '"spec_drift"' in selfheal
    assert "immutable specification changed before start" in selfheal
    assert "immutable specification changed before restart" in selfheal
    assert 'docker_colima start "$pihole_mutation_id"' in selfheal
    assert 'docker_colima restart "$pihole_mutation_id"' in selfheal
    assert "docker start pihole" not in selfheal
    assert "docker restart pihole" not in selfheal
    assert "FALLBACK_MODE=frontdoor-independent-dot" in selfheal
    assert "FALLBACK_MODE=frontdoor-direct-dnscrypt" in selfheal
    assert "test_cutover_lease" in selfheal
    assert "worker_owner_is_active" in selfheal
    assert "kernel lock is authoritative" in selfheal
    assert "started_epoch=" in selfheal
    assert "DNS configuration was left unchanged" in selfheal
    assert '"pihole_path_unhealthy"' in selfheal
    assert "PIHOLE_RESTART_COOLDOWN_SECONDS=900" in selfheal
    assert "PIHOLE_PATH_RESTART_ATTEMPT_LIMIT=2" in selfheal
    assert "PIHOLE_PATH_RESTART_ATTEMPT_WINDOW_SECONDS=3600" in selfheal
    assert "prove_encrypted_recovery_plane_now" in selfheal
    assert "final encrypted recovery-plane proof failed" in selfheal
    assert "repair_resolver_drift_for_active_physical_service" in selfheal
    assert '[[ "$interface" =~ ^en[0-9]+$ ]]' in selfheal
    assert "test_direct_encrypted_internet_reachability" in selfheal
    assert "test_ai_endpoint_via_dns" in selfheal
    assert '--resolve "${host}:443:${api_ip}"' in selfheal
    assert "api.openai.com /v1/models" in selfheal
    assert "api.anthropic.com /v1/models" in selfheal
    assert "https://api.anthropic.com/v1/models" in selfheal
    assert "--header 'x-api-key:'" in health
    assert "--header 'x-api-key:'" in selfheal
    assert (
        "sudo -n /usr/sbin/networksetup -setdnsservers \\\n"
        '      "$expected_service" "$EXPECTED_RESOLVER"'
    ) in selfheal
    assert 'resolver_args=("Empty")' in selfheal
    assert "resolver_command_preauthorized" in selfheal
    assert "restore_resolver_snapshot" in selfheal
    assert "--noproxy '*'" in health
    assert "--noproxy '*'" in selfheal


def test_cutover_lease_is_bounded_pid_tied_and_self_cleaning() -> None:
    content = _text(LEASE)

    assert (
        'PATH="/opt/homebrew/sbin:/opt/homebrew/bin:/usr/local/sbin:/usr/local/bin:'
        '/usr/bin:/bin:/usr/sbin:/sbin"'
    ) in content
    assert "MAX_LEASE_SECONDS=7200" in content
    assert "owner_started_epoch=" in content
    assert "lease_token=" in content
    assert "expires_epoch=" in content
    assert "ps -p" in content
    assert "recover_stale_sentinel" not in content
    assert "existing sentinel is unsafe or ambiguous" in content
    assert "cutover stale sentinel quarantined" in content
    assert "source_sha256=" in content
    assert 'ln "$stage" "$SENTINEL"' in content
    assert 'process_identity_matches "$lease_parent_pid" "$lease_parent_started"' in content
    assert "inherited_cutover_locks_are_exact" in content
    assert 'exec 7>"$HEALTH_LOCK"' in content
    assert "/usr/bin/lockf -s -t 0 7" in content
    assert "parent_holder_lease_active" in content
    assert '/bin/sh "$0" --hold' in content
    assert '/bin/sh "$0" --command-runner' in content
    assert "terminate_recorded_command" in content
    assert "terminate_parent_command" in content
    assert 'kill "-$containment_signal" -- "-$command_owner_pgid"' in content
    assert 'drain_command_containment_phase "$expected_command_token" TERM' in content
    assert 'drain_command_containment_phase "$expected_command_token" KILL' in content
    assert "scope_holders_are_absent && recorded_group_is_absent" in content
    assert "command_started_epoch=" in content
    assert "cutover lease expired or was lost; terminating command group" in content
    assert "command_owner_is_live_group_leader" in content
    assert "load_command_status" in content
    assert "set -m" in content
    assert "unset NLX_DNS_CUTOVER_LOCK_PHASE NLX_DNS_CUTOVER_ALL_LOCKS_HELD" in content
    assert 'NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID="$holder_pid"' in content
    assert 'NEXTLEVELAPEX_DNS_CUTOVER_TOKEN="$lease_token"' in content
    assert "export NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID NEXTLEVELAPEX_DNS_CUTOVER_TOKEN" in (content)
    assert "trap holder_cleanup EXIT" in content
    assert "sentinel_is_exact_active_lease" in content
    assert 'rm -f -- "$SENTINEL"' in content


def test_pf_guard_is_policy_only_and_does_not_claim_dns_endpoint_health() -> None:
    content = _text(PF_GUARD)

    assert "dns_probe" not in content
    assert "system_dns_probe" not in content
    assert "dnscrypt-proxy" not in content
    assert "coredns -" not in content
    assert "/opt/homebrew/" not in content
    assert "/Users/" not in content


def test_pf_guard_schedule_is_event_driven_with_bounded_fallback() -> None:
    expected_watch_paths = [
        "/etc/pf.conf",
        "/etc/pf.anchors/com.nextlevelapex.dns",
    ]

    for plist_path in (PF_GUARD_PLIST, PF_ENABLE_PLIST):
        parsed = plistlib.loads(plist_path.read_bytes())
        assert parsed["RunAtLoad"] is True
        assert parsed["StartInterval"] == 300
        assert parsed["WatchPaths"] == expected_watch_paths


def test_loopback_alias_uses_the_bounded_five_minute_fallback() -> None:
    parsed = plistlib.loads(LOOPBACK_ALIAS_PLIST.read_bytes())
    assert parsed["RunAtLoad"] is True
    assert parsed["StartInterval"] == 300


def test_pf_guard_matches_the_exact_live_filter_attachment() -> None:
    content = _text(PF_GUARD)
    matcher = content.split("main_filter_attachment_ok()\n{", 1)[1].split(
        "write_observed_mode()", 1
    )[0]

    assert 'wanted = "anchor \\"" anchor_name "\\""' in matcher
    assert 'line == wanted || line == wanted " all"' in matcher
    assert "count == 1" in matcher
    assert "index(" not in matcher


def test_pf_guard_repairs_only_its_child_anchor_and_never_global_pf() -> None:
    content = _text(PF_GUARD)

    child_reload = '/sbin/pfctl -a "$ANCHOR_NAME" -f "$ANCHOR_FILE"'
    assert content.count(child_reload) == 1
    assert "/sbin/pfctl -f /etc/pf.conf" not in content
    assert "/sbin/pfctl -E" not in content
    assert "/sbin/pfctl -X" not in content
    assert "/sbin/pfctl -F" not in content
    assert "/sbin/pfctl -k" not in content
    assert "refusing to reload /etc/pf.conf" in content
    assert "repaired DNS child NAT rules are not empty" in content


def test_health_launch_agent_template_preserves_installed_contract() -> None:
    rendered = (
        _text(HEALTH_PLIST)
        .replace(
            "{{ SUPERVISOR_PATH }}",
            "/Users/test/Library/Application Support/NextLevelApex/bin/"
            "nextlevelapex-dns-process-supervisor.sh",
        )
        .replace(
            "{{ HEALTHCHECK_PATH }}",
            "/Users/test/Library/Application Support/NextLevelApex/bin/dns-stack-healthcheck.sh",
        )
        .replace("{{ WORKING_DIRECTORY }}", "/Users/test")
        .replace(
            "{{ LOG_PATH }}",
            "/Users/test/Library/Logs/NextLevelApex/dns-health.launchd.log",
        )
    )
    parsed = plistlib.loads(rendered.encode())

    assert parsed["Label"] == "com.nextlevelapex.dns-health"
    assert parsed["ProgramArguments"] == [
        "/Users/test/Library/Application Support/NextLevelApex/bin/"
        "nextlevelapex-dns-process-supervisor.sh",
        "--timeout",
        "270",
        "--",
        "/bin/zsh",
        "/Users/test/Library/Application Support/NextLevelApex/bin/dns-stack-healthcheck.sh",
    ]
    assert parsed["StartInterval"] == 300
    assert parsed["RunAtLoad"] is True
    assert parsed["WorkingDirectory"] == "/Users/test"


def test_selfheal_launch_agent_has_an_independent_bounded_job_contract() -> None:
    supervisor_path = (
        "/Users/test/Library/Application Support/NextLevelApex/bin/"
        "nextlevelapex-dns-process-supervisor.sh"
    )
    selfheal_path = (
        "/Users/test/Library/Application Support/NextLevelApex/bin/dns-stack-selfheal.sh"
    )
    rendered = (
        _text(SELFHEAL_PLIST)
        .replace("{{ SUPERVISOR_PATH }}", supervisor_path)
        .replace("{{ SELFHEAL_PATH }}", selfheal_path)
        .replace("{{ WORKING_DIRECTORY }}", "/Users/test")
        .replace("{{ LOG_PATH }}", "/Users/test/dns-selfheal.launchd.log")
    )
    parsed = plistlib.loads(rendered.encode())

    assert parsed["Label"] == "com.nextlevelapex.dns-selfheal"
    assert parsed["ProgramArguments"] == [
        supervisor_path,
        "--timeout",
        "300",
        "--",
        "/bin/zsh",
        selfheal_path,
    ]
    assert "RunAtLoad" not in parsed
    assert "StartInterval" not in parsed
    assert parsed["WorkingDirectory"] == "/Users/test"


def test_reconciler_is_explicit_atomic_and_non_activating() -> None:
    content = _text(RECONCILER)

    assert "--check" in content
    assert "--install" in content
    assert "cmp -s" in content
    assert "shasum -a 256" in content
    assert 'stage_install "$SOURCE_HEALTH"' in content
    assert 'stage_install "$SOURCE_SELFHEAL"' in content
    assert 'stage_install "$SOURCE_LEASE"' in content
    assert 'stage_install "$SOURCE_SUPERVISOR"' in content
    assert 'stage_install "$RENDERED_PLIST"' in content
    assert 'stage_install "$RENDERED_SELFHEAL_PLIST"' in content
    assert "rollback_install_transaction" in content
    assert "INSTALL_TRANSACTION_ACTIVE=true" in content
    assert "INSTALL_TRANSACTION_ACTIVE=false" in content
    transaction_start = content.index("INSTALL_TRANSACTION_ACTIVE=true")
    supervisor_commit = content.index('commit_staged_target "$SUPERVISOR_STAGE"', transaction_start)
    health_commit = content.index('commit_staged_target "$HEALTH_STAGE"', transaction_start)
    assert transaction_start < supervisor_commit < health_commit
    assert content.count("test_cutover_lease ||") >= 2
    commit_function = _posix_shell_function(RECONCILER, "commit_staged_target")
    assert "test_cutover_lease ||" in commit_function
    assert content.index("check_content", health_commit) < content.rindex(
        "INSTALL_TRANSACTION_ACTIVE=false"
    )
    assert "loaded health LaunchAgent arguments are stale" in content
    assert "loaded health LaunchAgent interval is stale" in content
    assert "loaded health LaunchAgent PATH is stale" in content
    assert "loaded self-heal LaunchAgent arguments are stale" in content
    assert "health LaunchAgent mode is not 644" in content
    assert "check_root_loaded_state" in content
    assert "com.nextlevelapex.coredns-frontdoor" in content
    assert "com.nextlevelapex.lo0-alias" in content
    assert "com.nextlevelapex.dns-pf" in content
    assert '"running-or-success"' in content
    assert "--install requires a live canonical cutover lease" in content
    assert "cutover lease was lost before installed-file mutation" in content
    assert "test_cutover_lease" in content
    assert '${NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID:-}" = "$lease_owner_pid' in content
    assert '${NEXTLEVELAPEX_DNS_CUTOVER_TOKEN:-}" = "$lease_token' in content
    assert "launchctl bootstrap" not in content
    assert "launchctl kickstart" not in content
    assert "networksetup -setdnsservers" not in content


def test_reconciler_requires_its_exact_inherited_cutover_identity(tmp_path: Path) -> None:
    token = "b" * 32
    holder = subprocess.Popen(
        [
            "/bin/sh",
            "-c",
            "while :; do /bin/sleep 1; done",
            f"nextlevelapex-dns-cutover-{token}",
        ],
        start_new_session=True,
    )
    try:
        holder_lstart = subprocess.run(
            ["ps", "-p", str(holder.pid), "-o", "lstart="],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        holder_started = int(
            subprocess.run(
                [
                    "date",
                    "-j",
                    "-f",
                    "%a %b %e %T %Y",
                    holder_lstart,
                    "+%s",
                ],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        )
        created = max(holder_started, int(time.time()))
        sentinel = tmp_path / ".dns-cutover-in-progress"
        sentinel.write_text(
            "\n".join(
                [
                    "version=1",
                    f"owner_pid={holder.pid}",
                    f"owner_started_epoch={holder_started}",
                    f"lease_token={token}",
                    f"created_epoch={created}",
                    f"expires_epoch={created + 300}",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        sentinel.chmod(0o600)
        os.utime(sentinel, (created, created))
        program = (
            "set -eu\n"
            f"CUTOVER_SENTINEL={shlex.quote(str(sentinel))}\n"
            "CUTOVER_MAX_LEASE_SECONDS=7200\n"
            "CUTOVER_OWNER_MARKER=nextlevelapex-dns-cutover\n"
            + _posix_shell_function(RECONCILER, "test_cutover_lease")
            + "test_cutover_lease\n"
        )

        exact_environment = os.environ.copy()
        exact_environment["NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID"] = str(holder.pid)
        exact_environment["NEXTLEVELAPEX_DNS_CUTOVER_TOKEN"] = token
        exact = subprocess.run(
            ["/bin/sh", "-c", program],
            check=False,
            env=exact_environment,
        )

        missing_environment = os.environ.copy()
        missing_environment.pop("NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID", None)
        missing_environment.pop("NEXTLEVELAPEX_DNS_CUTOVER_TOKEN", None)
        missing = subprocess.run(
            ["/bin/sh", "-c", program],
            check=False,
            env=missing_environment,
        )

        wrong_environment = exact_environment.copy()
        wrong_environment["NEXTLEVELAPEX_DNS_CUTOVER_TOKEN"] = "c" * 32
        wrong = subprocess.run(
            ["/bin/sh", "-c", program],
            check=False,
            env=wrong_environment,
        )

        assert exact.returncode == 0
        assert missing.returncode == 1
        assert wrong.returncode == 1
    finally:
        with suppress(ProcessLookupError):
            os.killpg(holder.pid, signal.SIGTERM)
        holder.wait(timeout=5)


def test_reconciler_rollback_restores_the_exact_preimage_set(tmp_path: Path) -> None:
    install_root = tmp_path / "installed"
    backup_dir = tmp_path / "backup"
    install_root.mkdir()
    backup_dir.mkdir()
    targets = {
        "INSTALLED_HEALTH": install_root / "dns-stack-healthcheck.sh",
        "INSTALLED_SELFHEAL": install_root / "dns-stack-selfheal.sh",
        "INSTALLED_LEASE": install_root / "nextlevelapex-dns-cutover-lease.sh",
        "INSTALLED_SUPERVISOR": install_root / "nextlevelapex-dns-process-supervisor.sh",
        "INSTALLED_PLIST": install_root / "com.nextlevelapex.dns-health.plist",
        "INSTALLED_SELFHEAL_PLIST": install_root / "com.nextlevelapex.dns-selfheal.plist",
    }
    original_modes: dict[Path, int] = {}
    for index, (name, target) in enumerate(targets.items()):
        if name == "INSTALLED_SUPERVISOR":
            (backup_dir / f".absent-{target.name}").write_text("", encoding="utf-8")
            continue
        target.write_text(f"before-{index}\n", encoding="utf-8")
        mode = 0o640 if name.endswith("PLIST") else 0o700
        target.chmod(mode)
        original_modes[target] = mode
        backup = backup_dir / target.name
        backup.write_bytes(target.read_bytes())
        backup.chmod(mode)

    for index, target in enumerate(targets.values()):
        target.write_text(f"partial-new-{index}\n", encoding="utf-8")
        target.chmod(0o600)

    assignments = "\n".join(
        [f"backup_dir={shlex.quote(str(backup_dir))}"]
        + [f"{name}={shlex.quote(str(path))}" for name, path in targets.items()]
    )
    program = (
        "set -eu\n"
        + assignments
        + "\n"
        + _posix_shell_function(RECONCILER, "restore_installed_target")
        + _posix_shell_function(RECONCILER, "rollback_install_transaction")
        + "rollback_install_transaction\n"
    )
    restored = subprocess.run(["/bin/sh", "-c", program], check=False)

    assert restored.returncode == 0
    for index, (name, target) in enumerate(targets.items()):
        if name == "INSTALLED_SUPERVISOR":
            assert not target.exists()
            continue
        assert target.read_text(encoding="utf-8") == f"before-{index}\n"
        assert stat.S_IMODE(target.stat().st_mode) == original_modes[target]

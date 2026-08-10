from __future__ import annotations

import hashlib
import os
import plistlib
import signal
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
PRIMARY_PF = ASSETS / "pf" / "com.nextlevelapex.dns"
FALLBACK_PF = ASSETS / "pf" / "com.nextlevelapex.dns-fallback"
PF_GUARD_PLIST = ASSETS / "launch_daemons" / "com.nextlevelapex.dns-pf.plist"
PF_ENABLE = ASSETS / "bin" / "dns-pf-enable.sh"
PF_ENABLE_PLIST = ASSETS / "launch_daemons" / "com.nextlevelapex.dns-pf-enable.plist"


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
        "resolver #1\n" "  flags    : 0x00000000 (Request A records)\n" "  interface : ppp0\n",
        "resolver #1\n"
        "  flags    : 0x00000010 (Scoped, Request A records)\n"
        "  interface : ipsec2\n",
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
            + "\"$ACTIVE_SERVICE_RESOLVERS\"\n"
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
        + "  case \"$*\" in\n"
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
        + "  case \"$*\" in\n"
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
        + "/usr/bin/printf '%s|%s|%s\\n' \"$rc\" \"$filtering_calls\" "
        + "\"$pihole_mutation_id\"\n"
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"0|1|{container_id}\n"


def test_false_async_selfheal_child_is_only_reported_as_requested() -> None:
    program = (
        _shell_function(HEALTHCHECK, "trigger_selfheal_async")
        + _shell_function(HEALTHCHECK, "selfheal_notification_status")
        + "\nSELFHEAL_SCRIPT=/usr/bin/false\n"
        + "notes=()\n"
        + "selfheal_request_state=not-requested\n"
        + "selfheal_coordinator_is_active() { return 1; }\n"
        + "selfheal_worker_is_active() { return 1; }\n"
        + "trigger_selfheal_async || exit $?\n"
        + "child_pid=$!\n"
        + "wait \"$child_pid\" 2>/dev/null || true\n"
        + "/usr/bin/printf '%s|%s|%s\\n' \"$selfheal_request_state\" "
        + "\"$(selfheal_notification_status)\" \"${notes[*]}\"\n"
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "requested|Repair was requested.|selfheal_triggered_async\n"
    assert "running" not in result.stdout.lower()


def test_selfheal_notification_claims_running_only_from_authoritative_lock() -> None:
    program = (
        _shell_function(HEALTHCHECK, "trigger_selfheal_async")
        + _shell_function(HEALTHCHECK, "selfheal_notification_status")
        + "\nSELFHEAL_SCRIPT=/usr/bin/false\n"
        + "notes=()\n"
        + "selfheal_request_state=not-requested\n"
        + "selfheal_coordinator_is_active() { return 0; }\n"
        + "selfheal_worker_is_active() { return 1; }\n"
        + "trigger_selfheal_async || exit $?\n"
        + "/usr/bin/printf '%s|%s|%s\\n' \"$selfheal_request_state\" "
        + "\"$(selfheal_notification_status)\" \"${notes[*]}\"\n"
    )

    result = subprocess.run(
        ["/bin/zsh", "-c", program],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "running|Repair is running.|selfheal_already_running\n"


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
        assert 'test_pf_enable_token_reference' in content
        assert 'sudo -n /bin/cat "$PF_ENABLE_TOKEN_FILE"' in content
        assert 'sudo -n /sbin/pfctl -s References' in content
        assert 'test_pf_enable_owner' in content

    selfheal_proof = (
        _text(SELFHEAL)
        .split("prove_root_frontdoor_recovery_plane_direct() {", 1)[1]
        .split("\n}\n\nprove_encrypted_recovery_plane_now()", 1)[0]
    )
    assert "test_pf_enable_owner" in selfheal_proof


def test_reconciler_byte_compares_all_privileged_pf_assets() -> None:
    content = _text(RECONCILER)

    assert (
        'INSTALLED_PF_GUARD="/Library/Application Support/NextLevelApex/bin/' 'dns-pf-ensure.sh"'
    ) in content
    assert (
        'INSTALLED_PF_ENABLE="/Library/Application Support/NextLevelApex/bin/' 'dns-pf-enable.sh"'
    ) in content
    assert 'SOURCE_PF_ANCHOR="$ASSETS_DIR/pf/com.nextlevelapex.dns"' in content
    assert 'SOURCE_PF_GUARD="$SCRIPT_DIR/dns-pf-ensure.sh"' in content
    assert (
        'SOURCE_PF_GUARD_PLIST="$ASSETS_DIR/launch_daemons/' 'com.nextlevelapex.dns-pf.plist"'
    ) in content
    assert 'check_root_asset "$SOURCE_PF_ANCHOR" "$INSTALLED_PF_ANCHOR" 644' in content
    assert 'check_root_asset "$SOURCE_PF_GUARD" "$INSTALLED_PF_GUARD" 755' in content
    assert 'check_root_asset "$SOURCE_PF_GUARD_PLIST" ' '"$INSTALLED_PF_GUARD_PLIST" 644' in content
    assert 'check_root_asset "$SOURCE_PF_ENABLE" "$INSTALLED_PF_ENABLE" 755' in content
    assert (
        'check_root_asset "$SOURCE_PF_ENABLE_PLIST" ' '"$INSTALLED_PF_ENABLE_PLIST" 644' in content
    )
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
        assert 'PRIMARY_PORT="53053"' in content
        assert 'DNSCRYPT_PORT="5053"' in content
        assert 'EXPECTED_PIHOLE_UPSTREAM="host.docker.internal#5053"' in content
        assert (
            "pihole/pihole@sha256:ee348529cea9601df86ad94d62a39cad26117e1eac9e82d8876aa0ec7fe1ba27"
            in content
        )
        assert 'COLIMA_LABEL="homebrew.mxcl.colima"' in content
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
        assert '= "10" ]' in content
        assert "failover SERVFAIL" not in content
        assert r'listen_addresses = [\"127.0.0.1:5053\"]' in content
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
        assert "[ \"$entrypoint\" = '[\"start.sh\"]' ]" in content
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
        assert '[ "$loaded_interval" = "10" ]' in content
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
    assert 'nohup "$0" --worker "$repair_mode"' in selfheal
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
        'sudo -n /usr/sbin/networksetup -setdnsservers \\\n'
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
    assert 'MAX_LEASE_SECONDS=7200' in content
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
    assert "terminate_recorded_command" in content
    assert "terminate_parent_command" in content
    assert 'kill -TERM -- "-$terminate_pgid"' in content
    assert 'kill -KILL -- "-$terminate_pgid"' in content
    assert "command_started_epoch=" in content
    assert "cutover lease expired or was lost; terminating command group" in content
    assert "command_owner_is_live_group_leader" in content
    assert "load_command_status" in content
    assert "set -m" in content
    assert 'unset NLX_DNS_CUTOVER_LOCK_PHASE NLX_DNS_CUTOVER_ALL_LOCKS_HELD' in content
    assert 'NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID="$holder_pid"' in content
    assert 'NEXTLEVELAPEX_DNS_CUTOVER_TOKEN="$lease_token"' in content
    assert "export NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID NEXTLEVELAPEX_DNS_CUTOVER_TOKEN" in (content)
    assert 'trap holder_cleanup EXIT' in content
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
    assert 'repaired DNS child NAT rules are not empty' in content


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
            "/Users/test/Library/Application Support/NextLevelApex/bin/" "dns-stack-healthcheck.sh",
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
        "/Users/test/Library/Application Support/NextLevelApex/bin/" "dns-stack-healthcheck.sh",
    ]
    assert parsed["StartInterval"] == 300
    assert parsed["RunAtLoad"] is True
    assert parsed["WorkingDirectory"] == "/Users/test"


def test_reconciler_is_explicit_atomic_and_non_activating() -> None:
    content = _text(RECONCILER)

    assert "--check" in content
    assert "--install" in content
    assert "cmp -s" in content
    assert "shasum -a 256" in content
    assert 'install_atomic "$SOURCE_HEALTH"' in content
    assert 'install_atomic "$SOURCE_SELFHEAL"' in content
    assert 'install_atomic "$SOURCE_LEASE"' in content
    assert "loaded health LaunchAgent arguments are stale" in content
    assert "loaded health LaunchAgent interval is stale" in content
    assert "loaded health LaunchAgent PATH is stale" in content
    assert "health LaunchAgent mode is not 644" in content
    assert "--install requires a live canonical cutover lease" in content
    assert "cutover lease was lost before installed-file mutation" in content
    assert "test_cutover_lease" in content
    assert "launchctl bootstrap" not in content
    assert "launchctl kickstart" not in content
    assert "networksetup -setdnsservers" not in content

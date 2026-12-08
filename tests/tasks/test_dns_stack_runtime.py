from __future__ import annotations

import json
import os
import plistlib
import stat
from pathlib import Path

import pytest

import nextlevelapex.tasks.dns_stack_runtime as runtime
from nextlevelapex.core.task import Severity


def _settings(config: dict | None = None):
    settings, _ = runtime.load_dns_settings(config or {})
    return settings


def test_load_dns_settings_separates_system_front_and_pihole_bridge():
    settings = _settings()

    assert settings.system_resolver_ip == "127.0.0.2"
    assert settings.coredns_address == "127.0.0.1"
    assert settings.coredns_port == 15053
    assert settings.pihole_loopback_ip == "127.0.0.1"
    assert settings.pihole_loopback_port == 53053
    assert settings.resolver_ip == "192.168.64.2"


def test_dns_cutover_lease_requires_exact_inherited_live_identity(tmp_path, monkeypatch):
    sentinel = tmp_path / ".dns-cutover-in-progress"
    token = "a" * 32
    owner_pid = 4242
    owner_started = 1_800_000_000
    created = owner_started + 2
    expires = created + 1800
    sentinel.write_text(
        "\n".join(
            [
                "version=1",
                f"owner_pid={owner_pid}",
                f"owner_started_epoch={owner_started}",
                f"lease_token={token}",
                f"created_epoch={created}",
                f"expires_epoch={expires}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    sentinel.chmod(0o600)
    os.utime(sentinel, (created, created))

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        _ = timeout
        if cmd == ["ps", "-p", str(owner_pid), "-o", "lstart="]:
            return runtime.CommandOutcome(cmd, 0, "Wed Jan 15 12:00:00 2027\n", "")
        if cmd[:4] == ["date", "-j", "-f", "%a %b %e %T %Y"]:
            return runtime.CommandOutcome(cmd, 0, f"{owner_started}\n", "")
        if cmd == ["ps", "-p", str(owner_pid), "-o", "command="]:
            return runtime.CommandOutcome(
                cmd,
                0,
                f"/path/nextlevelapex-dns-cutover-lease.sh --hold {token}\n",
                "",
            )
        raise AssertionError(cmd)

    monkeypatch.setattr(runtime, "_run", fake_run)
    environment = {
        runtime.DNS_CUTOVER_OWNER_ENV: str(owner_pid),
        runtime.DNS_CUTOVER_TOKEN_ENV: token,
    }

    valid = runtime.validate_dns_cutover_lease(
        sentinel,
        environ=environment,
        now_epoch=created + 5,
    )
    uninherited = runtime.validate_dns_cutover_lease(
        sentinel,
        environ={},
        now_epoch=created + 5,
    )

    assert valid["success"] is True
    assert valid["remaining_seconds"] == 1795
    assert "lease_token" not in valid
    assert uninherited["success"] is False
    assert "this process did not inherit the live lease identity" in uninherited["failures"]


def test_orchestrate_refuses_mutation_without_canonical_cutover_lease(monkeypatch):
    monkeypatch.setattr(
        runtime,
        "validate_dns_cutover_lease",
        lambda: {"success": False, "failures": ["not inherited"]},
    )
    monkeypatch.setattr(
        runtime,
        "capture_runtime_snapshot",
        lambda: (_ for _ in ()).throw(
            AssertionError("lease rejection must precede runtime orchestration")
        ),
    )

    result = runtime.orchestrate_dns_stack({})

    assert result.success is False
    assert result.changed is False
    assert result.evidence["cutover_lease"]["success"] is False
    assert any("bounded cutover lease" in message for _, message in result.messages)


def test_set_network_service_dns_refuses_empty_release(monkeypatch):
    monkeypatch.setattr(
        runtime,
        "configured_dns_servers",
        lambda service: (_ for _ in ()).throw(
            AssertionError("empty target must be rejected before inspecting or mutating DNS")
        ),
    )

    result = runtime.set_network_service_dns("Wi-Fi", [])

    assert result.success is False
    assert result.changed is False
    assert any("must never be released to DHCP" in text for _, text in result.messages)


def test_configured_dns_servers_preserves_ipv4_and_ipv6_for_exclusive_checks(monkeypatch):
    monkeypatch.setattr(
        runtime,
        "_run",
        lambda cmd, timeout: runtime.CommandOutcome(
            cmd,
            0,
            "127.0.0.1\n2001:0db8:0:0:0:0:0:53\nnot-an-address\n",
            "",
        ),
    )

    assert runtime.configured_dns_servers("Wi-Fi") == ["127.0.0.1", "2001:db8::53"]


def test_active_network_service_maps_default_device_to_renamed_service(monkeypatch):
    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        _ = timeout
        if cmd == ["route", "-n", "get", "default"]:
            return runtime.CommandOutcome(cmd, 0, "interface: en0", "")
        if cmd == ["networksetup", "-listnetworkserviceorder"]:
            return runtime.CommandOutcome(
                cmd,
                0,
                "(1) Primary Internet\n(Hardware Port: Wi-Fi, Device: en0)\n",
                "",
            )
        raise AssertionError(cmd)

    monkeypatch.setattr(runtime, "_run", fake_run)

    assert runtime.active_network_service_name() == "Primary Internet"


def test_active_network_service_refuses_ambiguous_service_mapping(monkeypatch):
    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        _ = timeout
        if cmd == ["route", "-n", "get", "default"]:
            return runtime.CommandOutcome(cmd, 0, "interface: en0", "")
        if cmd == ["networksetup", "-listnetworkserviceorder"]:
            return runtime.CommandOutcome(
                cmd,
                0,
                "(1) Primary Internet\n"
                "(Hardware Port: Wi-Fi, Device: en0)\n"
                "(2) Duplicate Internet\n"
                "(Hardware Port: Wi-Fi, Device: en0)\n",
                "",
            )
        raise AssertionError(cmd)

    monkeypatch.setattr(runtime, "_run", fake_run)

    assert runtime.active_network_service_name() is None


def test_active_network_service_refuses_to_guess_without_default_route(monkeypatch):
    commands: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        _ = timeout
        commands.append(cmd)
        return runtime.CommandOutcome(cmd, 1, "", "route unavailable")

    monkeypatch.setattr(runtime, "_run", fake_run)

    assert runtime.active_network_service_name() is None
    assert commands == [["route", "-n", "get", "default"]]


@pytest.mark.parametrize(
    ("interface_line", "flags", "reach", "expected_interface"),
    [
        ("if_index : 17 (utun4)", "Scoped, Request A records", "Reachable", "utun4"),
        (
            "if_index : 18 (tun0)",
            "Supplemental, Request A records",
            "Reachable",
            "tun0",
        ),
        ("if_index : 19 (tap7)", "Request A records", "Not Reachable", "tap7"),
        ("interface : ppp0", "Request A records", "Reachable", "ppp0"),
        ("interface : ipsec2", "Scoped, Request A records", "Not Reachable", "ipsec2"),
    ],
)
def test_tunnel_dns_guard_rejects_any_tunnel_bound_resolver(
    monkeypatch,
    interface_line,
    flags,
    reach,
    expected_interface,
):
    output = (
        "DNS configuration\n\n"
        "resolver #1\n"
        "  nameserver[0] : 127.0.0.2\n"
        "  if_index : 6 (en0)\n"
        "  flags : Request A records\n\n"
        "DNS configuration (for scoped queries)\n\n"
        "resolver #1\n"
        "  nameserver[0] : 10.0.0.53\n"
        f"  {interface_line}\n"
        f"  flags : {flags}\n"
        f"  reach : 0x00000002 ({reach})\n"
    )

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        assert cmd == ["scutil", "--dns"]
        assert timeout == 10
        return runtime.CommandOutcome(cmd, 0, output, "")

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.validate_tunnel_dns_mutation_safety()

    assert result["success"] is False
    assert result["failure"] == "active_tunnel_dns"
    assert result["active_tunnel_dns_interfaces"] == [expected_interface]


def test_tunnel_dns_guard_ignores_nonresolver_tunnel_mentions(monkeypatch):
    output = (
        "DNS configuration\n\n"
        "resolver #1\n"
        "  nameserver[0] : 127.0.0.2\n"
        "  if_index : 6 (en0)\n"
        "  flags : Request A records\n"
        "inactive interface inventory: utun9\n\n"
        "DNS configuration (for scoped queries)\n\n"
        "resolver #1\n"
        "  nameserver[0] : 127.0.0.2\n"
        "  if_index : 6 (en0)\n"
        "  flags : Scoped, Request A records\n"
    )
    monkeypatch.setattr(
        runtime,
        "_run",
        lambda cmd, timeout: runtime.CommandOutcome(cmd, 0, output, ""),
    )

    result = runtime.validate_tunnel_dns_mutation_safety()

    assert result["success"] is True
    assert result["resolver_interfaces"] == ["en0"]
    assert result["active_tunnel_dns_interfaces"] == []


def test_tunnel_dns_guard_accepts_realistic_local_mdns_resolver(monkeypatch):
    output = (
        "DNS configuration\n\n"
        "resolver #1\n"
        "  search domain[0] : mynetworksettings.com\n"
        "  nameserver[0] : 127.0.0.2\n"
        "  flags    : Request A records, Request AAAA records\n"
        "  reach    : 0x00030002 (Reachable,Local Address,Directly Reachable Address)\n\n"
        "resolver #2\n"
        "  domain   : local\n"
        "  options  : mdns\n"
        "  timeout  : 5\n"
        "  flags    : Request A records, Request AAAA records\n"
        "  reach    : 0x00000000 (Not Reachable)\n"
        "  order    : 300000\n\n"
        "DNS configuration (for scoped queries)\n\n"
        "resolver #1\n"
        "  search domain[0] : mynetworksettings.com\n"
        "  nameserver[0] : 127.0.0.2\n"
        "  if_index : 15 (en0)\n"
        "  flags    : Scoped, Request A records, Request AAAA records\n"
        "  reach    : 0x00000002 (Reachable)\n"
    )
    monkeypatch.setattr(
        runtime,
        "_run",
        lambda cmd, timeout: runtime.CommandOutcome(cmd, 0, output, ""),
    )

    result = runtime.validate_tunnel_dns_mutation_safety()

    assert result["success"] is True
    assert result["resolver_interfaces"] == ["en0"]
    assert result["active_tunnel_dns_interfaces"] == []


@pytest.mark.parametrize(
    "output",
    [
        "",
        "DNS configuration unavailable\n",
        "resolver #broken\n  if_index : 17 (utun4)\n",
        "resolver #1\n  if_index : malformed\n",
        "resolver #1 extra\n  interface : utun4\n",
    ],
)
def test_tunnel_dns_guard_vetoes_unparseable_dns_state(monkeypatch, output):
    monkeypatch.setattr(
        runtime,
        "_run",
        lambda cmd, timeout: runtime.CommandOutcome(cmd, 0, output, ""),
    )

    result = runtime.validate_tunnel_dns_mutation_safety()

    assert result["success"] is False
    assert result["failure"] == "scutil_dns_unparseable"


def test_tunnel_dns_guard_vetoes_scutil_command_failure(monkeypatch):
    monkeypatch.setattr(
        runtime,
        "_run",
        lambda cmd, timeout: runtime.CommandOutcome(cmd, 1, "", "scutil failed"),
    )

    result = runtime.validate_tunnel_dns_mutation_safety()

    assert result["success"] is False
    assert result["failure"] == "scutil_dns_unavailable"


def test_set_network_service_dns_uses_noninteractive_least_privilege_and_verifies(
    monkeypatch,
):
    observations = iter(["192.168.64.2", "192.168.64.2", "127.0.0.2"])
    commands: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        commands.append(cmd)
        if cmd == ["networksetup", "-getdnsservers", "Wi-Fi"]:
            return runtime.CommandOutcome(cmd, 0, next(observations), "")
        return runtime.CommandOutcome(cmd, 0, "", "")

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.set_network_service_dns("Wi-Fi", ["127.0.0.2"])

    assert result.success is True
    assert [
        "sudo",
        "-n",
        "/usr/sbin/networksetup",
        "-setdnsservers",
        "Wi-Fi",
        "127.0.0.2",
    ] in commands
    assert [
        "sudo",
        "-n",
        "-l",
        "/usr/sbin/networksetup",
        "-setdnsservers",
        "Wi-Fi",
        "192.168.64.2",
    ] in commands
    assert [
        "sudo",
        "-n",
        "-l",
        "/usr/sbin/networksetup",
        "-setdnsservers",
        "Wi-Fi",
        "127.0.0.2",
    ] in commands
    assert result.evidence["observed_after_set"]["servers"] == ["127.0.0.2"]


def test_set_network_service_dns_requires_exact_rollback_preauthorization(monkeypatch):
    snapshot = runtime.NetworkServiceDNSSnapshot("Wi-Fi", ("192.168.64.2",))
    commands: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        _ = timeout
        commands.append(cmd)
        return runtime.CommandOutcome(cmd, 1, "", "not allowed")

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.set_network_service_dns(
        "Wi-Fi",
        ["127.0.0.2"],
        snapshot=snapshot,
    )

    assert result.success is False
    assert result.changed is False
    assert commands == [
        [
            "sudo",
            "-n",
            "-l",
            "/usr/sbin/networksetup",
            "-setdnsservers",
            "Wi-Fi",
            "192.168.64.2",
        ]
    ]
    assert any("rollback" in text and "not preauthorized" in text for _, text in result.messages)


def test_set_network_service_dns_rolls_back_exact_snapshot_on_verification_failure(
    monkeypatch,
):
    snapshot = runtime.NetworkServiceDNSSnapshot("Wi-Fi", ("192.168.64.2",))
    observations = iter(["192.168.64.2", "8.8.8.8", "192.168.64.2"])
    commands: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        _ = timeout
        commands.append(cmd)
        if cmd == ["networksetup", "-getdnsservers", "Wi-Fi"]:
            return runtime.CommandOutcome(cmd, 0, next(observations), "")
        return runtime.CommandOutcome(cmd, 0, "", "")

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.set_network_service_dns(
        "Wi-Fi",
        ["127.0.0.2"],
        snapshot=snapshot,
    )

    mutations = [
        cmd
        for cmd in commands
        if cmd[:4] == ["sudo", "-n", "/usr/sbin/networksetup", "-setdnsservers"]
    ]
    assert result.success is False
    assert result.changed is True
    assert mutations == [
        [
            "sudo",
            "-n",
            "/usr/sbin/networksetup",
            "-setdnsservers",
            "Wi-Fi",
            "127.0.0.2",
        ],
        [
            "sudo",
            "-n",
            "/usr/sbin/networksetup",
            "-setdnsservers",
            "Wi-Fi",
            "192.168.64.2",
        ],
    ]
    assert result.evidence["rollback"]["success"] is True
    assert result.evidence["rollback"]["observed_after_restore"]["servers"] == ["192.168.64.2"]


def test_set_network_service_dns_restores_automatic_snapshot_after_command_failure(
    monkeypatch,
):
    snapshot = runtime.NetworkServiceDNSSnapshot("Wi-Fi", ())
    commands: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        _ = timeout
        commands.append(cmd)
        if cmd == ["networksetup", "-getdnsservers", "Wi-Fi"]:
            return runtime.CommandOutcome(
                cmd,
                0,
                "There aren't any DNS Servers set on Wi-Fi.",
                "",
            )
        if cmd == [
            "sudo",
            "-n",
            "/usr/sbin/networksetup",
            "-setdnsservers",
            "Wi-Fi",
            "127.0.0.2",
        ]:
            return runtime.CommandOutcome(cmd, 1, "", "mutation failed")
        return runtime.CommandOutcome(cmd, 0, "", "")

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.set_network_service_dns(
        "Wi-Fi",
        ["127.0.0.2"],
        snapshot=snapshot,
    )

    assert result.success is False
    assert result.evidence["rollback"]["success"] is True
    assert [
        "sudo",
        "-n",
        "/usr/sbin/networksetup",
        "-setdnsservers",
        "Wi-Fi",
        "Empty",
    ] in commands


def test_dns_response_recognizes_negative_rcodes_as_a_plaintext_leak():
    result = runtime.CommandOutcome(
        ["dig"],
        0,
        ";; ->>HEADER<<- opcode: QUERY, status: SERVFAIL, id: 7",
        "",
    )

    assert runtime._dns_response_received(result) is True


def test_http_status_validation_requires_exact_success_code():
    ok = runtime.CommandOutcome(["curl"], 0, "200", "")
    redirect = runtime.CommandOutcome(["curl"], 0, "302", "")

    assert runtime._successful_http_status(ok, 200) is True
    assert runtime._successful_http_status(redirect, 200) is False


def test_plaintext_probe_rejects_failure_beyond_bounded_timeout(monkeypatch):
    monkeypatch.setattr(
        runtime,
        "_run",
        lambda cmd, timeout: runtime.CommandOutcome(cmd, 9, "", "timed out"),
    )
    monotonic = iter([10.0, 12.6])
    monkeypatch.setattr(runtime.time, "monotonic", lambda: next(monotonic))

    blocked, evidence = runtime._plaintext_dns_probe("1.1.1.1", tcp=False)

    assert blocked is False
    assert evidence["elapsed_seconds"] == 2.6


def test_plaintext_probe_accepts_bounded_no_response_with_one_second_query(
    monkeypatch,
):
    commands: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        commands.append(cmd)
        return runtime.CommandOutcome(cmd, 9, "", "timed out")

    monkeypatch.setattr(runtime, "_run", fake_run)
    monotonic = iter([10.0, 11.1])
    monkeypatch.setattr(runtime.time, "monotonic", lambda: next(monotonic))

    blocked, evidence = runtime._plaintext_dns_probe("1.1.1.1", tcp=False)

    assert blocked is True
    assert "+time=1" in commands[0]
    assert evidence["dns_response_received"] is False


def test_live_main_anchor_order_rejects_extra_or_late_custom_attachment():
    correct = [
        'scrub-anchor "com.apple/*" all fragment reassemble',
        'rdr-anchor "com.nextlevelapex.dns" all',
        'rdr-anchor "com.apple/*" all',
    ]
    extra = [*correct, 'rdr-anchor "com.nextlevelapex.dns" all']
    late = list(reversed(correct))
    filter_correct = [
        'scrub-anchor "com.apple/*" all fragment reassemble',
        'anchor "com.nextlevelapex.dns" all',
        'anchor "com.apple/*" all',
    ]

    assert runtime._live_main_anchor_order(correct, directive="rdr-anchor")["success"] is True
    assert runtime._live_main_anchor_order(filter_correct, directive="anchor")["success"] is True
    assert runtime._live_main_anchor_order(extra, directive="rdr-anchor")["success"] is False
    assert runtime._live_main_anchor_order(late, directive="rdr-anchor")["success"] is False


def test_validate_pf_privacy_guard_proves_static_filter_routes_and_exact_child(
    monkeypatch,
    tmp_path,
):
    main_config = tmp_path / "pf.conf"
    main_config.write_text(
        "\n".join(
            [
                'anchor "com.nextlevelapex.dns"',
                'anchor "com.apple/*"',
                (
                    'load anchor "com.nextlevelapex.dns" from '
                    '"/etc/pf.anchors/com.nextlevelapex.dns"'
                ),
            ]
        )
        + "\n"
    )
    monkeypatch.setattr(runtime, "PF_MAIN_CONFIG_PATH", main_config)
    monkeypatch.setattr(
        runtime,
        "_root_file_contract",
        lambda path, **kwargs: {"success": True, "path": str(path)},
    )
    expected_filter = "\n".join(
        [
            "pass quick on lo0 inet proto tcp from any to 127.0.0.2 port = 53",
            "pass quick on lo0 inet proto udp from any to 127.0.0.2 port = 53",
            "pass quick on lo0 inet proto tcp from any to 127.0.0.1 port = 15053",
            "pass quick on lo0 inet proto udp from any to 127.0.0.1 port = 15053",
            "pass quick on lo0 inet proto tcp from any to 127.0.0.1 port = 5053",
            "pass quick on lo0 inet proto udp from any to 127.0.0.1 port = 5053",
            "pass out quick on bridge100 inet proto tcp from any to 192.168.64.2 port = 53",
            "pass out quick on bridge100 inet proto udp from any to 192.168.64.2 port = 53",
            "block return out quick on ! lo0 inet proto tcp from any to any port = 53",
            "block return out quick on ! lo0 inet proto udp from any to any port = 53",
            "block return out quick on ! lo0 inet6 proto tcp from any to any port = 53",
            "block return out quick on ! lo0 inet6 proto udp from any to any port = 53",
        ]
    )

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        _ = timeout
        if cmd[:2] == ["/sbin/pfctl", "-vnf"]:
            return runtime.CommandOutcome(cmd, 0, expected_filter, "")
        mapping = {
            ("sudo", "-n", "/sbin/pfctl", "-s", "info"): (0, "Status: Enabled", ""),
            ("sudo", "-n", "/sbin/pfctl", "-sr"): (
                0,
                'anchor "com.nextlevelapex.dns" all\nanchor "com.apple/*" all',
                "",
            ),
            (
                "sudo",
                "-n",
                "/sbin/pfctl",
                "-a",
                runtime.PF_ANCHOR_NAME,
                "-sr",
            ): (0, expected_filter, ""),
            (
                "sudo",
                "-n",
                "/sbin/pfctl",
                "-a",
                runtime.PF_ANCHOR_NAME,
                "-sn",
            ): (0, "", ""),
            (
                "launchctl",
                "print",
                f"system/{runtime.PF_GUARD_LABEL}",
            ): (0, f"state = running\nprogram = {runtime.PF_GUARD_SCRIPT_PATH}", ""),
            (
                "launchctl",
                "print",
                f"system/{runtime.PF_ENABLE_LABEL}",
            ): (
                0,
                (
                    f"last exit code = 0\npath = {runtime.PF_ENABLE_PLIST_PATH}\n"
                    f"program = {runtime.PF_ENABLE_SCRIPT_PATH}\n"
                    "run interval = 10 seconds"
                ),
                "",
            ),
            ("sudo", "-n", "/bin/cat", str(runtime.PF_ENABLE_TOKEN_PATH)): (
                0,
                "987654321\n",
                "",
            ),
            ("sudo", "-n", "/sbin/pfctl", "-s", "References"): (
                0,
                "TOKENS:\n123 pfctl 987654321 0 days 00:00:05\n",
                "",
            ),
            ("route", "-n", "get", runtime.PLAINTEXT_DNS_IPV4_PROBE): (
                0,
                "interface: en0",
                "",
            ),
            (
                "route",
                "-n",
                "get",
                "-inet6",
                runtime.PLAINTEXT_DNS_IPV6_PROBE,
            ): (1, "", "not in table"),
            ("route", "-n", "get", runtime.EXPECTED_RESOLVER_IP): (
                0,
                "interface: bridge100",
                "",
            ),
        }
        if cmd and cmd[0] == "dig":
            return runtime.CommandOutcome(cmd, 9, "", "connection refused")
        returncode, stdout, stderr = mapping[tuple(cmd)]
        return runtime.CommandOutcome(cmd, returncode, stdout, stderr)

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.validate_pf_privacy_guard()

    assert result["success"] is True
    assert result["live_policy"]["main_filter_contract"]["success"] is True
    assert result["live_policy"]["observed_nat"] == []
    assert result["live_policy"]["durable_enable"]["success"] is True
    assert result["plaintext_dns_probes"]["pihole_bridge_exception_bound"] is True


def test_pf_reference_match_requires_decimal_token_on_numeric_row():
    references = "TOKENS:\n123 pfctl 987654321 0 days 00:00:05\n"

    assert runtime._pf_reference_contains_token(references, "987654321") is True
    assert runtime._pf_reference_contains_token(references, "987654") is False
    assert runtime._pf_reference_contains_token("header 987654321", "987654321") is False
    assert runtime._pf_reference_contains_token(references, "not-a-token") is False


def test_validate_root_frontdoor_proves_files_jobs_alias_and_both_transports(monkeypatch):
    monkeypatch.setattr(
        runtime,
        "_root_file_contract",
        lambda path, **kwargs: {"success": True, "path": str(path)},
    )
    monkeypatch.setattr(
        runtime,
        "_root_binary_contract",
        lambda path, **kwargs: {"success": True, "path": str(path)},
    )

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        _ = timeout
        if cmd == ["launchctl", "print", f"system/{runtime.FRONTDOOR_LABEL}"]:
            return runtime.CommandOutcome(
                cmd,
                0,
                (
                    f"state = running\nprogram = {runtime.FRONTDOOR_BINARY_PATH}\n"
                    f"{runtime.FRONTDOOR_CONFIG_PATH}"
                ),
                "",
            )
        if cmd == ["launchctl", "print", f"system/{runtime.FRONTDOOR_ALIAS_LABEL}"]:
            return runtime.CommandOutcome(cmd, 0, "last exit code = 0", "")
        if cmd == ["/sbin/ifconfig", "lo0"]:
            return runtime.CommandOutcome(
                cmd,
                0,
                "inet 127.0.0.1 netmask 0xff000000\ninet 127.0.0.2 netmask 0xffffffff",
                "",
            )
        if cmd and cmd[0] == "dig":
            assert f"@{runtime.SYSTEM_RESOLVER_IP}" in cmd
            return runtime.CommandOutcome(cmd, 0, "93.184.216.34", "")
        raise AssertionError(cmd)

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.validate_root_frontdoor()

    assert result["success"] is True
    assert result["frontdoor_identity"] is True
    assert result["alias_identity"] is True
    assert result["alias_present"] is True


def test_inspect_pihole_container_detects_image_drift(monkeypatch):
    settings = _settings()
    monkeypatch.setattr(
        runtime,
        "inspect_container",
        lambda name, context=None: {
            "Config": {"Image": "pihole/pihole:latest"},
            "HostConfig": {
                "PortBindings": {
                    "53/tcp": [{"HostIp": settings.resolver_ip, "HostPort": "53"}],
                    "53/udp": [{"HostIp": settings.resolver_ip, "HostPort": "53"}],
                    "80/tcp": [
                        {"HostIp": settings.resolver_ip, "HostPort": str(settings.pihole_web_port)}
                    ],
                },
                "RestartPolicy": {"Name": "unless-stopped"},
            },
            "State": {"Running": True, "Health": {"Status": "healthy"}},
        },
    )

    summary = runtime.inspect_pihole_container(settings)

    assert summary["present"] is True
    assert summary["recreate_required"] is True


def test_inspect_pihole_container_requires_loopback_udp_and_tcp_publication(monkeypatch):
    settings = _settings()
    monkeypatch.setattr(
        runtime,
        "inspect_container",
        lambda name, context=None: {
            "Config": {
                "Image": settings.pihole_image,
                "Env": ["WEBPASSWORD_FILE=pihole_admin_password"],
            },
            "HostConfig": {
                "Binds": [f"{runtime.PASSWORD_PATH}:/run/secrets/pihole_admin_password:ro"],
                "PortBindings": {
                    "53/tcp": [{"HostIp": settings.resolver_ip, "HostPort": "53"}],
                    "53/udp": [{"HostIp": settings.resolver_ip, "HostPort": "53"}],
                    "80/tcp": [
                        {"HostIp": settings.resolver_ip, "HostPort": str(settings.pihole_web_port)}
                    ],
                },
                "RestartPolicy": {"Name": "unless-stopped"},
            },
            "State": {"Running": True, "Health": {"Status": "healthy"}},
        },
    )

    assert runtime.inspect_pihole_container(settings)["recreate_required"] is True


@pytest.mark.parametrize(
    ("extra_hosts", "expected_recreation"),
    [
        ([runtime.PIHOLE_HOST_MAPPING], False),
        (None, True),
        (["host.docker.internal:172.17.0.1"], True),
        ([runtime.PIHOLE_HOST_MAPPING, "unexpected.example:192.0.2.1"], True),
    ],
)
def test_inspect_pihole_container_accepts_only_persisted_mac_host_mapping(
    monkeypatch, extra_hosts, expected_recreation
):
    settings = _settings()
    monkeypatch.setattr(
        runtime,
        "inspect_container",
        lambda name, context=None: {
            "Config": {
                "Image": settings.pihole_image,
                "Labels": {"com.nextlevelapex.managed": "dns-stack"},
                "Env": [
                    "WEBPASSWORD_FILE=pihole_admin_password",
                    "FTLCONF_dns_listeningMode=ALL",
                    f"FTLCONF_dns_upstreams={settings.pihole_upstream}",
                ],
            },
            "HostConfig": {
                "NetworkMode": "bridge",
                "Privileged": False,
                "CapAdd": None,
                "ExtraHosts": extra_hosts,
                "Binds": [
                    f"{runtime.PIHOLE_DATA}:/etc/pihole",
                    f"{runtime.DNSMASQ_DATA}:/etc/dnsmasq.d",
                    f"{runtime.PASSWORD_PATH}:/run/secrets/pihole_admin_password:ro",
                ],
                "PortBindings": {
                    "53/tcp": [
                        {"HostIp": settings.resolver_ip, "HostPort": "53"},
                        {
                            "HostIp": settings.pihole_loopback_ip,
                            "HostPort": str(settings.pihole_loopback_port),
                        },
                    ],
                    "53/udp": [
                        {"HostIp": settings.resolver_ip, "HostPort": "53"},
                        {
                            "HostIp": settings.pihole_loopback_ip,
                            "HostPort": str(settings.pihole_loopback_port),
                        },
                    ],
                    "80/tcp": [
                        {"HostIp": settings.resolver_ip, "HostPort": str(settings.pihole_web_port)}
                    ],
                },
                "RestartPolicy": {"Name": "unless-stopped"},
            },
            "State": {"Running": True, "Health": {"Status": "healthy"}},
        },
    )

    assert runtime.inspect_pihole_container(settings)["recreate_required"] is expected_recreation


def test_inspect_pihole_container_rejects_extra_publication(monkeypatch):
    settings = _settings()
    monkeypatch.setattr(
        runtime,
        "inspect_container",
        lambda name, context=None: {
            "Config": {
                "Image": settings.pihole_image,
                "Labels": {"com.nextlevelapex.managed": "dns-stack"},
                "Env": [
                    "WEBPASSWORD_FILE=pihole_admin_password",
                    "FTLCONF_dns_listeningMode=ALL",
                    f"FTLCONF_dns_upstreams={settings.pihole_upstream}",
                ],
            },
            "HostConfig": {
                "NetworkMode": "bridge",
                "Privileged": False,
                "CapAdd": None,
                "Binds": [
                    f"{runtime.PIHOLE_DATA}:/etc/pihole",
                    f"{runtime.DNSMASQ_DATA}:/etc/dnsmasq.d",
                    f"{runtime.PASSWORD_PATH}:/run/secrets/pihole_admin_password:ro",
                ],
                "PortBindings": {
                    "53/tcp": [
                        {"HostIp": settings.resolver_ip, "HostPort": "53"},
                        {
                            "HostIp": settings.pihole_loopback_ip,
                            "HostPort": str(settings.pihole_loopback_port),
                        },
                        {"HostIp": "0.0.0.0", "HostPort": "53"},
                    ],
                    "53/udp": [
                        {"HostIp": settings.resolver_ip, "HostPort": "53"},
                        {
                            "HostIp": settings.pihole_loopback_ip,
                            "HostPort": str(settings.pihole_loopback_port),
                        },
                    ],
                    "80/tcp": [
                        {"HostIp": settings.resolver_ip, "HostPort": str(settings.pihole_web_port)}
                    ],
                },
                "RestartPolicy": {"Name": "unless-stopped"},
            },
            "State": {"Running": True, "Health": {"Status": "healthy"}},
        },
    )

    summary = runtime.inspect_pihole_container(settings)

    assert summary["recreate_required"] is True
    assert summary["port_contract"] is False


def test_render_launch_agent_matches_dnscrypt_proxy_contract():
    settings = _settings()
    rendered = runtime.render_launch_agent(settings, settings.dnscrypt_proxy_binary_path)
    parsed = plistlib.loads(rendered.encode("utf-8"))

    assert parsed["Label"] == "com.local.doh"
    assert parsed["ProgramArguments"] == [
        "/opt/homebrew/sbin/dnscrypt-proxy",
        "-config",
        str(settings.dnscrypt_proxy_config_path),
        "-logfile-truncate",
    ]
    assert parsed["RunAtLoad"] is True
    assert parsed["KeepAlive"] is True


def test_render_dnscrypt_proxy_config_matches_live_topology():
    rendered = runtime.render_dnscrypt_proxy_config(_settings())

    assert 'listen_addresses = ["127.0.0.1:5053"]' in rendered
    assert "dnscrypt_servers = false" in rendered
    assert "doh_servers = true" in rendered
    assert "odoh_servers = false" in rendered
    assert "ignore_system_dns = true" in rendered
    assert "netprobe_address = '1.1.1.1:443'" in rendered
    assert "1.1.1.1:53" not in rendered
    assert "[sources]" in rendered
    assert "file = ''" in rendered
    assert rendered.count("stamp = 'sdns://") == 2
    assert "proxy-dns" not in rendered


def test_render_coredns_config_matches_mechanically_proven_failover_contract():
    rendered = runtime.render_coredns_config(_settings())
    active_lines = [
        line.strip()
        for line in rendered.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]

    assert ".:15053 {" in active_lines
    assert "bind 127.0.0.1" in active_lines
    assert "forward . 192.168.64.2:53 {" in active_lines
    assert "policy sequential" in active_lines
    assert "max_fails 1" in active_lines
    assert "max_connect_attempts 1" in active_lines
    assert "read_timeout 1s" in active_lines
    assert "expire 10s" in active_lines
    assert not any(line.startswith("failover ") for line in active_lines)
    assert "health_check 1s" in active_lines
    assert "force_tcp" in active_lines
    assert "failfast_all_unhealthy_upstreams" in active_lines
    assert not any(line.startswith(("next ", "cache ")) for line in active_lines)


def test_render_coredns_launch_agent_matches_managed_contract():
    settings = _settings()
    rendered = runtime.render_coredns_launch_agent(settings, settings.coredns_binary_path)
    parsed = plistlib.loads(rendered.encode("utf-8"))

    assert parsed["Label"] == "com.nextlevelapex.coredns"
    assert parsed["ProgramArguments"] == [
        "/opt/homebrew/bin/coredns",
        "-conf",
        str(settings.coredns_config_path),
    ]
    assert parsed["RunAtLoad"] is True
    assert parsed["KeepAlive"] is True
    assert parsed["ProcessType"] == "Background"
    assert parsed["ThrottleInterval"] == 5


def test_validate_coredns_config_rejects_bypass_rcodes_before_start(monkeypatch, tmp_path):
    content = runtime.render_coredns_config(_settings()).replace(
        "        expire 10s",
        "        expire 10s\n        failover SERVFAIL",
    )

    def unexpected_popen(*args, **kwargs):
        raise AssertionError("invalid config must be rejected before process start")

    monkeypatch.setattr(runtime.subprocess, "Popen", unexpected_popen)

    result = runtime.validate_coredns_config(
        Path("/opt/homebrew/bin/coredns"),
        content,
        tmp_path,
    )

    assert result["success"] is False
    assert "RCODE failover directives are forbidden" in result["error"]


def test_validate_dnscrypt_proxy_binary_accepts_owned_homebrew_style_symlink(tmp_path):
    target = tmp_path / "Cellar" / "dnscrypt-proxy"
    target.parent.mkdir()
    target.write_text("#!/bin/sh\n", encoding="utf-8")
    target.chmod(0o755)
    link = tmp_path / "dnscrypt-proxy"
    link.symlink_to(target)

    result = runtime.validate_dnscrypt_proxy_binary(link)

    assert result["success"] is True
    assert result["is_symlink"] is True
    assert result["resolved_path"] == str(target)


def test_validate_dnscrypt_proxy_binary_rejects_world_writable_target(tmp_path):
    binary = tmp_path / "dnscrypt-proxy"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o777)

    result = runtime.validate_dnscrypt_proxy_binary(binary)

    assert result["success"] is False
    assert "world-writable" in result["error"]


def test_ensure_dnscrypt_proxy_binary_dry_run_reports_homebrew_install(monkeypatch, tmp_path):
    settings = _settings(
        {
            "networking": {
                "dnscrypt_proxy_host_agent": {
                    "binary_path": str(tmp_path / "missing-dnscrypt-proxy"),
                }
            }
        }
    )

    monkeypatch.setattr(runtime, "dnscrypt_proxy_version", lambda binary=None: None)
    monkeypatch.setattr(runtime, "brew_available", lambda: True)

    result = runtime.ensure_dnscrypt_proxy_binary(settings, dry_run=True)

    assert result.success is True
    assert result.changed is True
    assert result.path == settings.dnscrypt_proxy_binary_path
    assert any("Would install DNSCrypt Proxy 2.1.16" in text for _, text in result.messages)


def test_ensure_dnscrypt_proxy_binary_reuses_exact_secure_binary(monkeypatch, tmp_path):
    binary = tmp_path / "dnscrypt-proxy"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    settings = _settings(
        {
            "networking": {
                "dnscrypt_proxy_host_agent": {
                    "binary_path": str(binary),
                }
            }
        }
    )
    monkeypatch.setattr(runtime, "dnscrypt_proxy_version", lambda path: "2.1.16")
    monkeypatch.setattr(runtime, "is_brew_formula_installed", lambda formula: False)

    result = runtime.ensure_dnscrypt_proxy_binary(settings)

    assert result.success is True
    assert result.changed is False
    assert result.path == binary
    assert result.source == "configured"


def test_ensure_coredns_binary_reuses_exact_secure_binary(monkeypatch, tmp_path):
    binary = tmp_path / "coredns"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    settings = _settings(
        {
            "networking": {
                "coredns_host_agent": {
                    "binary_path": str(binary),
                }
            }
        }
    )
    monkeypatch.setattr(runtime, "coredns_version", lambda path: "1.14.6")
    monkeypatch.setattr(runtime, "is_brew_formula_installed", lambda formula: False)

    result = runtime.ensure_coredns_binary(settings)

    assert result.success is True
    assert result.changed is False
    assert result.path == binary
    assert result.source == "configured"


def test_ensure_coredns_service_validates_templates_before_stopping_homebrew(
    monkeypatch,
    tmp_path,
):
    settings = _settings()
    commands: list[list[str]] = []
    monkeypatch.setattr(
        runtime,
        "ensure_coredns_binary",
        lambda settings, dry_run=False: runtime.CoreDNSBinaryResult(
            True,
            path=settings.coredns_binary_path,
        ),
    )
    monkeypatch.setattr(runtime, "brew_available", lambda: True)
    monkeypatch.setattr(
        runtime,
        "launch_agent_loaded",
        lambda label: label == "homebrew.mxcl.coredns",
    )
    monkeypatch.setattr(runtime, "COREDNS_CONFIG_TEMPLATE", tmp_path / "missing-Corefile.j2")

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        commands.append(cmd)
        return runtime.CommandOutcome(cmd, 0, "", "")

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.ensure_coredns_service(settings)

    assert result.success is False
    assert not any(cmd[:4] == ["brew", "services", "stop", "coredns"] for cmd in commands)


def test_atomic_write_managed_is_idempotent_and_sets_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, "MANAGED_HOME", tmp_path)
    target = tmp_path / "Library" / "Application Support" / "NextLevelApex" / "config.toml"

    assert runtime.atomic_write_managed(target, "first\n", mode=0o600) is True
    assert target.read_text(encoding="utf-8") == "first\n"
    assert target.stat().st_mode & 0o777 == 0o600
    assert runtime.atomic_write_managed(target, "first\n", mode=0o600) is False


def test_atomic_write_managed_refuses_symlink_target(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, "MANAGED_HOME", tmp_path)
    outside = tmp_path / "outside"
    outside.write_text("do-not-touch", encoding="utf-8")
    target = tmp_path / "Library" / "config.toml"
    target.parent.mkdir()
    target.symlink_to(outside)

    try:
        runtime.atomic_write_managed(target, "replacement", mode=0o600)
    except RuntimeError as exc:
        assert "symlinked managed file" in str(exc)
    else:
        raise AssertionError("symlinked managed file was not rejected")

    assert outside.read_text(encoding="utf-8") == "do-not-touch"


def test_validate_dnscrypt_proxy_config_uses_ephemeral_file(monkeypatch, tmp_path):
    observed: dict[str, object] = {}

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        config_path = Path(cmd[-1])
        observed["cmd"] = cmd
        observed["existed_during_check"] = config_path.exists()
        observed["config_path"] = config_path
        return runtime.CommandOutcome(cmd, 0, "Configuration successfully checked", "")

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.validate_dnscrypt_proxy_config(
        Path("/opt/homebrew/sbin/dnscrypt-proxy"),
        "listen_addresses = ['127.0.0.1:5053']\n",
        tmp_path,
    )

    assert result["success"] is True
    assert observed["existed_during_check"] is True
    assert observed["cmd"][:3] == [
        "/opt/homebrew/sbin/dnscrypt-proxy",
        "-check",
        "-config",
    ]
    assert Path(observed["config_path"]).exists() is False


def test_launch_agent_identity_rejects_wrong_program(monkeypatch):
    settings = _settings()

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        return runtime.CommandOutcome(
            cmd,
            0,
            (
                "state = running\n"
                "program = /tmp/not-dnscrypt\n"
                f"-config\n{settings.dnscrypt_proxy_config_path}\n-logfile-truncate\n"
            ),
            "",
        )

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.launch_agent_identity(
        settings,
        settings.dnscrypt_proxy_binary_path,
    )

    assert result["success"] is False
    assert result["state_running"] is True
    assert result["program_matches"] is False


def test_rollback_restores_previous_managed_files(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, "MANAGED_HOME", tmp_path)
    config_path = tmp_path / "Library" / "Application Support" / "NextLevelApex" / "config.toml"
    launch_path = tmp_path / "Library" / "LaunchAgents" / "com.local.doh.plist"
    monkeypatch.setattr(runtime, "LAUNCH_AGENT_PATH", launch_path)
    settings = _settings(
        {
            "networking": {
                "dnscrypt_proxy_host_agent": {
                    "config_path": str(config_path),
                }
            }
        }
    )
    runtime.atomic_write_managed(config_path, "new-config\n", mode=0o600)
    runtime.atomic_write_managed(launch_path, "new-plist\n", mode=0o644)
    commands: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        commands.append(cmd)
        return runtime.CommandOutcome(cmd, 0, "", "")

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.rollback_dnscrypt_proxy_files(
        settings,
        "previous-config\n",
        "previous-plist\n",
    )

    assert result["success"] is True
    assert config_path.read_text(encoding="utf-8") == "previous-config\n"
    assert launch_path.read_text(encoding="utf-8") == "previous-plist\n"
    assert any("bootout" in cmd for cmd in commands)
    assert any("bootstrap" in cmd for cmd in commands)


def test_coredns_rollback_restores_loaded_provisional_before_stale_canonical(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(runtime, "MANAGED_HOME", tmp_path)
    config_path = tmp_path / "Library" / "Application Support" / "NextLevelApex" / "Corefile"
    canonical_path = tmp_path / "Library" / "LaunchAgents" / "canonical.plist"
    provisional_path = tmp_path / "Library" / "LaunchAgents" / "provisional.plist"
    monkeypatch.setattr(runtime, "COREDNS_LAUNCH_AGENT_PATH", canonical_path)
    monkeypatch.setattr(runtime, "PROVISIONAL_COREDNS_LAUNCH_AGENT_PATH", provisional_path)
    settings = _settings(
        {
            "networking": {
                "coredns_host_agent": {
                    "config_path": str(config_path),
                }
            }
        }
    )
    runtime.atomic_write_managed(config_path, "new-config\n", mode=0o600)
    runtime.atomic_write_managed(canonical_path, "new-canonical\n", mode=0o644)
    runtime.atomic_write_managed(provisional_path, "new-provisional\n", mode=0o644)
    commands: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        commands.append(cmd)
        return runtime.CommandOutcome(cmd, 0, "", "")

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.rollback_coredns_files(
        settings,
        "previous-config\n",
        "stale-canonical\n",
        restore_canonical=False,
        provisional_plist="working-provisional\n",
        restore_provisional=True,
    )

    bootstrap_paths = [cmd[-1] for cmd in commands if "bootstrap" in cmd]
    assert result["success"] is True
    assert bootstrap_paths == [str(provisional_path)]
    assert canonical_path.read_text(encoding="utf-8") == "stale-canonical\n"
    assert provisional_path.read_text(encoding="utf-8") == "working-provisional\n"


def test_ensure_dnscrypt_proxy_service_rolls_back_on_identity_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, "MANAGED_HOME", tmp_path)
    config_path = tmp_path / "Library" / "Application Support" / "NextLevelApex" / "config.toml"
    launch_path = tmp_path / "Library" / "LaunchAgents" / "com.local.doh.plist"
    launch_log = tmp_path / "Library" / "Logs" / "com.local.doh.log"
    proxy_log = tmp_path / "Library" / "Logs" / "NextLevelApex" / "dnscrypt-proxy.log"
    monkeypatch.setattr(runtime, "LAUNCH_AGENT_PATH", launch_path)
    monkeypatch.setattr(runtime, "LAUNCH_AGENT_LOG", launch_log)
    monkeypatch.setattr(runtime, "DNSCRYPT_PROXY_LOG", proxy_log)
    settings = _settings(
        {
            "networking": {
                "dnscrypt_proxy_host_agent": {
                    "config_path": str(config_path),
                }
            }
        }
    )
    binary = settings.dnscrypt_proxy_binary_path
    monkeypatch.setattr(
        runtime,
        "ensure_dnscrypt_proxy_binary",
        lambda settings, dry_run=False: runtime.DNSCryptProxyBinaryResult(
            True,
            path=binary,
        ),
    )
    monkeypatch.setattr(runtime, "brew_available", lambda: False)
    monkeypatch.setattr(
        runtime,
        "capture_legacy_container_states",
        lambda names: ([], {"contexts": [], "states": []}),
    )
    monkeypatch.setattr(runtime, "launch_agent_loaded", lambda label: False)
    monkeypatch.setattr(
        runtime,
        "validate_dnscrypt_proxy_config",
        lambda binary, content, directory: {"success": True},
    )
    identities = iter(
        [
            {"success": False, "error": "not loaded"},
            {"success": False, "error": "wrong program"},
        ]
    )
    monkeypatch.setattr(runtime, "launch_agent_identity", lambda settings, binary: next(identities))
    monkeypatch.setattr(runtime, "dnscrypt_proxy_listener_healthy", lambda settings: False)
    monkeypatch.setattr(
        runtime,
        "reload_launch_agent",
        lambda: {"success": True},
    )
    monkeypatch.setattr(runtime, "wait_for_dnscrypt_proxy_health", lambda settings: True)
    rollback_calls: list[tuple[str | None, str | None]] = []
    monkeypatch.setattr(
        runtime,
        "rollback_dnscrypt_proxy_files",
        lambda settings, config, plist, **kwargs: rollback_calls.append((config, plist))
        or {"success": True},
    )

    result = runtime.ensure_dnscrypt_proxy_service(settings)

    assert result.success is False
    assert rollback_calls == [(None, None)]
    assert "launch_agent_identity" in result.evidence


def _stub_orchestration(monkeypatch):
    sequence: list[str] = []
    dns_calls: list[tuple[str, tuple[str, ...]]] = []
    validations: list[bool] = []
    snapshots = iter(
        [
            {
                "active_service": "Wi-Fi",
                "configured_resolvers": ["192.168.64.2"],
                "docker_context": "colima",
                "colima": {"running": True, "ip_address": "192.168.64.2"},
                "containers": ["pihole"],
                "default_server": "SERVER: 192.168.64.2#53",
                "connectivity": "HTTP/2 200",
                "listeners": "",
            },
            {
                "active_service": "Wi-Fi",
                "configured_resolvers": ["127.0.0.2"],
                "docker_context": "colima",
                "colima": {"running": True, "ip_address": "192.168.64.2"},
                "containers": ["pihole"],
                "default_server": "SERVER: 127.0.0.2#53",
                "connectivity": "HTTP/2 200",
                "listeners": "",
            },
        ]
    )

    monkeypatch.setattr(
        runtime,
        "validate_dns_cutover_lease",
        lambda: {"success": True, "remaining_seconds": 1800},
    )
    monkeypatch.setattr(runtime, "capture_runtime_snapshot", lambda: next(snapshots))
    monkeypatch.setattr(
        runtime,
        "capture_network_service_dns_snapshot",
        lambda service: (
            runtime.NetworkServiceDNSSnapshot(service, ("192.168.64.2",)),
            {
                "success": True,
                "service": service,
                "servers": ["192.168.64.2"],
                "automatic": False,
            },
        ),
    )
    monkeypatch.setattr(
        runtime,
        "set_network_service_dns",
        lambda service, servers, dry_run=False, snapshot=None: dns_calls.append(
            (service, tuple(servers))
        )
        or runtime.StepResult(
            True,
            changed=True,
            messages=[(Severity.INFO, f"set {service}")],
            evidence={},
        ),
    )
    monkeypatch.setattr(
        runtime,
        "ensure_dnscrypt_proxy_service",
        lambda settings, dry_run=False: sequence.append("dnscrypt") or runtime.StepResult(True),
    )
    monkeypatch.setattr(
        runtime,
        "ensure_coredns_service",
        lambda settings, dry_run=False: sequence.append("coredns") or runtime.StepResult(True),
    )
    monkeypatch.setattr(
        runtime,
        "validate_privacy_fallback_health",
        lambda settings, require_system_resolver: {"success": True},
    )
    monkeypatch.setattr(
        runtime,
        "validate_tunnel_dns_mutation_safety",
        lambda: {
            "success": True,
            "resolver_interfaces": [],
            "active_tunnel_dns_interfaces": [],
        },
    )
    monkeypatch.setattr(runtime, "active_network_service_name", lambda: "Wi-Fi")
    monkeypatch.setattr(
        runtime,
        "canonical_resolver_health",
        lambda settings: {"success": True},
    )
    monkeypatch.setattr(
        runtime,
        "ensure_colima_runtime",
        lambda config, settings, dry_run=False: sequence.append("colima")
        or runtime.StepResult(True),
    )
    monkeypatch.setattr(
        runtime,
        "ensure_docker_context_colima",
        lambda dry_run=False: sequence.append("docker-context") or runtime.StepResult(True),
    )
    monkeypatch.setattr(
        runtime,
        "remove_legacy_containers",
        lambda dry_run=False: sequence.append("legacy-cleanup") or runtime.StepResult(True),
    )
    monkeypatch.setattr(
        runtime,
        "ensure_pihole_container",
        lambda settings, dry_run=False: sequence.append("pihole") or runtime.StepResult(True),
    )
    monkeypatch.setattr(
        runtime,
        "validate_dns_stack",
        lambda settings, require_default_resolver: validations.append(require_default_resolver)
        or runtime.StepResult(True),
    )
    return sequence, dns_calls, validations


def test_orchestrate_keeps_local_dns_and_starts_fallback_before_primary_repair(monkeypatch):
    sequence, dns_calls, validations = _stub_orchestration(monkeypatch)

    result = runtime.orchestrate_dns_stack({"networking": {"set_system_dns": True}}, dry_run=False)

    assert result.success is True
    assert sequence == [
        "dnscrypt",
        "coredns",
        "colima",
        "docker-context",
        "legacy-cleanup",
        "pihole",
    ]
    assert dns_calls == [("Wi-Fi", ("127.0.0.2",))]
    assert all(servers for _, servers in dns_calls)
    assert validations == [False, True]
    assert "temporary_dns_release" not in result.evidence


def test_orchestrate_never_mutates_dns_when_set_system_dns_is_disabled(monkeypatch):
    _, dns_calls, validations = _stub_orchestration(monkeypatch)

    result = runtime.orchestrate_dns_stack({"networking": {"set_system_dns": False}})

    assert result.success is True
    assert dns_calls == []
    assert validations == [False, False]


def test_orchestrate_dry_run_does_not_require_unapplied_system_resolver(monkeypatch):
    _, dns_calls, validations = _stub_orchestration(monkeypatch)

    result = runtime.orchestrate_dns_stack(
        {"networking": {"set_system_dns": True}},
        dry_run=True,
    )

    assert result.success is True
    assert dns_calls == [("Wi-Fi", ("127.0.0.2",))]
    assert validations == [False, False]


def test_orchestrate_refuses_resolver_mutation_for_tunnel_dns(monkeypatch):
    sequence, dns_calls, validations = _stub_orchestration(monkeypatch)
    monkeypatch.setattr(
        runtime,
        "validate_tunnel_dns_mutation_safety",
        lambda: {
            "success": False,
            "failure": "active_tunnel_dns",
            "resolver_interfaces": ["utun4"],
            "active_tunnel_dns_interfaces": ["utun4"],
        },
    )

    result = runtime.orchestrate_dns_stack({"networking": {"set_system_dns": True}})

    assert result.success is False
    assert sequence == ["dnscrypt", "coredns"]
    assert dns_calls == []
    assert validations == []
    assert result.evidence["tunnel_dns_mutation_guard"]["active_tunnel_dns_interfaces"] == ["utun4"]
    assert any("tunnel DNS" in text for _, text in result.messages)


def test_orchestrate_rolls_back_exact_service_snapshot_on_active_service_race(monkeypatch):
    sequence, _, _ = _stub_orchestration(monkeypatch)
    active_services = iter(["Wi-Fi", "USB Ethernet"])
    rollbacks: list[runtime.NetworkServiceDNSSnapshot] = []
    monkeypatch.setattr(runtime, "active_network_service_name", lambda: next(active_services))
    monkeypatch.setattr(
        runtime,
        "restore_network_service_dns",
        lambda snapshot: rollbacks.append(snapshot)
        or runtime.StepResult(True, changed=True, evidence={"verified": True}),
    )

    result = runtime.orchestrate_dns_stack({"networking": {"set_system_dns": True}})

    assert result.success is False
    assert sequence == ["dnscrypt", "coredns"]
    assert rollbacks == [runtime.NetworkServiceDNSSnapshot("Wi-Fi", ("192.168.64.2",))]
    assert result.evidence["mac_resolver_rollback"] == {
        "trigger": "active_service_changed",
        "success": True,
        "verified": True,
    }


def test_orchestrate_rolls_back_snapshot_when_postmutation_privacy_proof_fails(
    monkeypatch,
):
    sequence, _, _ = _stub_orchestration(monkeypatch)
    rollbacks: list[runtime.NetworkServiceDNSSnapshot] = []
    monkeypatch.setattr(
        runtime,
        "validate_privacy_fallback_health",
        lambda settings, require_system_resolver: {
            "success": not require_system_resolver,
        },
    )
    monkeypatch.setattr(
        runtime,
        "restore_network_service_dns",
        lambda snapshot: rollbacks.append(snapshot)
        or runtime.StepResult(True, changed=True, evidence={"verified": True}),
    )

    result = runtime.orchestrate_dns_stack({"networking": {"set_system_dns": True}})

    assert result.success is False
    assert sequence == ["dnscrypt", "coredns"]
    assert rollbacks == [runtime.NetworkServiceDNSSnapshot("Wi-Fi", ("192.168.64.2",))]
    assert result.evidence["mac_resolver_rollback"] == {
        "trigger": "privacy_fallback_validation_failed",
        "success": True,
        "verified": True,
    }


def test_orchestrate_refuses_dns_change_until_standard_pf_endpoint_is_healthy(monkeypatch):
    sequence, dns_calls, validations = _stub_orchestration(monkeypatch)
    monkeypatch.setattr(
        runtime,
        "canonical_resolver_health",
        lambda settings: {"success": False, "udp": {}, "tcp": {}},
    )

    result = runtime.orchestrate_dns_stack({"networking": {"set_system_dns": True}})

    assert result.success is False
    assert sequence == ["dnscrypt", "coredns"]
    assert dns_calls == []
    assert validations == []
    assert result.evidence["standard_loopback_dns_precondition"]["success"] is False
    assert any(
        "/Library/LaunchDaemons/com.nextlevelapex.dns-pf.plist" in text
        and "UDP and TCP queries to 127.0.0.2:53" in text
        for _, text in result.messages
    )


def test_orchestrate_refuses_dns_change_until_exact_privacy_policy_is_proven(
    monkeypatch,
):
    sequence, dns_calls, validations = _stub_orchestration(monkeypatch)
    monkeypatch.setattr(
        runtime,
        "validate_privacy_fallback_health",
        lambda settings, require_system_resolver: {"success": False},
    )

    result = runtime.orchestrate_dns_stack({"networking": {"set_system_dns": True}})

    assert result.success is False
    assert sequence == ["dnscrypt", "coredns"]
    assert dns_calls == []
    assert validations == []
    assert result.evidence["pre_mutation_privacy_fallback_health"]["success"] is False
    assert any("Refusing to change macOS DNS" in text for _, text in result.messages)


def test_orchestrate_reports_primary_failure_as_degraded_when_fallback_is_proven(monkeypatch):
    _, dns_calls, validations = _stub_orchestration(monkeypatch)
    monkeypatch.setattr(
        runtime,
        "ensure_colima_runtime",
        lambda config, settings, dry_run=False: runtime.StepResult(
            False,
            messages=[(Severity.ERROR, "Colima unavailable.")],
        ),
    )

    result = runtime.orchestrate_dns_stack({"networking": {"set_system_dns": True}})

    assert result.success is True
    assert dns_calls == [("Wi-Fi", ("127.0.0.2",))]
    assert validations == []
    assert result.evidence["operational_status"] == "degraded_filtering"
    assert result.evidence["primary_repair_failure"]["component"] == "Colima"
    assert any("DEGRADED FILTERING" in text for _, text in result.messages)


def test_degraded_primary_result_preserves_privacy_success_without_hiding_filter_loss(
    monkeypatch,
):
    monkeypatch.setattr(
        runtime,
        "validate_privacy_fallback_health",
        lambda settings, require_system_resolver: {"success": True},
    )
    evidence: dict = {"pihole": {"error": "container unavailable"}}
    messages = [(Severity.ERROR, "Pi-hole did not become healthy in time.")]

    result = runtime.degraded_primary_result(
        "Pi-hole",
        _settings(),
        changed=False,
        messages=messages,
        evidence=evidence,
        require_system_resolver=True,
    )

    assert result.success is True
    assert result.evidence["operational_status"] == "degraded_filtering"
    assert result.evidence["primary_repair_failure"]["self_heal_required"] is True
    assert all(level is not Severity.ERROR for level, _ in result.messages)
    assert any("DEGRADED FILTERING" in text for _, text in result.messages)
    assert any("Pi-hole filtering is unavailable" in text for _, text in result.messages)


def test_degraded_primary_result_fails_when_privacy_fallback_is_unproven(monkeypatch):
    monkeypatch.setattr(
        runtime,
        "validate_privacy_fallback_health",
        lambda settings, require_system_resolver: {"success": False},
    )

    result = runtime.degraded_primary_result(
        "Colima",
        _settings(),
        changed=False,
        messages=[(Severity.ERROR, "Colima failed.")],
        evidence={},
        require_system_resolver=True,
    )

    assert result.success is False
    assert result.evidence["operational_status"] == "privacy_failure"
    assert any(level is Severity.ERROR for level, _ in result.messages)


def test_remove_legacy_containers_checks_default_context_when_active_is_colima(monkeypatch):
    removals: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        if cmd[:5] == ["docker", "--context", "colima", "ps", "-a"]:
            return runtime.CommandOutcome(cmd, 0, "pihole\n", "")
        if cmd[:5] == ["docker", "--context", "default", "ps", "-a"]:
            return runtime.CommandOutcome(cmd, 0, "cloudflared\n", "")
        if cmd[:4] == ["docker", "--context", "default", "inspect"]:
            return runtime.CommandOutcome(
                cmd,
                0,
                '[{"Config":{"Image":"cloudflared:with-dig"},"State":{"Running":true}}]',
                "",
            )
        if cmd[:4] == ["docker", "--context", "default", "rm"]:
            removals.append(cmd)
            return runtime.CommandOutcome(cmd, 0, "cloudflared", "")
        return runtime.CommandOutcome(cmd, 1, "", "unexpected command")

    monkeypatch.setattr(runtime, "docker_context", lambda: "colima")
    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.remove_legacy_containers()

    assert result.success is True
    assert removals == [["docker", "--context", "default", "rm", "-f", "cloudflared"]]
    assert any(
        text == "Removed owned legacy container cloudflared from Docker context default."
        for _, text in result.messages
    )


def test_remove_legacy_containers_refuses_unknown_same_named_container(monkeypatch):
    removals: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        if cmd[:5] == ["docker", "--context", "colima", "ps", "-a"]:
            return runtime.CommandOutcome(cmd, 0, "cloudflared\n", "")
        if cmd[:4] == ["docker", "--context", "colima", "inspect"]:
            return runtime.CommandOutcome(
                cmd,
                0,
                '[{"Config":{"Image":"another-project/cloudflared:latest"},'
                '"State":{"Running":true}}]',
                "",
            )
        if cmd[:4] == ["docker", "--context", "default", "ps"]:
            return runtime.CommandOutcome(cmd, 0, "", "")
        if "rm" in cmd:
            removals.append(cmd)
        return runtime.CommandOutcome(cmd, 1, "", "unexpected command")

    monkeypatch.setattr(runtime, "docker_context", lambda: "colima")
    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.remove_legacy_containers(container_names=("cloudflared",))

    assert result.success is False
    assert removals == []
    assert any("Refusing to remove same-named container" in text for _, text in result.messages)


def test_ensure_colima_runtime_honors_start_on_run_false(monkeypatch):
    settings = _settings()
    commands: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        commands.append(cmd)
        return runtime.CommandOutcome(cmd, 0, "", "")

    monkeypatch.setattr(
        runtime, "colima_status", lambda: {"running": True, "ip_address": "1.2.3.4"}
    )
    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.ensure_colima_runtime(
        {
            "developer_tools": {
                "docker_runtime": {
                    "provider": "colima",
                    "colima": {"start_on_run": False},
                }
            }
        },
        settings,
    )

    assert result.success is False
    assert result.changed is False
    assert commands == []
    assert any("start_on_run=false blocks that mutation" in text for _, text in result.messages)


def test_colima_status_accepts_084_descriptor_without_status_field(monkeypatch):
    payload = {
        "display_name": "colima",
        "runtime": "docker",
        "ip_address": "192.168.64.2",
        "docker_socket": "unix:///Users/operator/.colima/default/docker.sock",
    }
    monkeypatch.setattr(
        runtime,
        "_run",
        lambda cmd, timeout: runtime.CommandOutcome(cmd, 0, runtime.json.dumps(payload), ""),
    )

    result = runtime.colima_status()

    assert result["running"] is True
    assert result["ip_address"] == "192.168.64.2"


def test_ensure_pihole_container_dry_run_does_not_persist_password(monkeypatch, tmp_path):
    settings = _settings()
    password_path = tmp_path / "pihole_admin_password"

    monkeypatch.setattr(runtime, "PASSWORD_PATH", password_path)
    monkeypatch.setattr(
        runtime,
        "inspect_pihole_container",
        lambda settings: {"present": False, "recreate_required": True},
    )
    monkeypatch.setattr(runtime, "inspect_container", lambda name, context=None: None)

    result = runtime.ensure_pihole_container(settings, dry_run=True)

    assert result.success is True
    assert result.changed is True
    assert password_path.exists() is False
    assert result.evidence["password_created"] is False


def test_ensure_pihole_password_file_writes_env_secret_atomically(monkeypatch, tmp_path):
    password_path = tmp_path / ".config" / "nextlevelapex" / "pihole_admin_password"
    monkeypatch.setattr(runtime, "MANAGED_HOME", tmp_path)
    monkeypatch.setattr(runtime, "PASSWORD_PATH", password_path)
    monkeypatch.setenv("NLX_PIHOLE_PASSWORD", "operator-secret")

    assert runtime.ensure_pihole_password_file(_settings()) is True
    assert password_path.read_text(encoding="utf-8") == "operator-secret"
    assert stat.S_IMODE(password_path.stat().st_mode) == 0o600
    assert runtime.ensure_pihole_password_file(_settings()) is False


def test_ensure_pihole_password_file_rotates_legacy_inline_secret(monkeypatch, tmp_path):
    password_path = tmp_path / ".config" / "nextlevelapex" / "pihole_admin_password"
    monkeypatch.setattr(runtime, "MANAGED_HOME", tmp_path)
    monkeypatch.setattr(runtime, "PASSWORD_PATH", password_path)
    runtime.atomic_write_managed(password_path, "previous-exposed-secret", mode=0o600)
    monkeypatch.setattr(runtime.secrets, "token_urlsafe", lambda length: "rotated-secret")

    assert runtime.ensure_pihole_password_file(_settings(), rotate=True) is True
    assert password_path.read_text(encoding="utf-8") == "rotated-secret"


def test_ensure_pihole_password_file_refuses_symlink(monkeypatch, tmp_path):
    outside = tmp_path / "outside-secret"
    outside.write_text("preserve-me", encoding="utf-8")
    password_path = tmp_path / ".config" / "nextlevelapex" / "pihole_admin_password"
    password_path.parent.mkdir(parents=True)
    password_path.symlink_to(outside)
    monkeypatch.setattr(runtime, "MANAGED_HOME", tmp_path)
    monkeypatch.setattr(runtime, "PASSWORD_PATH", password_path)
    monkeypatch.setenv("NLX_PIHOLE_PASSWORD", "operator-secret")

    with pytest.raises(RuntimeError, match="symlinked managed file"):
        runtime.ensure_pihole_password_file(_settings())

    assert outside.read_text(encoding="utf-8") == "preserve-me"


def test_pihole_replacement_preflights_then_rolls_back_failed_create(monkeypatch, tmp_path):
    settings = _settings()
    commands: list[list[str]] = []
    monkeypatch.setattr(runtime, "PASSWORD_PATH", tmp_path / "pihole_admin_password")
    monkeypatch.setattr(
        runtime,
        "ensure_pihole_password_file",
        lambda settings, rotate=False: False,
    )
    monkeypatch.setattr(
        runtime,
        "inspect_pihole_container",
        lambda settings: {"present": True, "recreate_required": True},
    )
    monkeypatch.setattr(runtime, "inspect_container", lambda name, context=None: None)

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        commands.append(cmd)
        create = cmd[:5] == ["docker", "--context", "colima", "run", "-d"]
        return runtime.CommandOutcome(
            cmd,
            1 if create else 0,
            "",
            "create failed" if create else "",
        )

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.ensure_pihole_container(settings)

    volume_indexes = [
        index
        for index, cmd in enumerate(commands)
        if cmd[:5] == ["docker", "--context", "colima", "volume", "create"]
    ]
    stop_index = commands.index(["docker", "--context", "colima", "stop", runtime.PIHOLE_CONTAINER])
    run_cmd = next(
        cmd for cmd in commands if cmd[:5] == ["docker", "--context", "colima", "run", "-d"]
    )
    assert result.success is False
    assert volume_indexes and max(volume_indexes) < stop_index
    assert [
        "docker",
        "--context",
        "colima",
        "rename",
        runtime.PIHOLE_CONTAINER,
        runtime.PIHOLE_ROLLBACK_CONTAINER,
    ] in commands
    assert [
        "docker",
        "--context",
        "colima",
        "rm",
        "-f",
        runtime.PIHOLE_CONTAINER,
    ] in commands
    assert [
        "docker",
        "--context",
        "colima",
        "rename",
        runtime.PIHOLE_ROLLBACK_CONTAINER,
        runtime.PIHOLE_CONTAINER,
    ] in commands
    assert [
        "docker",
        "--context",
        "colima",
        "start",
        runtime.PIHOLE_CONTAINER,
    ] in commands
    assert "WEBPASSWORD_FILE=pihole_admin_password" in run_cmd
    assert "com.nextlevelapex.managed=dns-stack" in run_cmd
    assert f"FTLCONF_dns_upstreams={settings.pihole_upstream}" in run_cmd
    assert run_cmd[run_cmd.index("--add-host") + 1] == runtime.PIHOLE_HOST_MAPPING
    assert not any(arg.startswith(("DNS1=", "DNS2=")) for arg in run_cmd)
    assert f"{runtime.PASSWORD_PATH}:/run/secrets/pihole_admin_password:ro" in run_cmd
    assert not any(arg.startswith("WEBPASSWORD=") for arg in run_cmd)
    assert result.evidence["rollback"]["success"] is True


def test_pihole_recovers_interrupted_candidate_before_validation(monkeypatch):
    settings = _settings()
    commands: list[list[str]] = []
    summaries = iter(
        [
            {"present": True, "recreate_required": True},
            {"present": True, "recreate_required": False},
            {"present": True, "recreate_required": False},
        ]
    )
    rollback_presence = iter([{"State": {"Running": False}}, None])
    monkeypatch.setattr(runtime, "inspect_pihole_container", lambda settings: next(summaries))
    monkeypatch.setattr(
        runtime,
        "inspect_container",
        lambda name, context=None: next(rollback_presence),
    )
    monkeypatch.setattr(runtime, "wait_for_pihole_health", lambda: True)
    monkeypatch.setattr(runtime, "get_pihole_upstreams", lambda: {settings.pihole_upstream})
    monkeypatch.setattr(
        runtime,
        "validate_pihole_endpoints",
        lambda settings: {"success": True},
    )

    def fake_run(cmd: list[str], timeout: int) -> runtime.CommandOutcome:
        commands.append(cmd)
        return runtime.CommandOutcome(cmd, 0, "", "")

    monkeypatch.setattr(runtime, "_run", fake_run)

    result = runtime.ensure_pihole_container(settings)

    assert result.success is True
    assert commands[:3] == [
        [
            "docker",
            "--context",
            "colima",
            "rm",
            "-f",
            runtime.PIHOLE_CONTAINER,
        ],
        [
            "docker",
            "--context",
            "colima",
            "rename",
            runtime.PIHOLE_ROLLBACK_CONTAINER,
            runtime.PIHOLE_CONTAINER,
        ],
        [
            "docker",
            "--context",
            "colima",
            "start",
            runtime.PIHOLE_CONTAINER,
        ],
    ]
    assert result.evidence["interrupted_transaction_recovery"]["success"] is True


def test_audit_browser_dns_posture_detects_chromium_override(tmp_path):
    preferences = (
        tmp_path
        / "Library"
        / "Application Support"
        / "Google"
        / "Chrome"
        / "Default"
        / "Preferences"
    )
    preferences.parent.mkdir(parents=True, exist_ok=True)
    preferences.write_text(
        '{"dns_over_https": {"mode": "secure", "templates": "https://dns.example/dns-query"}}',
        encoding="utf-8",
    )

    audit = runtime.audit_browser_dns_posture(home=tmp_path)

    assert audit["success"] is False
    assert audit["explicit_dns_overrides"][0]["browser"] == "Google Chrome"
    assert "dns_over_https" in audit["explicit_dns_overrides"][0]["findings"]


def test_audit_browser_dns_posture_detects_chromium_local_state_override(tmp_path):
    local_state = tmp_path / "Library" / "Application Support" / "Google" / "Chrome" / "Local State"
    local_state.parent.mkdir(parents=True, exist_ok=True)
    local_state.write_text(
        '{"dns_over_https": {"mode": "secure"}, "async_dns": {"enabled": true}}',
        encoding="utf-8",
    )

    audit = runtime.audit_browser_dns_posture(home=tmp_path)

    assert audit["success"] is False
    assert audit["explicit_dns_overrides"][0]["profile"] == "Local State"
    assert "dns_over_https" in audit["explicit_dns_overrides"][0]["findings"]
    assert "async_dns" in audit["explicit_dns_overrides"][0]["findings"]


def test_audit_browser_dns_posture_accepts_explicit_chromium_doh_off(tmp_path):
    local_state = tmp_path / "Library" / "Application Support" / "Google" / "Chrome" / "Local State"
    local_state.parent.mkdir(parents=True, exist_ok=True)
    local_state.write_text(
        (
            '{"dns_over_https": {"mode": "off", "templates": ""}, '
            '"async_dns": {"enabled": false}, '
            '"built_in_dns_client": {"enabled": false}}'
        ),
        encoding="utf-8",
    )

    audit = runtime.audit_browser_dns_posture(home=tmp_path)

    assert audit["success"] is True
    assert audit["explicit_dns_overrides"] == []
    assert audit["targets"][0]["profiles"][0]["explicit_dns_override"] is False


def test_audit_browser_dns_posture_flags_templates_even_when_chromium_mode_is_off(tmp_path):
    local_state = tmp_path / "Library" / "Application Support" / "Google" / "Chrome" / "Local State"
    local_state.parent.mkdir(parents=True, exist_ok=True)
    local_state.write_text(
        ('{"dns_over_https": {"mode": "off", "templates": "https://dns.example/dns-query"}}'),
        encoding="utf-8",
    )

    audit = runtime.audit_browser_dns_posture(home=tmp_path)

    assert audit["success"] is False
    assert "dns_over_https" in audit["explicit_dns_overrides"][0]["findings"]


def test_audit_browser_dns_posture_detects_firefox_trr_override(tmp_path):
    prefs = (
        tmp_path
        / "Library"
        / "Application Support"
        / "Firefox"
        / "Profiles"
        / "default-release"
        / "prefs.js"
    )
    prefs.parent.mkdir(parents=True, exist_ok=True)
    prefs.write_text('user_pref("network.trr.mode", 3);\n', encoding="utf-8")

    audit = runtime.audit_browser_dns_posture(home=tmp_path)

    assert audit["success"] is False
    assert audit["explicit_dns_overrides"][0]["browser"] == "Firefox"
    assert "network.trr.mode" in audit["explicit_dns_overrides"][0]["findings"]


def test_serialize_command_redacts_legacy_inline_pihole_password():
    result = runtime.CommandOutcome(
        cmd=["docker", "run", "-e", "WEBPASSWORD=operator-secret", "pihole"],
        returncode=0,
        stdout="container-id",
        stderr="",
    )

    serialized = runtime._serialize_command(result)

    assert serialized["cmd"] == [
        "docker",
        "run",
        "-e",
        "WEBPASSWORD=<redacted>",
        "pihole",
    ]
    assert "operator-secret" not in repr(serialized)


def test_pihole_success_retains_stopped_preimage_for_operator_rollback(monkeypatch):
    settings = _settings()
    archive = "pihole-nextlevelapex-backup-20261208T141500Z"
    summaries = iter(
        [
            {"present": True, "recreate_required": True},
            {"present": True, "recreate_required": False},
        ]
    )
    commands = []
    monkeypatch.setattr(runtime, "inspect_pihole_container", lambda settings: next(summaries))
    monkeypatch.setattr(runtime, "inspect_container", lambda name, context=None: None)
    monkeypatch.setattr(runtime, "ensure_pihole_password_file", lambda settings, rotate: False)
    monkeypatch.setattr(runtime, "wait_for_pihole_health", lambda: True)
    monkeypatch.setattr(runtime, "get_pihole_upstreams", lambda: {settings.pihole_upstream})
    monkeypatch.setattr(runtime, "validate_pihole_endpoints", lambda settings: {"success": True})

    def fake_run(cmd, timeout):
        commands.append(cmd)
        return runtime.CommandOutcome(cmd, 0, "ok", "")

    monkeypatch.setattr(runtime, "_run", fake_run)
    result = runtime.ensure_pihole_container(settings, rollback_archive=archive)
    assert result.success
    assert result.evidence["rollback_archive"] == archive
    json.dumps(result.evidence)
    assert [
        "docker",
        "--context",
        "colima",
        "rename",
        runtime.PIHOLE_ROLLBACK_CONTAINER,
        archive,
    ] in commands
    assert [
        "docker",
        "--context",
        "colima",
        "rm",
        runtime.PIHOLE_ROLLBACK_CONTAINER,
    ] not in commands


def test_pihole_rejects_invalid_archive_before_any_docker_access(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("invalid archive must not reach Docker")

    monkeypatch.setattr(runtime, "inspect_container", forbidden)
    monkeypatch.setattr(runtime, "inspect_pihole_container", forbidden)
    result = runtime.ensure_pihole_container(_settings(), rollback_archive="--bad")
    assert not result.success
    assert not result.changed

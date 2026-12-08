from __future__ import annotations

import hashlib
from pathlib import Path

from nextlevelapex.core.dns_diagnose import (
    FRONTDOOR_ALIAS_LABEL,
    FRONTDOOR_ALIAS_PLIST,
    FRONTDOOR_ALIAS_PLIST_SHA256,
    FRONTDOOR_CONFIG,
    FRONTDOOR_CONFIG_SHA256,
    FRONTDOOR_LABEL,
    FRONTDOOR_PLIST,
    FRONTDOOR_PLIST_SHA256,
    FRONTDOOR_PROGRAM,
    FRONTDOOR_PROGRAM_SHA256,
    PF_ANCHOR,
    PF_ANCHOR_FILE,
    PF_ANCHOR_SHA256,
    PF_ENABLE_LABEL,
    PF_ENABLE_PLIST,
    PF_ENABLE_PLIST_SHA256,
    PF_ENABLE_PROGRAM,
    PF_ENABLE_PROGRAM_SHA256,
    PF_ENABLE_TOKEN,
    PF_GUARD_PLIST,
    PF_GUARD_PLIST_SHA256,
    PF_GUARD_PROGRAM,
    PF_GUARD_PROGRAM_SHA256,
    CommandResult,
    _expected_pf_rules,
    collect_dns_summary,
    render_dns_summary,
)


def _runner(mapping: dict[tuple[str, ...], CommandResult | None]):
    def _run(cmd: list[str], timeout: int = 2) -> CommandResult | None:
        _ = timeout
        return mapping.get(tuple(cmd))

    return _run


def _add_listener(
    mapping: dict[tuple[str, ...], CommandResult | None],
    port: str,
    *,
    healthy: bool = True,
    address: str = "127.0.0.1",
) -> None:
    result = CommandResult(0, "93.184.216.34\n", "") if healthy else CommandResult(9, "", "timeout")
    for tcp_args in ((), ("+tcp",)):
        mapping[
            (
                "dig",
                *tcp_args,
                "+time=1",
                "+tries=1",
                "+short",
                f"@{address}",
                "-p",
                port,
                "example.com",
            )
        ] = result


def _add_blocked_dns(
    mapping: dict[tuple[str, ...], CommandResult | None],
    target: str,
) -> None:
    blocked = CommandResult(9, "", "communications error: connection refused")
    for tcp_args in ((), ("+tcp",)):
        mapping[
            (
                "dig",
                *tcp_args,
                "+time=1",
                "+tries=1",
                f"@{target}",
                "example.com",
                "A",
            )
        ] = blocked


def _add_frontdoor_ai_reachability(
    mapping: dict[tuple[str, ...], CommandResult | None],
    *,
    http_status: str = "401",
) -> None:
    host = "api.openai.com"
    address = "104.18.33.45"
    for tcp_args in ((), ("+tcp",)):
        mapping[
            (
                "dig",
                *tcp_args,
                "+time=2",
                "+tries=1",
                "+short",
                "@127.0.0.2",
                "-p",
                "53",
                host,
                "A",
            )
        ] = CommandResult(0, f"{address}\n", "")
    mapping[
        (
            "curl",
            "-q",
            "--noproxy",
            "*",
            "--silent",
            "--show-error",
            "--output",
            "/dev/null",
            "--connect-timeout",
            "4",
            "--max-time",
            "10",
            "--proto",
            "=https",
            "--tlsv1.2",
            "--header",
            "Authorization:",
            "--header",
            "x-api-key:",
            "--resolve",
            f"{host}:443:{address}",
            "--write-out",
            "%{http_code}",
            f"https://{host}/v1/models",
        )
    ] = CommandResult(0, http_status, "")
    for tcp_args in ((), ("+tcp",)):
        mapping[
            (
                "dig",
                *tcp_args,
                "+time=2",
                "+tries=1",
                "+noall",
                "+comments",
                "@127.0.0.2",
                "-p",
                "53",
                "dnssec-failed.org",
                "A",
            )
        ] = CommandResult(
            0,
            ";; ->>HEADER<<- opcode: QUERY, status: SERVFAIL, id: 1\n",
            "",
        )


def _base_mapping(
    *,
    resolver: str = "127.0.0.2",
    pihole_names: str = "pihole\n",
) -> dict[tuple[str, ...], CommandResult | None]:
    filters = _expected_pf_rules()
    mapping: dict[tuple[str, ...], CommandResult | None] = {
        ("route", "-n", "get", "default"): CommandResult(
            0, "destination: default\n  interface: en0\n", ""
        ),
        ("networksetup", "-listnetworkserviceorder"): CommandResult(
            0, "(1) Wi-Fi\n(Hardware Port: Wi-Fi, Device: en0)\n", ""
        ),
        ("networksetup", "-getdnsservers", "Wi-Fi"): CommandResult(0, f"{resolver}\n", ""),
        ("scutil", "--dns"): CommandResult(0, f"resolver #1\n  nameserver[0] : {resolver}\n", ""),
        ("dscacheutil", "-q", "host", "-a", "name", "example.com"): CommandResult(
            0, "name: example.com\nip_address: 93.184.216.34\n", ""
        ),
        ("id", "-u"): CommandResult(0, "501", ""),
        ("launchctl", "print", "gui/501/com.nextlevelapex.coredns"): CommandResult(
            0, "state = running\nprogram = /opt/homebrew/bin/coredns\n", ""
        ),
        ("launchctl", "print", "gui/501/com.local.doh"): CommandResult(
            0, "state = running\nprogram = /opt/homebrew/sbin/dnscrypt-proxy\n", ""
        ),
        ("launchctl", "print", f"system/{FRONTDOOR_LABEL}"): CommandResult(
            0,
            (
                f"state = running\npath = {FRONTDOOR_PLIST}\n"
                f"program = {FRONTDOOR_PROGRAM}\npid = 4242\n{FRONTDOOR_CONFIG}\n"
            ),
            "",
        ),
        ("launchctl", "print", f"system/{FRONTDOOR_ALIAS_LABEL}"): CommandResult(
            0,
            f"path = {FRONTDOOR_ALIAS_PLIST}\nprogram = /bin/sh\nlast exit code = 0\n",
            "",
        ),
        ("ps", "-p", "4242", "-o", "command="): CommandResult(
            0, f"{FRONTDOOR_PROGRAM} -conf {FRONTDOOR_CONFIG}", ""
        ),
        ("/usr/bin/stat", "-f", "%Su:%Sg:%Lp", FRONTDOOR_PROGRAM): CommandResult(
            0, "root:wheel:555", ""
        ),
        ("/usr/bin/shasum", "-a", "256", FRONTDOOR_PROGRAM): CommandResult(
            0, f"{FRONTDOOR_PROGRAM_SHA256}  {FRONTDOOR_PROGRAM}", ""
        ),
        ("/usr/bin/stat", "-f", "%Su:%Sg:%Lp", FRONTDOOR_CONFIG): CommandResult(
            0, "root:wheel:644", ""
        ),
        ("/usr/bin/shasum", "-a", "256", FRONTDOOR_CONFIG): CommandResult(
            0, f"{FRONTDOOR_CONFIG_SHA256}  {FRONTDOOR_CONFIG}", ""
        ),
        ("/usr/bin/stat", "-f", "%Su:%Sg:%Lp", FRONTDOOR_PLIST): CommandResult(
            0, "root:wheel:644", ""
        ),
        ("/usr/bin/shasum", "-a", "256", FRONTDOOR_PLIST): CommandResult(
            0, f"{FRONTDOOR_PLIST_SHA256}  {FRONTDOOR_PLIST}", ""
        ),
        ("/usr/bin/stat", "-f", "%Su:%Sg:%Lp", FRONTDOOR_ALIAS_PLIST): CommandResult(
            0, "root:wheel:644", ""
        ),
        ("/usr/bin/shasum", "-a", "256", FRONTDOOR_ALIAS_PLIST): CommandResult(
            0, f"{FRONTDOOR_ALIAS_PLIST_SHA256}  {FRONTDOOR_ALIAS_PLIST}", ""
        ),
        ("sudo", "-n", "/sbin/pfctl", "-s", "info"): CommandResult(0, "Status: Enabled\n", ""),
        ("sudo", "-n", "/sbin/pfctl", "-sr"): CommandResult(
            0,
            'anchor "com.nextlevelapex.dns" all\nanchor "com.apple/*" all\n',
            "",
        ),
        ("sudo", "-n", "/sbin/pfctl", "-a", PF_ANCHOR, "-sr"): CommandResult(
            0, "\n".join(filters), ""
        ),
        ("sudo", "-n", "/sbin/pfctl", "-a", PF_ANCHOR, "-sn"): CommandResult(0, "", ""),
        ("launchctl", "print", f"system/{PF_ANCHOR}-pf"): CommandResult(
            0,
            (
                f"state = running\npath = {PF_GUARD_PLIST}\n"
                f"program = {PF_GUARD_PROGRAM}\nrun interval = 10 seconds\n"
            ),
            "",
        ),
        ("launchctl", "print", f"system/{PF_ENABLE_LABEL}"): CommandResult(
            0,
            (
                f"last exit code = 0\npath = {PF_ENABLE_PLIST}\n"
                f"program = {PF_ENABLE_PROGRAM}\nrun interval = 10 seconds\n"
            ),
            "",
        ),
        ("sudo", "-n", "/bin/cat", PF_ENABLE_TOKEN): CommandResult(0, "987654321\n", ""),
        ("sudo", "-n", "/sbin/pfctl", "-s", "References"): CommandResult(
            0, "TOKENS:\n123 pfctl 987654321 0 days 00:00:05\n", ""
        ),
        ("/usr/bin/stat", "-f", "%Su:%Sg:%Lp", PF_ANCHOR_FILE): CommandResult(
            0, "root:wheel:644", ""
        ),
        ("/usr/bin/shasum", "-a", "256", PF_ANCHOR_FILE): CommandResult(
            0, f"{PF_ANCHOR_SHA256}  {PF_ANCHOR_FILE}", ""
        ),
        ("/usr/bin/stat", "-f", "%Su:%Sg:%Lp", PF_GUARD_PROGRAM): CommandResult(
            0, "root:wheel:755", ""
        ),
        ("/usr/bin/shasum", "-a", "256", PF_GUARD_PROGRAM): CommandResult(
            0, f"{PF_GUARD_PROGRAM_SHA256}  {PF_GUARD_PROGRAM}", ""
        ),
        ("/usr/bin/stat", "-f", "%Su:%Sg:%Lp", PF_GUARD_PLIST): CommandResult(
            0, "root:wheel:644", ""
        ),
        ("/usr/bin/shasum", "-a", "256", PF_GUARD_PLIST): CommandResult(
            0, f"{PF_GUARD_PLIST_SHA256}  {PF_GUARD_PLIST}", ""
        ),
        ("/usr/bin/stat", "-f", "%Su:%Sg:%Lp", PF_ENABLE_PROGRAM): CommandResult(
            0, "root:wheel:755", ""
        ),
        ("/usr/bin/shasum", "-a", "256", PF_ENABLE_PROGRAM): CommandResult(
            0, f"{PF_ENABLE_PROGRAM_SHA256}  {PF_ENABLE_PROGRAM}", ""
        ),
        ("/usr/bin/stat", "-f", "%Su:%Sg:%Lp", PF_ENABLE_PLIST): CommandResult(
            0, "root:wheel:644", ""
        ),
        ("/usr/bin/shasum", "-a", "256", PF_ENABLE_PLIST): CommandResult(
            0, f"{PF_ENABLE_PLIST_SHA256}  {PF_ENABLE_PLIST}", ""
        ),
        ("/usr/bin/stat", "-f", "%Su:%Sg:%Lp", PF_ENABLE_TOKEN): CommandResult(
            0, "root:wheel:600", ""
        ),
        ("route", "-n", "get", "1.1.1.1"): CommandResult(
            0, "destination: 1.1.1.1\n  interface: en0\n", ""
        ),
        ("route", "-n", "get", "-inet6", "2606:4700:4700::1111"): CommandResult(
            1, "", "route: writing to routing socket: not in table"
        ),
        ("route", "-n", "get", "192.168.64.2"): CommandResult(
            0, "destination: 192.168.64.2\n  interface: bridge100\n", ""
        ),
        ("docker", "--context", "colima", "ps", "--format", "{{.Names}}"): CommandResult(
            0, pihole_names, ""
        ),
        (
            "docker",
            "--context",
            "colima",
            "exec",
            "pihole",
            "pihole-FTL",
            "--config",
            "dns.upstreams",
        ): CommandResult(0, "[ host.docker.internal#5053 ]\n", ""),
    }
    _add_listener(mapping, "15053")
    _add_listener(mapping, "5053")
    _add_listener(mapping, "53", address="192.168.64.2")
    _add_listener(mapping, "53", address="127.0.0.2")
    _add_blocked_dns(mapping, "1.1.1.1")
    return mapping


def test_pinned_frontdoor_hashes_match_repository_assets():
    root = Path(__file__).resolve().parents[2]
    expected = {
        root / "assets/coredns/Corefile-frontdoor": FRONTDOOR_CONFIG_SHA256,
        root
        / "assets/launch_daemons/com.nextlevelapex.coredns-frontdoor.plist": FRONTDOOR_PLIST_SHA256,
        root
        / "assets/launch_daemons/com.nextlevelapex.lo0-alias.plist": FRONTDOOR_ALIAS_PLIST_SHA256,
        root / "assets/pf/com.nextlevelapex.dns": PF_ANCHOR_SHA256,
        root / "assets/bin/dns-pf-ensure.sh": PF_GUARD_PROGRAM_SHA256,
        root / "assets/launch_daemons/com.nextlevelapex.dns-pf.plist": PF_GUARD_PLIST_SHA256,
        root / "assets/bin/dns-pf-enable.sh": PF_ENABLE_PROGRAM_SHA256,
        root
        / "assets/launch_daemons/com.nextlevelapex.dns-pf-enable.plist": PF_ENABLE_PLIST_SHA256,
    }

    for path, digest in expected.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


def test_collect_dns_summary_ok_case():
    summary = collect_dns_summary(_runner(_base_mapping()))

    assert summary.exit_code == 0
    assert summary.dns_mode == "local-private"
    assert summary.resolver == "127.0.0.2"
    assert summary.pihole == "reachable"
    assert summary.coredns == "ok"
    assert summary.dnscrypt_proxy == "ok"
    assert summary.root_dot == "standby"
    assert summary.plaintext_dns == "no"
    rendered = render_dns_summary(summary)
    assert rendered.startswith("DNS_MODE=local-private ")
    assert "COREDNS=ok DNSCRYPT_PROXY=ok ROOT_DOT=standby" in rendered
    assert "CLOUDFLARED" not in rendered


def test_collect_dns_summary_rejects_stale_child_nat_rules():
    mapping = _base_mapping()
    mapping[("sudo", "-n", "/sbin/pfctl", "-a", PF_ANCHOR, "-sn")] = CommandResult(
        0,
        "rdr pass on lo0 inet proto udp to 127.0.0.1 port = 53 -> 127.0.0.1 port 15053\n",
        "",
    )

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.plaintext_dns == "unproven"
    assert "pf-enforcement-unproven" in summary.notes


def test_collect_dns_summary_broken_when_dnscrypt_proxy_down_without_root_dot_proof():
    mapping = _base_mapping()
    _add_listener(mapping, "5053", healthy=False)

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.dnscrypt_proxy == "down"
    assert summary.root_dot == "unknown"
    assert "dnscrypt-proxy-down" in summary.notes
    assert "root-dot-fallback-unproven" in summary.notes


def test_collect_dns_summary_degraded_when_dnscrypt_is_down_and_root_dot_is_proven():
    mapping = _base_mapping()
    _add_listener(mapping, "5053", healthy=False)
    _add_frontdoor_ai_reachability(mapping)

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 1
    assert summary.dns_mode == "encrypted-fallback"
    assert summary.dnscrypt_proxy == "down"
    assert summary.root_dot == "ok"
    assert summary.plaintext_dns == "no"
    assert "dnscrypt-proxy-down" in summary.notes
    assert "root-dot-fallback-active" in summary.notes


def test_collect_dns_summary_rejects_root_dot_when_ai_https_behavior_is_not_proven():
    mapping = _base_mapping()
    _add_listener(mapping, "5053", healthy=False)
    _add_frontdoor_ai_reachability(mapping, http_status="000")

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.dns_mode == "unproven"
    assert summary.root_dot == "unknown"
    assert "root-dot-fallback-unproven" in summary.notes


def test_collect_dns_summary_rejects_root_dot_when_dnssec_behavior_is_not_proven():
    mapping = _base_mapping()
    _add_listener(mapping, "5053", healthy=False)
    _add_frontdoor_ai_reachability(mapping)
    mapping[
        (
            "dig",
            "+time=2",
            "+tries=1",
            "+noall",
            "+comments",
            "@127.0.0.2",
            "-p",
            "53",
            "dnssec-failed.org",
            "A",
        )
    ] = CommandResult(0, ";; status: NOERROR,\n", "")

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.dns_mode == "unproven"
    assert summary.root_dot == "down"
    assert "root-dot-fallback-unproven" in summary.notes


def test_collect_dns_summary_rejects_root_dot_when_pinned_frontdoor_config_drifts():
    mapping = _base_mapping()
    _add_listener(mapping, "5053", healthy=False)
    _add_frontdoor_ai_reachability(mapping)
    mapping[("/usr/bin/shasum", "-a", "256", FRONTDOOR_CONFIG)] = CommandResult(
        0, f"{'0' * 64}  {FRONTDOOR_CONFIG}", ""
    )

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.dns_mode == "unproven"
    assert summary.root_dot == "down"
    assert "frontdoor-identity-unproven" in summary.notes


def test_collect_dns_summary_rejects_root_dot_when_pinned_pf_source_drifts():
    mapping = _base_mapping()
    _add_listener(mapping, "5053", healthy=False)
    _add_frontdoor_ai_reachability(mapping)
    mapping[("/usr/bin/shasum", "-a", "256", PF_ANCHOR_FILE)] = CommandResult(
        0, f"{'0' * 64}  {PF_ANCHOR_FILE}", ""
    )

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.dns_mode == "unproven"
    assert summary.root_dot == "down"
    assert summary.plaintext_dns == "unproven"
    assert "pf-enforcement-unproven" in summary.notes


def test_collect_dns_summary_broken_on_wrong_resolver_and_missing_pihole():
    mapping = _base_mapping(resolver="172.17.0.1", pihole_names="")

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.resolver == "172.17.0.1"
    assert summary.pihole == "missing"
    assert "resolver-not-exclusively-loopback" in summary.notes


def test_collect_dns_summary_never_claims_privacy_when_pf_is_unreadable():
    mapping = _base_mapping()
    mapping[("sudo", "-n", "/sbin/pfctl", "-s", "info")] = CommandResult(
        1, "", "sudo: a password is required"
    )

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.dns_mode == "unproven"
    assert summary.plaintext_dns == "unproven"
    assert "pf-enforcement-unproven" in summary.notes


def test_collect_dns_summary_requires_durable_pf_enable_reference():
    mapping = _base_mapping()
    mapping[("sudo", "-n", "/sbin/pfctl", "-s", "References")] = CommandResult(
        0,
        "No pf starter references held\n",
        "",
    )

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.dns_mode == "unproven"
    assert summary.plaintext_dns == "unproven"
    assert "pf-enforcement-unproven" in summary.notes


def test_collect_dns_summary_never_claims_privacy_when_live_main_anchor_is_detached():
    mapping = _base_mapping()
    mapping[("sudo", "-n", "/sbin/pfctl", "-sr")] = CommandResult(
        0, 'anchor "com.apple/*" all\n', ""
    )

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.dns_mode == "unproven"
    assert summary.plaintext_dns == "unproven"


def test_collect_dns_summary_requires_system_loopback_and_macos_api():
    mapping = _base_mapping()
    _add_listener(mapping, "53", healthy=False, address="127.0.0.2")

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.dns_mode == "unproven"
    assert "system-loopback-dns-unavailable" in summary.notes


def test_collect_dns_summary_catches_bridge_route_falling_to_en0_and_answering():
    mapping = _base_mapping()
    mapping[("route", "-n", "get", "192.168.64.2")] = CommandResult(
        0, "destination: 192.168.64.2\n  interface: en0\n", ""
    )
    _add_blocked_dns(mapping, "192.168.64.2")
    mapping[
        (
            "dig",
            "+time=1",
            "+tries=1",
            "@192.168.64.2",
            "example.com",
            "A",
        )
    ] = CommandResult(0, ";; ->>HEADER<<- opcode: QUERY, status: SERVFAIL, id: 1\n", "")

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 2
    assert summary.plaintext_dns == "unproven"
    assert "pf-enforcement-unproven" in summary.notes


def test_collect_dns_summary_reports_encrypted_fallback_when_pihole_is_missing():
    mapping = _base_mapping(pihole_names="")

    summary = collect_dns_summary(_runner(mapping))

    assert summary.exit_code == 1
    assert summary.dns_mode == "encrypted-fallback"
    assert summary.coredns == "ok"
    assert summary.dnscrypt_proxy == "ok"
    assert "encrypted-fallback-active" in summary.notes

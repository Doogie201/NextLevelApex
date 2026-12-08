from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeAlias

EXPECTED_RESOLVER = "127.0.0.2"
COREDNS_PORT = "15053"
DNSCRYPT_PROXY_PORT = "5053"
PF_ANCHOR = "com.nextlevelapex.dns"
PF_ANCHOR_FILE = "/etc/pf.anchors/com.nextlevelapex.dns"
PF_ANCHOR_SHA256 = "0cffd4b9cfcc695f6f2ed40b514268e41930d705ee1cf8448e3b8f46946fd260"
PF_GUARD_PROGRAM = "/Library/Application Support/NextLevelApex/bin/dns-pf-ensure.sh"
PF_GUARD_PROGRAM_SHA256 = "00bed6818ef8fb24fb40fb1b4f560be72b50bd51026d3ba5d9680d43448d8997"
PF_GUARD_PLIST = "/Library/LaunchDaemons/com.nextlevelapex.dns-pf.plist"
PF_GUARD_PLIST_SHA256 = "ab440eccc4ca21370b8d2ab9b68ccc95fdfb8e27a35e4feea6a9469556189057"
PF_ENABLE_LABEL = "com.nextlevelapex.dns-pf-enable"
PF_ENABLE_PROGRAM = "/Library/Application Support/NextLevelApex/bin/dns-pf-enable.sh"
PF_ENABLE_PROGRAM_SHA256 = "abc570fd567703c7ef3424f0f58a19d628f42aa6860a0b5a624f1afc511abb62"
PF_ENABLE_PLIST = "/Library/LaunchDaemons/com.nextlevelapex.dns-pf-enable.plist"
PF_ENABLE_PLIST_SHA256 = "a636ca5c906ead126d470f099345fe86f7f80e2acf78aae755f2162516aa5d77"
PF_ENABLE_TOKEN = "/var/run/com.nextlevelapex.dns-pf.token"
FRONTDOOR_LABEL = "com.nextlevelapex.coredns-frontdoor"
FRONTDOOR_PROGRAM = "/Library/Application Support/NextLevelApex/coredns-frontdoor/coredns"
FRONTDOOR_CONFIG = "/Library/Application Support/NextLevelApex/coredns-frontdoor/Corefile"
FRONTDOOR_PLIST = "/Library/LaunchDaemons/com.nextlevelapex.coredns-frontdoor.plist"
FRONTDOOR_ALIAS_LABEL = "com.nextlevelapex.lo0-alias"
FRONTDOOR_ALIAS_PLIST = "/Library/LaunchDaemons/com.nextlevelapex.lo0-alias.plist"
FRONTDOOR_PROGRAM_SHA256 = "b7ac3ea69f86bb837d3892ec9574aae47b0766cc139042a66d0a84dde4565d7e"
FRONTDOOR_CONFIG_SHA256 = "3dafa298f24e6aa97d11e4970b92b3bd188bede11c371e3e035ebeed3989be98"
FRONTDOOR_PLIST_SHA256 = "9f5e70889c963c0a7feb91c305bb7a3dcca77b55a3c3f81bb3ae35b2018086ad"
FRONTDOOR_ALIAS_PLIST_SHA256 = "dc0d9a143cda606944f2417a5bb1483410b3979ebd6e80bcd81d0d18ac88f65e"
PIHOLE_BRIDGE_ADDRESS = "192.168.64.2"
PLAINTEXT_IPV4_PROBE = "1.1.1.1"
PLAINTEXT_IPV6_PROBE = "2606:4700:4700::1111"
COREDNS_PROGRAM = "/opt/homebrew/bin/coredns"
DNSCRYPT_PROXY_PROGRAM = "/opt/homebrew/sbin/dnscrypt-proxy"
PLAINTEXT_RESOLVERS = (
    "8.8.8.8",
    "8.8.4.4",
    "1.1.1.1",
    "1.0.0.1",
    "9.9.9.9",
    "208.67.222.222",
    "208.67.220.220",
)


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class DiagnoseSummary:
    dns_mode: str
    resolver: str
    pihole: str
    pihole_upstream: str
    coredns: str
    dnscrypt_proxy: str
    root_dot: str
    plaintext_dns: str
    notes: str
    exit_code: int


Runner: TypeAlias = Callable[[list[str], int], CommandResult | None]


def _run_command(cmd: list[str], timeout: int = 2) -> CommandResult | None:
    if cmd and cmd[0] == "dig":
        cmd = ["/usr/bin/dig", *cmd[1:]]
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return CommandResult(cp.returncode, (cp.stdout or "").strip(), (cp.stderr or "").strip())


def _first_ip(text: str) -> str:
    match = re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text)
    return match.group(0) if match else "unknown"


def _parse_default_nameservers_from_scutil(scutil_output: str) -> list[str]:
    nameservers: list[str] = []
    in_default = False
    for line in scutil_output.splitlines():
        if re.match(r"^resolver #1\s*$", line.strip()):
            in_default = True
            continue
        if in_default and re.match(r"^resolver #\d+\s*$", line.strip()):
            break
        if not in_default:
            continue
        match = re.search(r"nameserver\[\d+\]\s*:\s*([0-9A-Fa-f:.]+)", line)
        if match:
            nameservers.append(match.group(1))
    return nameservers


def _active_network_service(run: Runner) -> tuple[str, str]:
    route = run(["route", "-n", "get", "default"], 2)
    if route is None or route.returncode != 0:
        return "unknown", "unknown"
    interface_match = re.search(r"^\s*interface:\s*(\S+)", route.stdout, re.MULTILINE)
    if interface_match is None:
        return "unknown", "unknown"
    interface = interface_match.group(1)
    if interface.startswith("utun"):
        return "vpn", interface

    order = run(["networksetup", "-listnetworkserviceorder"], 2)
    if order is None or order.returncode != 0:
        return "unknown", interface
    service = ""
    for line in order.stdout.splitlines():
        service_match = re.match(r"^\((?:\*|\d+)\)\s+(.+)$", line)
        if service_match:
            service = service_match.group(1).strip()
            continue
        device_match = re.search(r"Device:\s*([^)]+)\)", line)
        if service and device_match and device_match.group(1).strip() == interface:
            return service, interface
    return "unknown", interface


def _normalize_upstreams(raw: str) -> str:
    parts = re.findall(r"[A-Za-z0-9_.:-]+(?:#[0-9]+)?", raw)
    return ",".join(parts) if parts else "unknown"


def _is_plaintext_upstream(upstream_value: str) -> bool | None:
    if upstream_value == "unknown":
        return None
    items = [x.strip().lower() for x in upstream_value.split(",") if x.strip()]
    if not items:
        return None
    for item in items:
        for resolver in PLAINTEXT_RESOLVERS:
            if item == resolver or item.startswith((f"{resolver}:53", f"{resolver}#53")):
                return True
    return False


def _probe_dns_listener(run: Runner, port: str, *, address: str = "127.0.0.1") -> str:
    for tcp in (False, True):
        command = ["dig"]
        if tcp:
            command.append("+tcp")
        command.extend(
            [
                "+time=1",
                "+tries=1",
                "+short",
                f"@{address}",
                "-p",
                port,
                "example.com",
            ]
        )
        result = run(command, 2)
        if result is None:
            return "unknown"
        if result.returncode != 0 or not result.stdout:
            return "down"
    return "ok"


def _loaded_agent_matches(run: Runner, label: str, program: str) -> bool | None:
    uid = run(["id", "-u"], 2)
    if uid is None or uid.returncode != 0 or not uid.stdout.isdigit():
        return None
    agent = run(["launchctl", "print", f"gui/{uid.stdout}/{label}"], 2)
    if agent is None:
        return None
    if agent.returncode != 0:
        return False
    return "state = running" in agent.stdout and f"program = {program}" in agent.stdout


def _root_file_is_exact(run: Runner, path: str, mode: str, sha256: str) -> bool | None:
    stat = run(["/usr/bin/stat", "-f", "%Su:%Sg:%Lp", path], 2)
    digest = run(["/usr/bin/shasum", "-a", "256", path], 2)
    if stat is None or digest is None:
        return None
    if stat.returncode != 0 or digest.returncode != 0:
        return False
    observed_digest = digest.stdout.split(maxsplit=1)[0] if digest.stdout else ""
    return stat.stdout == f"root:wheel:{mode}" and observed_digest == sha256


def _root_file_metadata_is_exact(run: Runner, path: str, mode: str) -> bool | None:
    stat = run(["/usr/bin/stat", "-f", "%Su:%Sg:%Lp", path], 2)
    if stat is None:
        return None
    return stat.returncode == 0 and stat.stdout == f"root:wheel:{mode}"


def _loaded_frontdoor_matches(run: Runner) -> bool | None:
    daemon = run(["launchctl", "print", f"system/{FRONTDOOR_LABEL}"], 2)
    alias = run(["launchctl", "print", f"system/{FRONTDOOR_ALIAS_LABEL}"], 2)
    if daemon is None or alias is None:
        return None
    if daemon.returncode != 0 or alias.returncode != 0:
        return False

    static_checks = (
        _root_file_is_exact(run, FRONTDOOR_PROGRAM, "555", FRONTDOOR_PROGRAM_SHA256),
        _root_file_is_exact(run, FRONTDOOR_CONFIG, "644", FRONTDOOR_CONFIG_SHA256),
        _root_file_is_exact(run, FRONTDOOR_PLIST, "644", FRONTDOOR_PLIST_SHA256),
        _root_file_is_exact(
            run,
            FRONTDOOR_ALIAS_PLIST,
            "644",
            FRONTDOOR_ALIAS_PLIST_SHA256,
        ),
    )
    if any(check is None for check in static_checks):
        return None
    if not all(static_checks):
        return False

    pid_match = re.search(r"^\s*pid = (\d+)\s*$", daemon.stdout, re.MULTILINE)
    if pid_match is None:
        return False
    process = run(["ps", "-p", pid_match.group(1), "-o", "command="], 2)
    if process is None:
        return None
    if process.returncode != 0:
        return False

    alias_healthy = "state = running" in alias.stdout or "last exit code = 0" in alias.stdout
    return bool(
        "state = running" in daemon.stdout
        and f"path = {FRONTDOOR_PLIST}" in daemon.stdout
        and f"program = {FRONTDOOR_PROGRAM}" in daemon.stdout
        and FRONTDOOR_CONFIG in daemon.stdout
        and process.stdout == f"{FRONTDOOR_PROGRAM} -conf {FRONTDOOR_CONFIG}"
        and f"path = {FRONTDOOR_ALIAS_PLIST}" in alias.stdout
        and "program = /bin/sh" in alias.stdout
        and alias_healthy
    )


def _first_public_ipv4(text: str) -> str | None:
    candidates: list[str] = re.findall(r"(?<![0-9.])\d{1,3}(?:\.\d{1,3}){3}(?![0-9.])", text)
    for candidate in candidates:
        octets = candidate.split(".")
        if any(int(octet) > 255 for octet in octets):
            continue
        first, second = (int(octets[0]), int(octets[1]))
        if (
            first in {0, 10, 127}
            or first >= 224
            or (first == 169 and second == 254)
            or (first == 172 and 16 <= second <= 31)
            or (first == 192 and second == 168)
        ):
            continue
        return candidate
    return None


def _ai_endpoint_via_frontdoor(run: Runner, host: str, endpoint: str) -> bool | None:
    resolved_ip: str | None = None
    for tcp in (False, True):
        command = ["dig"]
        if tcp:
            command.append("+tcp")
        command.extend(
            [
                "+time=2",
                "+tries=1",
                "+short",
                f"@{EXPECTED_RESOLVER}",
                "-p",
                "53",
                host,
                "A",
            ]
        )
        result = run(command, 3)
        if result is None:
            return None
        public_ip = _first_public_ipv4(result.stdout) if result.returncode == 0 else None
        if public_ip is None:
            return False
        if resolved_ip is None:
            resolved_ip = public_ip

    assert resolved_ip is not None
    https = run(
        [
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
            f"{host}:443:{resolved_ip}",
            "--write-out",
            "%{http_code}",
            f"https://{host}{endpoint}",
        ],
        11,
    )
    if https is None:
        return None
    return https.returncode == 0 and https.stdout in {"401", "403"}


def _probe_frontdoor_ai_reachability(run: Runner) -> bool | None:
    unknown = False
    for host, endpoint in (
        ("api.openai.com", "/v1/models"),
        ("api.anthropic.com", "/v1/models"),
    ):
        result = _ai_endpoint_via_frontdoor(run, host, endpoint)
        if result is True:
            return True
        unknown = unknown or result is None
    return None if unknown else False


def _probe_frontdoor_dnssec_validation(run: Runner) -> bool | None:
    for tcp in (False, True):
        command = ["dig"]
        if tcp:
            command.append("+tcp")
        command.extend(
            [
                "+time=2",
                "+tries=1",
                "+noall",
                "+comments",
                f"@{EXPECTED_RESOLVER}",
                "-p",
                "53",
                "dnssec-failed.org",
                "A",
            ]
        )
        result = run(command, 3)
        if result is None:
            return None
        if result.returncode != 0 or not re.search(r"\bstatus:\s+SERVFAIL,", result.stdout):
            return False
    return True


def _expected_pf_rules() -> list[str]:
    # Generated from assets/pf/com.nextlevelapex.dns; do not edit.
    return [
        "pass quick on lo0 inet proto tcp from any to 127.0.0.2 port = 53 no state",
        "pass quick on lo0 inet proto udp from any to 127.0.0.2 port = 53 no state",
        "pass quick on lo0 inet proto tcp from any to 127.0.0.1 port = 15053 no state",
        "pass quick on lo0 inet proto udp from any to 127.0.0.1 port = 15053 no state",
        "pass quick on lo0 inet proto tcp from any to 127.0.0.1 port = 5053 no state",
        "pass quick on lo0 inet proto udp from any to 127.0.0.1 port = 5053 no state",
        "pass out quick on bridge100 inet proto tcp from any to 192.168.64.2 port = 53 no state",
        "pass out quick on bridge100 inet proto udp from any to 192.168.64.2 port = 53 no state",
        "block return out quick on ! lo0 inet proto tcp from any to any port = 53",
        "block return out quick on ! lo0 inet proto udp from any to any port = 53",
        "block return out quick on ! lo0 inet6 proto tcp from any to any port = 53",
        "block return out quick on ! lo0 inet6 proto udp from any to any port = 53",
    ]


def _pf_filter_matches(observed: list[str], expected: list[str]) -> bool:
    # pfctl can reorder disjoint rules during optimization. Require the exact
    # rules with no duplicates, and retain exception-before-block precedence.
    pass_count = sum(line.startswith("pass ") for line in expected)
    return (
        len(observed) == len(expected)
        and all(line.startswith("pass ") for line in observed[:pass_count])
        and all(line.startswith("block ") for line in observed[pass_count:])
        and sorted(observed) == sorted(expected)
    )


def _route_interface_for(run: Runner, target: str, *, ipv6: bool = False) -> str | None:
    command = ["route", "-n", "get"]
    if ipv6:
        command.append("-inet6")
    command.append(target)
    result = run(command, 2)
    if result is None or result.returncode != 0:
        return None
    match = re.search(r"^\s*interface:\s*(\S+)", result.stdout, re.MULTILINE)
    return match.group(1) if match else None


def _direct_dns_blocked(run: Runner, target: str) -> bool:
    for tcp in (False, True):
        command = ["dig"]
        if tcp:
            command.append("+tcp")
        command.extend(["+time=1", "+tries=1", f"@{target}", "example.com", "A"])
        result = run(command, 2)
        if result is None or result.returncode in {-1, 0}:
            return False
        if re.search(r"\bstatus:\s+[A-Z0-9]+,", result.stdout):
            return False
    return True


def _live_main_anchor_precedes_apple(
    output: str,
    *,
    directive: str,
) -> bool:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    custom = re.compile(rf'^{re.escape(directive)} "{re.escape(PF_ANCHOR)}"(?: all)?$')
    apple = re.compile(rf'^{re.escape(directive)} "com\.apple/\*"(?: all)?$')
    custom_positions = [index for index, line in enumerate(lines) if custom.fullmatch(line)]
    apple_positions = [index for index, line in enumerate(lines) if apple.fullmatch(line)]
    return bool(
        len(custom_positions) == 1 and apple_positions and custom_positions[0] < apple_positions[0]
    )


def _pf_reference_contains_token(reference_output: str, token: str) -> bool:
    if not token.isdecimal():
        return False
    return any(
        fields[0].isdecimal() and token in fields[1:]
        for line in reference_output.splitlines()
        if (fields := line.split())
    )


def _route_aware_plaintext_policy_proven(run: Runner) -> bool:
    ipv4_interface = _route_interface_for(run, PLAINTEXT_IPV4_PROBE)
    if not ipv4_interface or ipv4_interface == "lo0":
        return False
    if not _direct_dns_blocked(run, PLAINTEXT_IPV4_PROBE):
        return False

    ipv6_route = run(["route", "-n", "get", "-inet6", PLAINTEXT_IPV6_PROBE], 2)
    if ipv6_route is not None and ipv6_route.returncode == 0:
        ipv6_interface_match = re.search(
            r"^\s*interface:\s*(\S+)",
            ipv6_route.stdout,
            re.MULTILINE,
        )
        if (
            ipv6_interface_match is None
            or ipv6_interface_match.group(1) == "lo0"
            or not _direct_dns_blocked(run, PLAINTEXT_IPV6_PROBE)
        ):
            return False

    bridge_interface = _route_interface_for(run, PIHOLE_BRIDGE_ADDRESS)
    if not bridge_interface:
        return False
    return bridge_interface == "bridge100" or (
        bridge_interface != "lo0" and _direct_dns_blocked(run, PIHOLE_BRIDGE_ADDRESS)
    )


def _probe_pf_policy(run: Runner) -> tuple[str, str]:
    commands = {
        "info": ["sudo", "-n", "/sbin/pfctl", "-s", "info"],
        "main_filter": ["sudo", "-n", "/sbin/pfctl", "-sr"],
        "filter": ["sudo", "-n", "/sbin/pfctl", "-a", PF_ANCHOR, "-sr"],
        "nat": ["sudo", "-n", "/sbin/pfctl", "-a", PF_ANCHOR, "-sn"],
        "guard": ["launchctl", "print", f"system/{PF_ANCHOR}-pf"],
        "enable_owner": ["launchctl", "print", f"system/{PF_ENABLE_LABEL}"],
        "enable_token": ["sudo", "-n", "/bin/cat", PF_ENABLE_TOKEN],
        "references": ["sudo", "-n", "/sbin/pfctl", "-s", "References"],
    }
    results = {name: run(command, 2) for name, command in commands.items()}
    if any(result is None for result in results.values()):
        return "unproven", "unknown"
    if any(result.returncode != 0 for result in results.values() if result is not None):
        return "unproven", "static"

    static_checks = (
        _root_file_is_exact(run, PF_ANCHOR_FILE, "644", PF_ANCHOR_SHA256),
        _root_file_is_exact(run, PF_GUARD_PROGRAM, "755", PF_GUARD_PROGRAM_SHA256),
        _root_file_is_exact(run, PF_GUARD_PLIST, "644", PF_GUARD_PLIST_SHA256),
        _root_file_is_exact(run, PF_ENABLE_PROGRAM, "755", PF_ENABLE_PROGRAM_SHA256),
        _root_file_is_exact(run, PF_ENABLE_PLIST, "644", PF_ENABLE_PLIST_SHA256),
        _root_file_metadata_is_exact(run, PF_ENABLE_TOKEN, "600"),
    )
    if any(check is None for check in static_checks) or not all(static_checks):
        return "unproven", "static"

    expected_filter = _expected_pf_rules()
    observed_filter = [
        line.strip()
        for line in results["filter"].stdout.splitlines()  # type: ignore[union-attr]
        if line.strip()
    ]
    guard = results["guard"].stdout  # type: ignore[union-attr]
    enable_owner = results["enable_owner"].stdout  # type: ignore[union-attr]
    enable_token = results["enable_token"].stdout.strip()  # type: ignore[union-attr]
    proven = (
        re.search(r"^Status:\s+Enabled", results["info"].stdout, re.MULTILINE)  # type: ignore[union-attr]
        is not None
        and _pf_filter_matches(observed_filter, expected_filter)
        and not results["nat"].stdout.strip()  # type: ignore[union-attr]
        and _live_main_anchor_precedes_apple(
            results["main_filter"].stdout,  # type: ignore[union-attr]
            directive="anchor",
        )
        and f"program = {PF_GUARD_PROGRAM}" in guard
        and f"path = {PF_GUARD_PLIST}" in guard
        and "run interval = 10 seconds" in guard
        and ("state = running" in guard or "last exit code = 0" in guard)
        and f"program = {PF_ENABLE_PROGRAM}" in enable_owner
        and f"path = {PF_ENABLE_PLIST}" in enable_owner
        and "run interval = 10 seconds" in enable_owner
        and ("state = running" in enable_owner or "last exit code = 0" in enable_owner)
        and _pf_reference_contains_token(
            results["references"].stdout,  # type: ignore[union-attr]
            enable_token,
        )
        and _route_aware_plaintext_policy_proven(run)
    )
    return ("no" if proven else "unproven"), "static"


def collect_dns_summary(runner: Runner | None = None) -> DiagnoseSummary:
    run = _run_command if runner is None else runner

    notes: list[str] = []

    active_service, route_interface = _active_network_service(run)
    ns_res = (
        run(["networksetup", "-getdnsservers", active_service], 2)
        if active_service not in {"unknown", "vpn"}
        else None
    )
    ns_out = ns_res.stdout if ns_res and ns_res.returncode == 0 else ""
    configured_resolvers = re.findall(r"^[0-9A-Fa-f:.]+$", ns_out, re.MULTILINE)
    resolver = _first_ip(ns_out)

    sc_res = run(["scutil", "--dns"], 2)
    sc_out = sc_res.stdout if sc_res and sc_res.returncode == 0 else ""
    sc_nameservers = _parse_default_nameservers_from_scutil(sc_out)
    if resolver == "unknown" and sc_nameservers:
        resolver = sc_nameservers[0]

    exclusive_resolver = configured_resolvers == [EXPECTED_RESOLVER] and sc_nameservers == [
        EXPECTED_RESOLVER
    ]
    vpn_authoritative = (
        active_service == "vpn" and route_interface.startswith("utun") and route_interface in sc_out
    )

    coredns_listener = _probe_dns_listener(run, COREDNS_PORT)
    dnscrypt_listener = _probe_dns_listener(run, DNSCRYPT_PROXY_PORT)
    system_listener = _probe_dns_listener(run, "53", address=EXPECTED_RESOLVER)
    frontdoor_identity = _loaded_frontdoor_matches(run)
    system_api_result = run(["dscacheutil", "-q", "host", "-a", "name", "example.com"], 2)
    system_api_ok = bool(
        system_api_result is not None
        and system_api_result.returncode == 0
        and re.search(r"^\s*ip_address:\s+\S+", system_api_result.stdout, re.MULTILINE)
    )
    system_endpoint_ok = system_listener == "ok" and system_api_ok and frontdoor_identity is True
    if not system_endpoint_ok:
        notes.append("system-loopback-dns-unavailable")
    if frontdoor_identity is not True:
        notes.append("frontdoor-identity-unproven")
    coredns_identity = _loaded_agent_matches(run, "com.nextlevelapex.coredns", COREDNS_PROGRAM)
    dnscrypt_identity = _loaded_agent_matches(run, "com.local.doh", DNSCRYPT_PROXY_PROGRAM)
    coredns = (
        "ok"
        if coredns_listener == "ok" and coredns_identity is True
        else "unknown" if coredns_listener == "unknown" or coredns_identity is None else "down"
    )
    dnscrypt_proxy = (
        "ok"
        if dnscrypt_listener == "ok" and dnscrypt_identity is True
        else "unknown" if dnscrypt_listener == "unknown" or dnscrypt_identity is None else "down"
    )
    if coredns == "unknown" or dnscrypt_proxy == "unknown":
        notes.append("endpoint-identity-unproven")
    if coredns == "down":
        notes.append("coredns-down")
    if dnscrypt_proxy == "down":
        notes.append("dnscrypt-proxy-down")

    plaintext_dns, pf_mode = _probe_pf_policy(run)
    if plaintext_dns != "no":
        notes.append("pf-enforcement-unproven")

    root_dot = (
        "standby"
        if frontdoor_identity is True and system_endpoint_ok
        else "unknown" if frontdoor_identity is None else "down"
    )
    if dnscrypt_listener == "down":
        root_dot_prerequisites = (
            exclusive_resolver
            and system_endpoint_ok
            and frontdoor_identity is True
            and plaintext_dns == "no"
            and pf_mode == "static"
        )
        frontdoor_ai = _probe_frontdoor_ai_reachability(run) if root_dot_prerequisites else False
        frontdoor_dnssec = (
            _probe_frontdoor_dnssec_validation(run) if root_dot_prerequisites else False
        )
        if root_dot_prerequisites and frontdoor_ai is True and frontdoor_dnssec is True:
            root_dot = "ok"
            notes.append("root-dot-fallback-active")
        else:
            root_dot = "unknown" if frontdoor_ai is None or frontdoor_dnssec is None else "down"
            notes.append("root-dot-fallback-unproven")

    ps_res = run(["docker", "--context", "colima", "ps", "--format", "{{.Names}}"], 2)
    if ps_res is None or ps_res.returncode != 0:
        pihole = "unknown"
        pihole_upstream = "unknown"
        notes.append("docker-unavailable")
    else:
        running_names = {ln.strip() for ln in ps_res.stdout.splitlines() if ln.strip()}
        if "pihole" in running_names:
            pihole_listener = _probe_dns_listener(run, "53", address="192.168.64.2")
            pihole = "reachable" if pihole_listener == "ok" else "unavailable"
            up_res = run(
                [
                    "docker",
                    "--context",
                    "colima",
                    "exec",
                    "pihole",
                    "pihole-FTL",
                    "--config",
                    "dns.upstreams",
                ],
                2,
            )
            if up_res is None or up_res.returncode != 0:
                pihole_upstream = "unknown"
                notes.append("upstream-unknown")
            else:
                pihole_upstream = _normalize_upstreams(up_res.stdout)
                plain = _is_plaintext_upstream(pihole_upstream)
                if plain:
                    notes.append("plaintext-upstream")
        else:
            pihole = "missing"
            pihole_upstream = "unknown"

    broken = False
    degraded = False

    if vpn_authoritative:
        dns_mode = "vpn-authoritative"
        degraded = True
        notes.append("vpn-path-not-proven-by-local-dns-audit")
    elif (
        exclusive_resolver
        and system_endpoint_ok
        and plaintext_dns == "no"
        and dnscrypt_proxy == "ok"
        and coredns == "ok"
    ):
        if pihole == "reachable" and pihole_upstream == "host.docker.internal#5053":
            dns_mode = "local-private"
        else:
            dns_mode = "encrypted-fallback"
            degraded = True
            notes.extend(("pihole-filtering-unavailable", "encrypted-fallback-active"))
    elif (
        exclusive_resolver
        and system_endpoint_ok
        and plaintext_dns == "no"
        and dnscrypt_proxy == "ok"
        and pf_mode == "static"
    ):
        dns_mode = "encrypted-fallback"
        degraded = True
        notes.extend(("coredns-unavailable", "encrypted-fallback-active"))
    elif (
        exclusive_resolver
        and system_endpoint_ok
        and plaintext_dns == "no"
        and root_dot == "ok"
        and pf_mode == "static"
    ):
        dns_mode = "encrypted-fallback"
        degraded = True
        notes.extend(("user-dns-plane-degraded", "encrypted-fallback-active"))
    else:
        dns_mode = "unproven"
        broken = True
        if not exclusive_resolver:
            notes.append("resolver-not-exclusively-loopback")
        if plaintext_dns != "no":
            notes.append("plaintext-dns-block-not-proven")
        if dnscrypt_proxy != "ok" and root_dot != "ok":
            notes.append("encrypted-endpoint-not-proven")

    if "plaintext-upstream" in notes:
        broken = True
    if pihole in {"unknown", "missing", "unavailable"} and dns_mode == "local-private":
        broken = True
        notes.append("pihole-not-ready")

    exit_code = 2 if broken else 1 if degraded else 0
    notes_text = ";".join(dict.fromkeys(notes)) if notes else "ok"

    return DiagnoseSummary(
        dns_mode=dns_mode,
        resolver=resolver,
        pihole=pihole,
        pihole_upstream=pihole_upstream,
        coredns=coredns,
        dnscrypt_proxy=dnscrypt_proxy,
        root_dot=root_dot,
        plaintext_dns=plaintext_dns,
        notes=notes_text,
        exit_code=exit_code,
    )


def render_dns_summary(summary: DiagnoseSummary) -> str:
    return (
        f"DNS_MODE={summary.dns_mode} "
        f"RESOLVER={summary.resolver} "
        f"PIHOLE={summary.pihole} "
        f"PIHOLE_UPSTREAM={summary.pihole_upstream} "
        f"COREDNS={summary.coredns} "
        f"DNSCRYPT_PROXY={summary.dnscrypt_proxy} "
        f"ROOT_DOT={summary.root_dot} "
        f"PLAINTEXT_DNS={summary.plaintext_dns} "
        f'NOTES="{summary.notes}"'
    )

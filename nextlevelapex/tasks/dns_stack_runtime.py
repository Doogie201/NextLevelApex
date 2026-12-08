from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import plistlib
import re
import secrets
import shutil
import stat
import subprocess
import tempfile
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jinja2 import Environment, Template

from nextlevelapex.core.task import Severity

EXPECTED_RESOLVER_IP = "192.168.64.2"
SYSTEM_RESOLVER_IP = "127.0.0.2"
PIHOLE_CONTAINER = "pihole"
PIHOLE_DOCKER_CONTEXT = "colima"
PIHOLE_DATA = "pihole_data"
DNSMASQ_DATA = "pihole_dnsmasq_data"
PIHOLE_IMAGE = (
    "pihole/pihole@sha256:ee348529cea9601df86ad94d62a39cad26117e1eac9e82d8876aa0ec7fe1ba27"
)
PIHOLE_UPSTREAM = "host.docker.internal#5053"
# Lima user-v2's Mac-host endpoint.  Persist this mapping in the container
# specification: FTL must not need DNS to resolve its own upstream at startup.
# This is deliberately not Docker's host-gateway, which points at the Linux VM.
PIHOLE_HOST_MAPPING = "host.docker.internal:192.168.5.2"
PIHOLE_WEB_PORT = 8080
PIHOLE_LOOPBACK_IP = "127.0.0.1"
PIHOLE_LOOPBACK_PORT = 53053
PIHOLE_ROLLBACK_CONTAINER = "pihole-nextlevelapex-rollback"
DNSCRYPT_PROXY_REQUIRED_VERSION = "2.1.16"
DNSCRYPT_PROXY_REQUIRED_SHA256 = "7450bd312c579070c50c6a4e599b9d6fbda8121865f8bfd2376ca1cb2c895cd4"
DNSCRYPT_PROXY_ADDRESS = "127.0.0.1"
DNSCRYPT_PROXY_PORT = 5053
DNSCRYPT_PROXY_PREFERRED_BIN = Path("/opt/homebrew/sbin/dnscrypt-proxy")
COREDNS_REQUIRED_VERSION = "1.14.6"
COREDNS_REQUIRED_SHA256 = "b7ac3ea69f86bb837d3892ec9574aae47b0766cc139042a66d0a84dde4565d7e"
COREDNS_ADDRESS = "127.0.0.1"
COREDNS_PORT = 15053
COREDNS_PREFERRED_BIN = Path("/opt/homebrew/bin/coredns")
LEGACY_CONTAINERS = ("cloudflared", "unbound")
LEGACY_CONTAINER_IMAGES = {
    "cloudflared": {"cloudflared:with-dig"},
    "unbound": {"apexkit-unbound:latest"},
}
PASSWORD_PATH = Path.home() / ".config" / "nextlevelapex" / "pihole_admin_password"
MANAGED_HOME = Path.home()
LAUNCH_AGENT_LABEL = "com.local.doh"
LAUNCH_AGENT_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist"
LAUNCH_AGENT_BACKUP_PATH = (
    Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist.bak"
)
LAUNCH_AGENT_LOG = Path.home() / "Library" / "Logs" / "com.local.doh.log"
DNSCRYPT_PROXY_LOG = Path.home() / "Library" / "Logs" / "NextLevelApex" / "dnscrypt-proxy.log"
DNSCRYPT_PROXY_CONFIG_PATH = (
    Path.home()
    / "Library"
    / "Application Support"
    / "NextLevelApex"
    / "dnscrypt-proxy"
    / "dnscrypt-proxy.toml"
)
COREDNS_LABEL = "com.nextlevelapex.coredns"
PROVISIONAL_COREDNS_LABEL = "com.nextlevelapex.dns-front"
PF_ANCHOR_NAME = "com.nextlevelapex.dns"
PF_ANCHOR_PATH = Path(f"/etc/pf.anchors/{PF_ANCHOR_NAME}")
PF_MAIN_CONFIG_PATH = Path("/etc/pf.conf")
PF_GUARD_LABEL = f"{PF_ANCHOR_NAME}-pf"
PF_GUARD_SCRIPT_PATH = Path("/Library/Application Support/NextLevelApex/bin/dns-pf-ensure.sh")
PF_GUARD_PLIST_PATH = Path(f"/Library/LaunchDaemons/{PF_GUARD_LABEL}.plist")
PF_ENABLE_LABEL = f"{PF_ANCHOR_NAME}-pf-enable"
PF_ENABLE_SCRIPT_PATH = Path("/Library/Application Support/NextLevelApex/bin/dns-pf-enable.sh")
PF_ENABLE_PLIST_PATH = Path(f"/Library/LaunchDaemons/{PF_ENABLE_LABEL}.plist")
PF_ENABLE_TOKEN_PATH = Path("/var/run/com.nextlevelapex.dns-pf.token")
FRONTDOOR_LABEL = "com.nextlevelapex.coredns-frontdoor"
FRONTDOOR_ALIAS_LABEL = "com.nextlevelapex.lo0-alias"
FRONTDOOR_ROOT = Path("/Library/Application Support/NextLevelApex/coredns-frontdoor")
FRONTDOOR_BINARY_PATH = FRONTDOOR_ROOT / "coredns"
FRONTDOOR_CONFIG_PATH = FRONTDOOR_ROOT / "Corefile"
FRONTDOOR_PLIST_PATH = Path(f"/Library/LaunchDaemons/{FRONTDOOR_LABEL}.plist")
FRONTDOOR_ALIAS_PLIST_PATH = Path(f"/Library/LaunchDaemons/{FRONTDOOR_ALIAS_LABEL}.plist")
DNS_CUTOVER_SENTINEL = (
    Path.home() / "Library" / "Application Support" / "NextLevelApex" / ".dns-cutover-in-progress"
)
DNS_CUTOVER_MAX_LEASE_SECONDS = 7200
DNS_CUTOVER_OWNER_ENV = "NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID"
DNS_CUTOVER_TOKEN_ENV = "NEXTLEVELAPEX_DNS_CUTOVER_TOKEN"
PLAINTEXT_DNS_IPV4_PROBE = "1.1.1.1"
PLAINTEXT_DNS_IPV6_PROBE = "2606:4700:4700::1111"
PF_GUARD_INSTALL_REQUIREMENT = (
    "Install the root-owned NextLevelApex 127.0.0.2 CoreDNS front door and static "
    "PF guard before changing macOS DNS: "
    "install assets/coredns/Corefile-frontdoor and its pinned CoreDNS binary under "
    "/Library/Application Support/NextLevelApex/coredns-frontdoor, install and load "
    "assets/launch_daemons/com.nextlevelapex.coredns-frontdoor.plist and "
    "com.nextlevelapex.lo0-alias.plist, then "
    "install root-owned assets/pf/com.nextlevelapex.dns at "
    "/etc/pf.anchors/com.nextlevelapex.dns with its required /etc/pf.conf anchor "
    "attachments, install assets/bin/dns-pf-ensure.sh at "
    "/Library/Application Support/NextLevelApex/bin/dns-pf-ensure.sh, install "
    "assets/launch_daemons/com.nextlevelapex.dns-pf.plist at "
    "/Library/LaunchDaemons/com.nextlevelapex.dns-pf.plist, install the separate "
    "assets/bin/dns-pf-enable.sh and com.nextlevelapex.dns-pf-enable.plist root "
    "enable-token owner, and load both PF jobs. UDP and TCP queries to "
    "127.0.0.2:53 must then succeed."
)
COREDNS_LAUNCH_AGENT_PATH = Path.home() / "Library" / "LaunchAgents" / f"{COREDNS_LABEL}.plist"
PROVISIONAL_COREDNS_LAUNCH_AGENT_PATH = (
    Path.home() / "Library" / "LaunchAgents" / f"{PROVISIONAL_COREDNS_LABEL}.plist"
)
COREDNS_LOG = Path.home() / "Library" / "Logs" / "NextLevelApex" / "coredns.log"
COREDNS_CONFIG_PATH = (
    Path.home() / "Library" / "Application Support" / "NextLevelApex" / "coredns" / "Corefile"
)
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
LAUNCH_AGENT_TEMPLATE = PROJECT_ROOT / "assets" / "launch_agents" / "com.local.doh.plist.j2"
DNSCRYPT_PROXY_CONFIG_TEMPLATE = (
    PROJECT_ROOT / "assets" / "dnscrypt-proxy" / "dnscrypt-proxy.toml.j2"
)
COREDNS_LAUNCH_AGENT_TEMPLATE = (
    PROJECT_ROOT / "assets" / "launch_agents" / "com.nextlevelapex.coredns.plist.j2"
)
COREDNS_CONFIG_TEMPLATE = PROJECT_ROOT / "assets" / "coredns" / "Corefile.j2"
FRONTDOOR_CONFIG_SOURCE = PROJECT_ROOT / "assets" / "coredns" / "Corefile-frontdoor"
FRONTDOOR_PLIST_SOURCE = PROJECT_ROOT / "assets" / "launch_daemons" / f"{FRONTDOOR_LABEL}.plist"
FRONTDOOR_ALIAS_PLIST_SOURCE = (
    PROJECT_ROOT / "assets" / "launch_daemons" / f"{FRONTDOOR_ALIAS_LABEL}.plist"
)
PF_ANCHOR_SOURCE = PROJECT_ROOT / "assets" / "pf" / PF_ANCHOR_NAME
PF_GUARD_SCRIPT_SOURCE = PROJECT_ROOT / "assets" / "bin" / "dns-pf-ensure.sh"
PF_GUARD_PLIST_SOURCE = PROJECT_ROOT / "assets" / "launch_daemons" / f"{PF_GUARD_LABEL}.plist"
PF_ENABLE_SCRIPT_SOURCE = PROJECT_ROOT / "assets" / "bin" / "dns-pf-enable.sh"
PF_ENABLE_PLIST_SOURCE = PROJECT_ROOT / "assets" / "launch_daemons" / f"{PF_ENABLE_LABEL}.plist"
CHROMIUM_BROWSER_SUPPORT_DIRS = (
    ("Google Chrome", ("Library", "Application Support", "Google", "Chrome")),
    ("Microsoft Edge", ("Library", "Application Support", "Microsoft Edge")),
    ("Brave Browser", ("Library", "Application Support", "BraveSoftware", "Brave-Browser")),
)
FIREFOX_PROFILE_DIR = ("Library", "Application Support", "Firefox", "Profiles")


@dataclass(frozen=True)
class CommandOutcome:
    cmd: list[str]
    returncode: int
    stdout: str
    stderr: str

    @property
    def success(self) -> bool:
        return self.returncode == 0


@dataclass
class StepResult:
    success: bool
    changed: bool = False
    messages: list[tuple[Severity, str]] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class NetworkServiceDNSSnapshot:
    """Exact, safely replayable DNS state for one already-resolved service."""

    service: str
    servers: tuple[str, ...]

    @property
    def replay_args(self) -> list[str]:
        return list(self.servers) if self.servers else ["Empty"]


@dataclass(frozen=True)
class DNSSettings:
    enabled: bool
    resolver_ip: str
    system_resolver_ip: str
    set_system_dns: bool
    pihole_image: str
    pihole_upstream: str
    pihole_web_port: int
    password_env_var: str
    default_web_password: str
    dnscrypt_proxy_address: str
    dnscrypt_proxy_port: int
    dnscrypt_proxy_required_version: str
    dnscrypt_proxy_binary_path: Path
    dnscrypt_proxy_config_path: Path
    pihole_loopback_ip: str
    pihole_loopback_port: int
    coredns_address: str
    coredns_port: int
    coredns_required_version: str
    coredns_binary_path: Path
    coredns_config_path: Path


@dataclass
class DNSCryptProxyBinaryResult:
    success: bool
    changed: bool = False
    path: Path | None = None
    source: str | None = None
    brew_managed: bool = False
    messages: list[tuple[Severity, str]] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class CoreDNSBinaryResult:
    success: bool
    changed: bool = False
    path: Path | None = None
    source: str | None = None
    brew_managed: bool = False
    messages: list[tuple[Severity, str]] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)


def load_dns_settings(config: dict[str, Any]) -> tuple[DNSSettings, list[tuple[Severity, str]]]:
    networking = config.get("networking", {})
    pihole_cfg = networking.get("pihole", {})
    dnscrypt_cfg = networking.get("dnscrypt_proxy_host_agent", {})
    coredns_cfg = networking.get("coredns_host_agent", {})
    messages: list[tuple[Severity, str]] = []

    doh_method = networking.get("doh_method", "host_dnscrypt_proxy")
    if doh_method != "host_dnscrypt_proxy":
        messages.append(
            (
                Severity.WARNING,
                f"networking.doh_method={doh_method} is not supported by the single-device DNS stack; enforcing host_dnscrypt_proxy.",
            )
        )

    resolver_ip = networking.get("resolver_ip", EXPECTED_RESOLVER_IP)
    if resolver_ip != EXPECTED_RESOLVER_IP:
        messages.append(
            (
                Severity.WARNING,
                f"networking.resolver_ip={resolver_ip} is non-canonical; enforcing {EXPECTED_RESOLVER_IP}.",
            )
        )

    pihole_upstream = pihole_cfg.get("upstream", PIHOLE_UPSTREAM)
    if pihole_upstream != PIHOLE_UPSTREAM:
        messages.append(
            (
                Severity.WARNING,
                f"networking.pihole.upstream={pihole_upstream} is non-canonical; enforcing {PIHOLE_UPSTREAM}.",
            )
        )

    settings = DNSSettings(
        enabled=networking.get("enable", True) and pihole_cfg.get("enable", True),
        resolver_ip=EXPECTED_RESOLVER_IP,
        system_resolver_ip=SYSTEM_RESOLVER_IP,
        set_system_dns=networking.get("set_system_dns", True),
        pihole_image=pihole_cfg.get("image", PIHOLE_IMAGE),
        pihole_upstream=PIHOLE_UPSTREAM,
        pihole_web_port=int(pihole_cfg.get("web_port", PIHOLE_WEB_PORT)),
        password_env_var=pihole_cfg.get("web_password_env_var", "NLX_PIHOLE_PASSWORD"),
        default_web_password=pihole_cfg.get(
            "default_web_password",
            "CHANGE_THIS_PASSWORD_NOW",
        ),
        dnscrypt_proxy_address=DNSCRYPT_PROXY_ADDRESS,
        dnscrypt_proxy_port=DNSCRYPT_PROXY_PORT,
        dnscrypt_proxy_required_version=dnscrypt_cfg.get(
            "required_version",
            DNSCRYPT_PROXY_REQUIRED_VERSION,
        ),
        dnscrypt_proxy_binary_path=expand_path(
            dnscrypt_cfg.get("binary_path", str(DNSCRYPT_PROXY_PREFERRED_BIN))
        ),
        dnscrypt_proxy_config_path=expand_path(
            dnscrypt_cfg.get("config_path", str(DNSCRYPT_PROXY_CONFIG_PATH))
        ),
        pihole_loopback_ip=PIHOLE_LOOPBACK_IP,
        pihole_loopback_port=PIHOLE_LOOPBACK_PORT,
        coredns_address=COREDNS_ADDRESS,
        coredns_port=COREDNS_PORT,
        coredns_required_version=coredns_cfg.get(
            "required_version",
            COREDNS_REQUIRED_VERSION,
        ),
        coredns_binary_path=expand_path(coredns_cfg.get("binary_path", str(COREDNS_PREFERRED_BIN))),
        coredns_config_path=expand_path(coredns_cfg.get("config_path", str(COREDNS_CONFIG_PATH))),
    )
    return settings, messages


def expand_path(value: str) -> Path:
    return Path(str(value)).expanduser()


def validate_dns_cutover_lease(
    sentinel: Path = DNS_CUTOVER_SENTINEL,
    *,
    environ: dict[str, str] | None = None,
    now_epoch: int | None = None,
) -> dict[str, Any]:
    """Prove this process inherited the one live canonical DNS cutover lease."""

    environment = os.environ if environ is None else environ
    expected_owner = environment.get(DNS_CUTOVER_OWNER_ENV, "")
    expected_token = environment.get(DNS_CUTOVER_TOKEN_ENV, "")
    failures: list[str] = []
    evidence: dict[str, Any] = {
        "success": False,
        "sentinel": str(sentinel),
    }

    try:
        metadata = sentinel.lstat()
    except OSError as exc:
        evidence["failures"] = [f"lease sentinel unavailable: {exc.strerror or exc}"]
        return evidence

    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        failures.append("lease sentinel is not a regular non-symlink file")
    if metadata.st_uid != os.getuid():
        failures.append("lease sentinel is not owned by the current user")
    if stat.S_IMODE(metadata.st_mode) != 0o600:
        failures.append("lease sentinel mode is not 600")

    try:
        lines = sentinel.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        failures.append(f"lease sentinel is unreadable: {exc}")
        lines = []

    expected_keys = [
        "version",
        "owner_pid",
        "owner_started_epoch",
        "lease_token",
        "created_epoch",
        "expires_epoch",
    ]
    values: dict[str, str] = {}
    if len(lines) != len(expected_keys):
        failures.append("lease sentinel does not contain exactly six lines")
    else:
        for expected_key, line in zip(expected_keys, lines, strict=True):
            key, separator, value = line.partition("=")
            if separator != "=" or key != expected_key or not value:
                failures.append("lease sentinel fields are malformed or out of order")
                break
            values[key] = value

    owner_pid_text = values.get("owner_pid", "")
    owner_started_text = values.get("owner_started_epoch", "")
    created_text = values.get("created_epoch", "")
    expires_text = values.get("expires_epoch", "")
    token = values.get("lease_token", "")
    if values.get("version") != "1":
        failures.append("lease sentinel version is not 1")
    if not re.fullmatch(r"[0-9]+", owner_pid_text):
        failures.append("lease owner PID is invalid")
    if not re.fullmatch(r"[0-9]+", owner_started_text):
        failures.append("lease owner start time is invalid")
    if not re.fullmatch(r"[0-9]+", created_text):
        failures.append("lease creation time is invalid")
    if not re.fullmatch(r"[0-9]+", expires_text):
        failures.append("lease expiration time is invalid")
    if not re.fullmatch(r"[a-f0-9]{32,64}", token):
        failures.append("lease token is invalid")
    if expected_owner != owner_pid_text or expected_token != token:
        failures.append("this process did not inherit the live lease identity")

    numeric_fields_valid = all(
        re.fullmatch(r"[0-9]+", value)
        for value in (owner_pid_text, owner_started_text, created_text, expires_text)
    )
    if numeric_fields_valid:
        owner_pid = int(owner_pid_text)
        owner_started = int(owner_started_text)
        created = int(created_text)
        expires = int(expires_text)
        now = int(time.time()) if now_epoch is None else now_epoch
        lifetime = expires - created
        mtime_delta = abs(int(metadata.st_mtime) - created)
        evidence.update(
            {
                "owner_pid": owner_pid,
                "created_epoch": created,
                "expires_epoch": expires,
                "remaining_seconds": max(0, expires - now),
            }
        )
        if not (
            owner_started <= created <= now + 30
            and expires >= now
            and 0 < lifetime <= DNS_CUTOVER_MAX_LEASE_SECONDS
            and now - owner_started <= DNS_CUTOVER_MAX_LEASE_SECONDS
            and mtime_delta <= 30
        ):
            failures.append("lease time bounds or sentinel mtime are invalid")

        process = _run(["ps", "-p", str(owner_pid), "-o", "lstart="], timeout=5)
        if not process.success or not process.stdout.strip():
            failures.append("lease owner process is not live")
        else:
            started = _run(
                [
                    "date",
                    "-j",
                    "-f",
                    "%a %b %e %T %Y",
                    process.stdout.strip(),
                    "+%s",
                ],
                timeout=5,
            )
            if not started.success or started.stdout.strip() != owner_started_text:
                failures.append("lease owner PID start identity does not match")

        command = _run(["ps", "-p", str(owner_pid), "-o", "command="], timeout=5)
        if (
            not command.success
            or "nextlevelapex-dns-cutover" not in command.stdout
            or token not in command.stdout
        ):
            failures.append("lease owner command identity does not match")

    evidence["failures"] = failures
    evidence["success"] = not failures
    return evidence


def orchestrate_dns_stack(config: dict[str, Any], dry_run: bool = False) -> StepResult:
    settings, config_messages = load_dns_settings(config)
    if not settings.enabled:
        return StepResult(
            success=True,
            changed=False,
            messages=[*config_messages, (Severity.INFO, "Canonical DNS stack disabled in config.")],
        )

    if not dry_run:
        cutover_lease = validate_dns_cutover_lease()
        if not cutover_lease["success"]:
            return StepResult(
                success=False,
                changed=False,
                messages=[
                    *config_messages,
                    (
                        Severity.ERROR,
                        "Refusing DNS Stack Setup outside the canonical bounded "
                        "cutover lease; run it through "
                        "nextlevelapex-dns-cutover-lease.sh.",
                    ),
                ],
                evidence={"cutover_lease": cutover_lease},
            )

    preflight = capture_runtime_snapshot()
    messages = list(config_messages)
    changed = False
    evidence: dict[str, Any] = {"preflight": preflight}
    resolver_snapshot: NetworkServiceDNSSnapshot | None = None
    resolver_mutated = False
    if not dry_run:
        evidence["cutover_lease"] = cutover_lease

    def rollback_resolver_after_failed_postcondition(trigger: str) -> None:
        if not resolver_mutated or resolver_snapshot is None:
            return
        rollback = restore_network_service_dns(resolver_snapshot)
        messages.extend(rollback.messages)
        evidence["mac_resolver_rollback"] = {
            "trigger": trigger,
            "success": rollback.success,
            **rollback.evidence,
        }

    doh_proxy = ensure_dnscrypt_proxy_service(settings, dry_run=dry_run)
    messages.extend(doh_proxy.messages)
    changed |= doh_proxy.changed
    evidence["doh_proxy"] = doh_proxy.evidence
    if not doh_proxy.success:
        return StepResult(False, changed, messages, evidence)

    dns_front = ensure_coredns_service(settings, dry_run=dry_run)
    messages.extend(dns_front.messages)
    changed |= dns_front.changed
    evidence["dns_front"] = dns_front.evidence
    if not dns_front.success:
        return StepResult(False, changed, messages, evidence)

    if settings.set_system_dns:
        standard_endpoint = canonical_resolver_health(settings)
        evidence["standard_loopback_dns_precondition"] = standard_endpoint
        if not standard_endpoint["success"]:
            messages.append((Severity.ERROR, PF_GUARD_INSTALL_REQUIREMENT))
            return StepResult(False, changed, messages, evidence)

        pre_mutation_privacy = validate_privacy_fallback_health(
            settings,
            require_system_resolver=False,
        )
        evidence["pre_mutation_privacy_fallback_health"] = pre_mutation_privacy
        if not pre_mutation_privacy["success"]:
            messages.append((Severity.ERROR, PF_GUARD_INSTALL_REQUIREMENT))
            messages.append(
                (
                    Severity.ERROR,
                    "Refusing to change macOS DNS because the exact PF guard, "
                    "loaded service identities, encrypted fallback, and "
                    "fail-closed behavior were not proven first.",
                )
            )
            return StepResult(False, changed, messages, evidence)

        tunnel_dns_guard = validate_tunnel_dns_mutation_safety()
        evidence["tunnel_dns_mutation_guard"] = tunnel_dns_guard
        if not tunnel_dns_guard["success"]:
            interfaces = tunnel_dns_guard.get("active_tunnel_dns_interfaces", [])
            interface_detail = ", ".join(interfaces) if interfaces else "uninspectable"
            messages.append(
                (
                    Severity.ERROR,
                    "Refusing to change macOS DNS while tunnel DNS is "
                    f"present or cannot be ruled out ({interface_detail}); no network "
                    "service was guessed or mutated.",
                )
            )
            return StepResult(False, changed, messages, evidence)

        active_service = active_network_service_name()
        evidence["active_service_before_resolver_mutation"] = active_service
        if active_service is None:
            messages.append(
                (
                    Severity.ERROR,
                    "Refusing to change macOS DNS because the current default-route "
                    "interface does not map to one exact active network service.",
                )
            )
            return StepResult(False, changed, messages, evidence)

        resolver_snapshot, resolver_snapshot_evidence = capture_network_service_dns_snapshot(
            active_service
        )
        evidence["mac_resolver_snapshot"] = resolver_snapshot_evidence
        if resolver_snapshot is None:
            messages.append(
                (
                    Severity.ERROR,
                    "Refusing to change macOS DNS because the exact resolver state "
                    f"for active service {active_service} could not be captured safely.",
                )
            )
            return StepResult(False, changed, messages, evidence)

        resolver = set_network_service_dns(
            active_service,
            [settings.system_resolver_ip],
            dry_run=dry_run,
            snapshot=resolver_snapshot,
        )
        messages.extend(resolver.messages)
        changed |= resolver.changed
        evidence["mac_resolver"] = resolver.evidence
        if not resolver.success:
            return StepResult(False, changed, messages, evidence)
        resolver_mutated = resolver.changed and not dry_run
        active_service_after = active_network_service_name()
        evidence["active_service_after_resolver_mutation"] = active_service_after
        if active_service_after != active_service:
            messages.append(
                (
                    Severity.ERROR,
                    "The default-route network service changed during the DNS "
                    "transaction; refusing to continue primary repair.",
                )
            )
            rollback_resolver_after_failed_postcondition("active_service_changed")
            return StepResult(False, changed, messages, evidence)

    if not dry_run:
        privacy_fallback = validate_privacy_fallback_health(
            settings,
            require_system_resolver=settings.set_system_dns,
        )
        evidence["privacy_fallback_health"] = privacy_fallback
        if not privacy_fallback["success"]:
            messages.append(
                (
                    Severity.ERROR,
                    "The local CoreDNS/DNSCrypt privacy fallback could not be proven; refusing to disrupt or repair the Pi-hole primary.",
                )
            )
            rollback_resolver_after_failed_postcondition("privacy_fallback_validation_failed")
            return StepResult(False, changed, messages, evidence)
        if resolver_mutated and resolver_snapshot is not None:
            evidence["mac_resolver_transaction"] = {
                "status": "committed",
                "service": resolver_snapshot.service,
                "previous_servers": list(resolver_snapshot.servers),
                "target_servers": [settings.system_resolver_ip],
            }

    colima = ensure_colima_runtime(config, settings, dry_run=dry_run)
    messages.extend(colima.messages)
    changed |= colima.changed
    evidence["colima"] = colima.evidence
    if not colima.success:
        return degraded_primary_result(
            "Colima",
            settings,
            changed,
            messages,
            evidence,
            require_system_resolver=settings.set_system_dns,
        )

    docker_context = ensure_docker_context_colima(dry_run=dry_run)
    messages.extend(docker_context.messages)
    changed |= docker_context.changed
    evidence["docker_context"] = docker_context.evidence
    if not docker_context.success:
        return degraded_primary_result(
            "Docker context",
            settings,
            changed,
            messages,
            evidence,
            require_system_resolver=settings.set_system_dns,
        )

    legacy = remove_legacy_containers(dry_run=dry_run)
    messages.extend(legacy.messages)
    changed |= legacy.changed
    evidence["legacy_cleanup"] = legacy.evidence
    if not legacy.success:
        return StepResult(False, changed, messages, evidence)

    pihole = ensure_pihole_container(settings, dry_run=dry_run)
    messages.extend(pihole.messages)
    changed |= pihole.changed
    evidence["pihole"] = pihole.evidence
    if not pihole.success:
        return degraded_primary_result(
            "Pi-hole",
            settings,
            changed,
            messages,
            evidence,
            require_system_resolver=settings.set_system_dns,
        )

    direct_validation = validate_dns_stack(settings, require_default_resolver=False)
    evidence["direct_validation"] = direct_validation.evidence
    messages.extend(direct_validation.messages)
    if not direct_validation.success:
        return StepResult(False, changed, messages, evidence)

    final_validation = validate_dns_stack(
        settings,
        require_default_resolver=settings.set_system_dns and not dry_run,
    )
    evidence["final_validation"] = final_validation.evidence
    evidence["postflight"] = capture_runtime_snapshot()
    messages.extend(final_validation.messages)
    return StepResult(final_validation.success, changed, messages, evidence)


def ensure_dnscrypt_proxy_service(settings: DNSSettings, dry_run: bool = False) -> StepResult:
    messages: list[tuple[Severity, str]] = []
    evidence: dict[str, Any] = {}
    changed = False

    binary = ensure_dnscrypt_proxy_binary(settings, dry_run=dry_run)
    messages.extend(binary.messages)
    changed |= binary.changed
    evidence["dnscrypt_proxy_binary"] = binary.evidence
    if not binary.success or binary.path is None:
        return StepResult(False, changed, messages, evidence)

    conflicting_services = [
        (formula, label)
        for formula, label in (
            ("dnscrypt-proxy", "homebrew.mxcl.dnscrypt-proxy"),
            ("cloudflared", "homebrew.mxcl.cloudflared"),
        )
        if brew_available() and launch_agent_running(label)
    ]
    legacy_containers, legacy_container_evidence = capture_legacy_container_states(("cloudflared",))
    evidence["legacy_container_discovery"] = legacy_container_evidence
    evidence["conflicting_homebrew_services"] = [
        {"formula": formula, "label": label} for formula, label in conflicting_services
    ]
    unsafe_legacy = [item for item in legacy_containers if not item.get("owned")]
    active_discovery_failures = [
        item
        for item in legacy_container_evidence["contexts"]
        if item.get("active") and not item.get("list_success")
    ]
    if unsafe_legacy or active_discovery_failures:
        messages.append(
            (
                Severity.ERROR,
                "Refusing automatic legacy DNS cleanup because a same-named container could "
                "not be proven to belong to NextLevelApex or the active Docker context could "
                "not be inspected.",
            )
        )
        return StepResult(False, changed, messages, evidence)

    if dry_run:
        for formula, _label in conflicting_services:
            messages.append(
                (Severity.INFO, f"Would stop the conflicting Homebrew {formula} service.")
            )
            changed = True
        for container in legacy_containers:
            messages.append(
                (
                    Severity.INFO,
                    "Would retire legacy container "
                    f"{container['name']} from Docker context {container['context']} "
                    "only after DNSCrypt Proxy passes validation.",
                )
            )
            changed = True

    for template_path in (LAUNCH_AGENT_TEMPLATE, DNSCRYPT_PROXY_CONFIG_TEMPLATE):
        if not template_path.is_file():
            messages.append((Severity.ERROR, f"Missing managed template: {template_path}"))
            return StepResult(False, changed, messages, evidence)

    rendered_config = render_dnscrypt_proxy_config(settings)
    rendered_plist = render_launch_agent(settings, binary.path)
    try:
        previous_config = read_managed_text(settings.dnscrypt_proxy_config_path)
        previous_plist = read_managed_text(LAUNCH_AGENT_PATH)
    except RuntimeError as exc:
        messages.append((Severity.ERROR, str(exc)))
        return StepResult(False, changed, messages, evidence)

    canonical_loaded = launch_agent_loaded(LAUNCH_AGENT_LABEL)
    evidence["canonical_agent_loaded_before"] = canonical_loaded
    config_changed = previous_config != rendered_config
    plist_changed = previous_plist != rendered_plist
    evidence["config_changed"] = config_changed
    evidence["launch_agent_changed"] = plist_changed

    if dry_run:
        if config_changed:
            messages.append(
                (
                    Severity.INFO,
                    f"Would atomically update DNSCrypt Proxy config at {settings.dnscrypt_proxy_config_path}.",
                )
            )
        if plist_changed:
            messages.append(
                (
                    Severity.INFO,
                    f"Would atomically update DNSCrypt Proxy LaunchAgent at {LAUNCH_AGENT_PATH}.",
                )
            )
        messages.append(
            (
                Severity.INFO,
                "Would validate and prove DNSCrypt Proxy before permanently removing any "
                "previously working DNS component.",
            )
        )
        return StepResult(True, changed or config_changed or plist_changed, messages, evidence)

    try:
        ensure_safe_managed_parent(settings.dnscrypt_proxy_config_path, leaf_mode=0o700)
        ensure_safe_managed_parent(DNSCRYPT_PROXY_LOG, leaf_mode=0o700)
        ensure_safe_managed_parent(LAUNCH_AGENT_PATH)
    except RuntimeError as exc:
        messages.append((Severity.ERROR, str(exc)))
        return StepResult(False, changed, messages, evidence)

    config_check = validate_dnscrypt_proxy_config(
        binary.path,
        rendered_config,
        settings.dnscrypt_proxy_config_path.parent,
    )
    evidence["config_check"] = config_check
    if not config_check["success"]:
        messages.append(
            (Severity.ERROR, "Rendered DNSCrypt Proxy configuration failed validation.")
        )
        return StepResult(False, changed, messages, evidence)

    plist_check = validate_launch_agent_content(settings, binary.path, rendered_plist)
    evidence["launch_agent_content_check"] = plist_check
    if not plist_check["success"]:
        messages.append((Severity.ERROR, "Rendered DNSCrypt Proxy LaunchAgent failed validation."))
        return StepResult(False, changed, messages, evidence)

    try:
        if atomic_write_managed(
            settings.dnscrypt_proxy_config_path,
            rendered_config,
            mode=0o600,
        ):
            changed = True
            messages.append(
                (
                    Severity.INFO,
                    f"Updated DNSCrypt Proxy config at {settings.dnscrypt_proxy_config_path}.",
                )
            )
        if atomic_write_managed(LAUNCH_AGENT_PATH, rendered_plist, mode=0o644):
            changed = True
            messages.append(
                (Severity.INFO, f"Updated DNSCrypt Proxy LaunchAgent at {LAUNCH_AGENT_PATH}.")
            )
    except (OSError, RuntimeError) as exc:
        evidence["write_error"] = f"{type(exc).__name__}: {exc}"
        rollback = rollback_dnscrypt_proxy_files(
            settings,
            previous_config,
            previous_plist,
            restore_agent=canonical_loaded,
        )
        evidence["rollback"] = rollback
        messages.append((Severity.ERROR, f"Failed to install managed DNSCrypt Proxy files: {exc}"))
        return StepResult(False, changed, messages, evidence)

    suspension = suspend_legacy_dns_components(conflicting_services, legacy_containers)
    evidence["legacy_suspension"] = suspension
    changed |= bool(suspension["changed"])
    if not suspension["success"]:
        rollback = rollback_dnscrypt_proxy_files(
            settings,
            previous_config,
            previous_plist,
            restore_agent=canonical_loaded,
        )
        restoration = restore_legacy_dns_components(suspension)
        evidence["rollback"] = rollback
        evidence["legacy_restoration"] = restoration
        messages.append(
            (
                Severity.ERROR,
                "Could not safely suspend the previous DNS components; restored all components "
                "that had already been stopped.",
            )
        )
        return StepResult(False, changed, messages, evidence)

    def fail_and_restore(message: str) -> StepResult:
        rollback = rollback_dnscrypt_proxy_files(
            settings,
            previous_config,
            previous_plist,
            restore_agent=canonical_loaded,
        )
        restoration = restore_legacy_dns_components(suspension)
        evidence["rollback"] = rollback
        evidence["legacy_restoration"] = restoration
        messages.append((Severity.ERROR, message))
        return StepResult(False, changed, messages, evidence)

    for formula, _label in conflicting_services:
        messages.append((Severity.INFO, f"Suspended conflicting Homebrew {formula} service."))
    messages.extend(
        (
            Severity.INFO,
            f"Preserved stopped legacy container {container['name']} in Docker context "
            f"{container['context']} until DNSCrypt Proxy is proven.",
        )
        for container in suspension["stopped_containers"]
    )

    identity = launch_agent_identity(settings, binary.path)
    listener_healthy = dnscrypt_proxy_listener_healthy(settings)
    evidence["launch_agent_identity_before_reload"] = identity
    evidence["listener_healthy_before_reload"] = listener_healthy

    if config_changed or plist_changed or not identity["success"] or not listener_healthy:
        reload_result = reload_launch_agent()
        evidence["launch_agent_reload"] = reload_result
        if not reload_result["success"]:
            return fail_and_restore(
                "launchctl failed to reload the DNSCrypt Proxy LaunchAgent; restored the "
                "previous DNS path."
            )
        changed = True

    healthy = wait_for_dnscrypt_proxy_health(settings)
    final_identity = launch_agent_identity(settings, binary.path)
    evidence["listener_healthy"] = healthy
    evidence["launch_agent_identity"] = final_identity
    if not healthy or not final_identity["success"]:
        return fail_and_restore(
            "DNSCrypt Proxy failed listener or launchd identity validation; restored the "
            "previous DNS path."
        )

    retirement = retire_captured_legacy_containers(legacy_containers)
    evidence["legacy_retirement"] = retirement
    changed |= bool(retirement["changed"])
    if not retirement["success"]:
        messages.append(
            (
                Severity.WARNING,
                "DNSCrypt Proxy is healthy, but one or more stopped legacy containers remain "
                "for a later cleanup retry.",
            )
        )

    messages.append(
        (
            Severity.INFO,
            f"DNSCrypt Proxy is healthy and identity-verified on {DNSCRYPT_PROXY_ADDRESS}:{DNSCRYPT_PROXY_PORT}.",
        )
    )
    return StepResult(True, changed, messages, evidence)


def ensure_dnscrypt_proxy_binary(
    settings: DNSSettings,
    dry_run: bool = False,
) -> DNSCryptProxyBinaryResult:
    messages: list[tuple[Severity, str]] = []
    path = settings.dnscrypt_proxy_binary_path
    changed = False
    evidence: dict[str, Any] = {
        "required_version": settings.dnscrypt_proxy_required_version,
        "preferred_binary": str(path),
    }

    observed_version = dnscrypt_proxy_version(path)
    evidence["observed_version"] = observed_version
    if observed_version is None:
        if not brew_available():
            messages.append(
                (
                    Severity.ERROR,
                    f"DNSCrypt Proxy is unavailable at {path} and Homebrew is unavailable.",
                )
            )
            return DNSCryptProxyBinaryResult(False, messages=messages, evidence=evidence)
        if dry_run:
            messages.append(
                (
                    Severity.INFO,
                    f"Would install DNSCrypt Proxy {settings.dnscrypt_proxy_required_version} with Homebrew.",
                )
            )
            return DNSCryptProxyBinaryResult(
                True,
                changed=True,
                path=path,
                source="homebrew",
                brew_managed=True,
                messages=messages,
                evidence=evidence,
            )
        install = _run(["brew", "install", "dnscrypt-proxy"], timeout=300)
        evidence["brew_install"] = _serialize_command(install)
        if not install.success:
            messages.append((Severity.ERROR, "Homebrew failed to install DNSCrypt Proxy."))
            return DNSCryptProxyBinaryResult(False, messages=messages, evidence=evidence)
        changed = True
        observed_version = dnscrypt_proxy_version(path)
        evidence["observed_version_after_install"] = observed_version

    safe_binary = validate_dnscrypt_proxy_binary(path)
    evidence["binary_security"] = safe_binary
    if not safe_binary["success"]:
        messages.append(
            (
                Severity.ERROR,
                f"DNSCrypt Proxy binary failed security validation: {safe_binary['error']}",
            )
        )
        return DNSCryptProxyBinaryResult(False, messages=messages, evidence=evidence)

    if observed_version != settings.dnscrypt_proxy_required_version:
        messages.append(
            (
                Severity.ERROR,
                "DNSCrypt Proxy version drift: "
                f"expected {settings.dnscrypt_proxy_required_version}, "
                f"observed {observed_version or 'unknown'} at {path}.",
            )
        )
        return DNSCryptProxyBinaryResult(False, messages=messages, evidence=evidence)

    messages.append(
        (
            Severity.INFO,
            f"Using exact DNSCrypt Proxy {observed_version} from {path}.",
        )
    )
    return DNSCryptProxyBinaryResult(
        True,
        changed=changed,
        path=path,
        source="homebrew" if is_brew_formula_installed("dnscrypt-proxy") else "configured",
        brew_managed=is_brew_formula_installed("dnscrypt-proxy"),
        messages=messages,
        evidence=evidence,
    )


def ensure_coredns_service(settings: DNSSettings, dry_run: bool = False) -> StepResult:
    """Reconcile the loopback DNS front without depending on Colima or Pi-hole.

    DNSCrypt Proxy is reconciled first by the orchestrator, so CoreDNS can
    become healthy through its encrypted fallback even while the primary
    Pi-hole path is unavailable or being repaired.
    """

    messages: list[tuple[Severity, str]] = []
    evidence: dict[str, Any] = {}
    changed = False

    binary = ensure_coredns_binary(settings, dry_run=dry_run)
    messages.extend(binary.messages)
    changed |= binary.changed
    evidence["coredns_binary"] = binary.evidence
    if not binary.success or binary.path is None:
        return StepResult(False, changed, messages, evidence)

    homebrew_coredns_loaded = brew_available() and launch_agent_loaded("homebrew.mxcl.coredns")
    evidence["homebrew_coredns_loaded_before"] = homebrew_coredns_loaded
    if dry_run and homebrew_coredns_loaded:
        messages.append(
            (
                Severity.INFO,
                "Would suspend the conflicting Homebrew CoreDNS service only after the "
                "replacement config and LaunchAgent pass validation.",
            )
        )
        changed = True

    for template_path in (COREDNS_LAUNCH_AGENT_TEMPLATE, COREDNS_CONFIG_TEMPLATE):
        if not template_path.is_file():
            messages.append((Severity.ERROR, f"Missing managed template: {template_path}"))
            return StepResult(False, changed, messages, evidence)

    rendered_config = render_coredns_config(settings)
    rendered_plist = render_coredns_launch_agent(settings, binary.path)
    try:
        previous_config = read_managed_text(settings.coredns_config_path)
        previous_plist = read_managed_text(COREDNS_LAUNCH_AGENT_PATH)
        provisional_plist_present = PROVISIONAL_COREDNS_LAUNCH_AGENT_PATH.exists()
        previous_provisional_plist = (
            read_managed_text(PROVISIONAL_COREDNS_LAUNCH_AGENT_PATH)
            if provisional_plist_present
            else None
        )
    except RuntimeError as exc:
        messages.append((Severity.ERROR, str(exc)))
        return StepResult(False, changed, messages, evidence)

    canonical_loaded = launch_agent_loaded(COREDNS_LABEL)
    provisional_loaded = launch_agent_loaded(PROVISIONAL_COREDNS_LABEL)
    evidence["canonical_agent"] = {
        "label": COREDNS_LABEL,
        "loaded": canonical_loaded,
        "plist_present": previous_plist is not None,
    }
    evidence["provisional_agent"] = {
        "label": PROVISIONAL_COREDNS_LABEL,
        "loaded": provisional_loaded,
        "plist_present": provisional_plist_present,
    }
    config_changed = previous_config != rendered_config
    plist_changed = previous_plist != rendered_plist
    evidence["config_changed"] = config_changed
    evidence["launch_agent_changed"] = plist_changed

    if dry_run:
        if config_changed:
            messages.append(
                (
                    Severity.INFO,
                    f"Would atomically update CoreDNS config at {settings.coredns_config_path}.",
                )
            )
        if plist_changed:
            messages.append(
                (
                    Severity.INFO,
                    f"Would atomically update CoreDNS LaunchAgent at {COREDNS_LAUNCH_AGENT_PATH}.",
                )
            )
        if provisional_loaded or provisional_plist_present:
            messages.append(
                (
                    Severity.INFO,
                    f"Would retire provisional CoreDNS agent {PROVISIONAL_COREDNS_LABEL}.",
                )
            )
        messages.append(
            (
                Severity.INFO,
                "Would validate and identity-check the CoreDNS front on 127.0.0.1:15053; encrypted fallback remains available while Pi-hole is repaired.",
            )
        )
        return StepResult(
            True,
            changed
            or config_changed
            or plist_changed
            or provisional_loaded
            or provisional_plist_present,
            messages,
            evidence,
        )

    try:
        ensure_safe_managed_parent(settings.coredns_config_path, leaf_mode=0o700)
        ensure_safe_managed_parent(COREDNS_LOG, leaf_mode=0o700)
        ensure_safe_managed_parent(COREDNS_LAUNCH_AGENT_PATH)
    except RuntimeError as exc:
        messages.append((Severity.ERROR, str(exc)))
        return StepResult(False, changed, messages, evidence)

    config_check = validate_coredns_config(
        binary.path,
        rendered_config,
        settings.coredns_config_path.parent,
    )
    evidence["config_check"] = config_check
    if not config_check["success"]:
        messages.append((Severity.ERROR, "Rendered CoreDNS configuration failed validation."))
        return StepResult(False, changed, messages, evidence)

    plist_check = validate_coredns_launch_agent_content(settings, binary.path, rendered_plist)
    evidence["launch_agent_content_check"] = plist_check
    if not plist_check["success"]:
        messages.append((Severity.ERROR, "Rendered CoreDNS LaunchAgent failed validation."))
        return StepResult(False, changed, messages, evidence)

    try:
        if atomic_write_managed(settings.coredns_config_path, rendered_config, mode=0o600):
            changed = True
            messages.append(
                (Severity.INFO, f"Updated CoreDNS config at {settings.coredns_config_path}.")
            )
        if atomic_write_managed(COREDNS_LAUNCH_AGENT_PATH, rendered_plist, mode=0o644):
            changed = True
            messages.append(
                (
                    Severity.INFO,
                    f"Updated CoreDNS LaunchAgent at {COREDNS_LAUNCH_AGENT_PATH}.",
                )
            )
    except (OSError, RuntimeError) as exc:
        evidence["write_error"] = f"{type(exc).__name__}: {exc}"
        rollback = rollback_coredns_files(
            settings,
            previous_config,
            previous_plist,
            restore_canonical=canonical_loaded,
            provisional_plist=previous_provisional_plist,
            restore_provisional=provisional_loaded,
        )
        evidence["rollback"] = rollback
        messages.append((Severity.ERROR, f"Failed to install managed CoreDNS files: {exc}"))
        return StepResult(False, changed, messages, evidence)

    homebrew_coredns_suspended = False
    if homebrew_coredns_loaded:
        stop_service = _run(["brew", "services", "stop", "coredns"], timeout=60)
        evidence["coredns_brew_service_stop"] = _serialize_command(stop_service)
        if not stop_service.success:
            rollback = rollback_coredns_files(
                settings,
                previous_config,
                previous_plist,
                restore_canonical=canonical_loaded,
                provisional_plist=previous_provisional_plist,
                restore_provisional=provisional_loaded,
            )
            evidence["rollback"] = rollback
            messages.append(
                (
                    Severity.ERROR,
                    "Failed to suspend the Homebrew CoreDNS service; restored the previous "
                    "managed files without retiring the working service.",
                )
            )
            return StepResult(False, changed, messages, evidence)
        homebrew_coredns_suspended = True
        changed = True
        messages.append(
            (
                Severity.INFO,
                "Suspended the conflicting Homebrew CoreDNS service after replacement "
                "validation passed.",
            )
        )

    def rollback_transition() -> dict[str, Any]:
        rollback = rollback_coredns_files(
            settings,
            previous_config,
            previous_plist,
            restore_canonical=canonical_loaded,
            provisional_plist=previous_provisional_plist,
            restore_provisional=provisional_loaded,
        )
        if homebrew_coredns_suspended:
            restore = _run(["brew", "services", "start", "coredns"], timeout=60)
            evidence["coredns_brew_service_restore"] = _serialize_command(restore)
            rollback["homebrew_service_restored"] = restore.success
            rollback["success"] = bool(rollback.get("success")) and restore.success
        return rollback

    provisional = retire_provisional_coredns_agent(dry_run=False)
    evidence["provisional_agent_retirement"] = provisional.evidence
    messages.extend(provisional.messages)
    changed |= provisional.changed
    if not provisional.success:
        rollback = rollback_transition()
        evidence["rollback"] = rollback
        return StepResult(False, changed, messages, evidence)

    identity = coredns_launch_agent_identity(settings, binary.path)
    listener_healthy = coredns_listener_healthy(settings)
    evidence["launch_agent_identity_before_reload"] = identity
    evidence["listener_healthy_before_reload"] = listener_healthy

    if config_changed or plist_changed or not identity["success"] or not listener_healthy:
        reload_result = reload_launch_agent(COREDNS_LABEL, COREDNS_LAUNCH_AGENT_PATH)
        evidence["launch_agent_reload"] = reload_result
        if not reload_result["success"]:
            rollback = rollback_transition()
            evidence["rollback"] = rollback
            messages.append((Severity.ERROR, "launchctl failed to reload the CoreDNS LaunchAgent."))
            return StepResult(False, changed, messages, evidence)
        changed = True

    healthy = wait_for_coredns_health(settings)
    final_identity = coredns_launch_agent_identity(settings, binary.path)
    evidence["listener_healthy"] = healthy
    evidence["launch_agent_identity"] = final_identity
    if not healthy or not final_identity["success"]:
        rollback = rollback_transition()
        evidence["rollback"] = rollback
        messages.append(
            (
                Severity.ERROR,
                "CoreDNS failed listener or launchd identity validation; restored the previous managed files.",
            )
        )
        return StepResult(False, changed, messages, evidence)

    messages.append(
        (
            Severity.INFO,
            f"CoreDNS is healthy and identity-verified on {settings.coredns_address}:{settings.coredns_port}.",
        )
    )
    return StepResult(True, changed, messages, evidence)


def ensure_coredns_binary(
    settings: DNSSettings,
    dry_run: bool = False,
) -> CoreDNSBinaryResult:
    messages: list[tuple[Severity, str]] = []
    path = settings.coredns_binary_path
    changed = False
    evidence: dict[str, Any] = {
        "required_version": settings.coredns_required_version,
        "preferred_binary": str(path),
    }

    observed_version = coredns_version(path)
    evidence["observed_version"] = observed_version
    if observed_version is None:
        if not brew_available():
            messages.append(
                (
                    Severity.ERROR,
                    f"CoreDNS is unavailable at {path} and Homebrew is unavailable.",
                )
            )
            return CoreDNSBinaryResult(False, messages=messages, evidence=evidence)
        if dry_run:
            messages.append(
                (
                    Severity.INFO,
                    f"Would install CoreDNS {settings.coredns_required_version} with Homebrew.",
                )
            )
            return CoreDNSBinaryResult(
                True,
                changed=True,
                path=path,
                source="homebrew",
                brew_managed=True,
                messages=messages,
                evidence=evidence,
            )
        install = _run(["brew", "install", "coredns"], timeout=300)
        evidence["brew_install"] = _serialize_command(install)
        if not install.success:
            messages.append((Severity.ERROR, "Homebrew failed to install CoreDNS."))
            return CoreDNSBinaryResult(False, messages=messages, evidence=evidence)
        changed = True
        observed_version = coredns_version(path)
        evidence["observed_version_after_install"] = observed_version

    safe_binary = validate_dnscrypt_proxy_binary(path)
    evidence["binary_security"] = safe_binary
    if not safe_binary["success"]:
        messages.append(
            (
                Severity.ERROR,
                f"CoreDNS binary failed security validation: {safe_binary['error']}",
            )
        )
        return CoreDNSBinaryResult(False, messages=messages, evidence=evidence)

    if observed_version != settings.coredns_required_version:
        messages.append(
            (
                Severity.ERROR,
                "CoreDNS version drift: "
                f"expected {settings.coredns_required_version}, "
                f"observed {observed_version or 'unknown'} at {path}.",
            )
        )
        return CoreDNSBinaryResult(False, messages=messages, evidence=evidence)

    messages.append((Severity.INFO, f"Using exact CoreDNS {observed_version} from {path}."))
    brew_managed = is_brew_formula_installed("coredns")
    return CoreDNSBinaryResult(
        True,
        changed=changed,
        path=path,
        source="homebrew" if brew_managed else "configured",
        brew_managed=brew_managed,
        messages=messages,
        evidence=evidence,
    )


def ensure_colima_runtime(
    config: dict[str, Any],
    settings: DNSSettings,
    dry_run: bool = False,
) -> StepResult:
    messages: list[tuple[Severity, str]] = []
    evidence: dict[str, Any] = {}
    changed = False

    provider = config.get("developer_tools", {}).get("docker_runtime", {}).get("provider", "colima")
    if provider != "colima":
        messages.append(
            (
                Severity.ERROR,
                f"Docker provider {provider} is not supported by the canonical single-device DNS stack.",
            )
        )
        return StepResult(False, changed, messages, evidence)

    status = colima_status()
    evidence["before_status"] = status
    if status.get("running") and status.get("ip_address") == settings.resolver_ip:
        messages.append((Severity.INFO, f"Colima already exposes {settings.resolver_ip}."))
        return StepResult(True, changed, messages, evidence)

    dev_cfg = config.get("developer_tools", {}).get("docker_runtime", {}).get("colima", {})
    start_on_run = bool(dev_cfg.get("start_on_run", True))
    evidence["start_on_run"] = start_on_run
    start_cmd = build_colima_start_command(dev_cfg)
    evidence["start_command"] = start_cmd
    if not start_on_run:
        messages.append(
            (
                Severity.ERROR,
                "Colima runtime drift requires a restart/start, but developer_tools.docker_runtime.colima.start_on_run=false blocks that mutation.",
            )
        )
        return StepResult(False, changed, messages, evidence)
    if dry_run:
        messages.append((Severity.INFO, f"Would run {' '.join(start_cmd)}."))
        return StepResult(True, True, messages, evidence)

    if status.get("running"):
        stop = _run(["colima", "stop"], timeout=300)
        evidence["stop"] = _serialize_command(stop)
        if not stop.success:
            messages.append(
                (Severity.ERROR, "Failed to stop Colima before applying reachable-IP mode.")
            )
            return StepResult(False, changed, messages, evidence)
        changed = True
        messages.append((Severity.INFO, "Stopped Colima to reconcile reachable-IP mode."))

    start = _run(start_cmd, timeout=600)
    evidence["start"] = _serialize_command(start)
    if not start.success:
        messages.append(
            (Severity.ERROR, "Failed to start Colima with the canonical DNS address mode.")
        )
        return StepResult(False, changed, messages, evidence)
    changed = True

    verify = colima_status()
    evidence["after_status"] = verify
    if verify.get("ip_address") != settings.resolver_ip:
        messages.append(
            (
                Severity.ERROR,
                f"Colima address mismatch after start: expected {settings.resolver_ip}, observed {verify.get('ip_address') or 'unknown'}.",
            )
        )
        return StepResult(False, changed, messages, evidence)

    messages.append((Severity.INFO, f"Colima now exposes {settings.resolver_ip}."))
    return StepResult(True, changed, messages, evidence)


def ensure_docker_context_colima(dry_run: bool = False) -> StepResult:
    messages: list[tuple[Severity, str]] = []
    evidence: dict[str, Any] = {}
    context = docker_context()
    evidence["before_context"] = context
    if context == "colima":
        messages.append((Severity.INFO, "Docker context already set to colima."))
        return StepResult(True, False, messages, evidence)

    if dry_run:
        messages.append((Severity.INFO, "Would switch Docker context to colima."))
        return StepResult(True, True, messages, evidence)

    switch = _run(["docker", "context", "use", "colima"], timeout=30)
    evidence["switch"] = _serialize_command(switch)
    if not switch.success:
        messages.append((Severity.ERROR, "Failed to switch Docker context to colima."))
        return StepResult(False, False, messages, evidence)

    messages.append((Severity.INFO, "Switched Docker context to colima."))
    return StepResult(True, True, messages, evidence)


def ensure_pihole_container(
    settings: DNSSettings, dry_run: bool = False, *, rollback_archive: str | None = None
) -> StepResult:
    messages: list[tuple[Severity, str]] = []
    evidence: dict[str, Any] = {}
    changed = False
    replacement_started = False
    rollback_container: str | None = None

    if rollback_archive is not None:
        if not re.fullmatch(r"pihole-nextlevelapex-backup-[0-9]{8}T[0-9]{6}Z", rollback_archive):
            return StepResult(
                False, False, [(Severity.ERROR, "Invalid Pi-hole rollback archive name.")], {}
            )
        if inspect_container(rollback_archive, context=PIHOLE_DOCKER_CONTEXT) is not None:
            return StepResult(
                False, False, [(Severity.ERROR, "Pi-hole rollback archive already exists.")], {}
            )

    evidence["password_path"] = str(PASSWORD_PATH)
    evidence["password_created"] = False

    inspect = inspect_pihole_container(settings)
    evidence["before_inspect"] = inspect
    interrupted_backup = inspect_container(
        PIHOLE_ROLLBACK_CONTAINER,
        context=PIHOLE_DOCKER_CONTEXT,
    )
    evidence["interrupted_rollback_present"] = interrupted_backup is not None
    if interrupted_backup is not None:
        if dry_run:
            messages.append(
                (
                    Severity.WARNING,
                    "Would discard any interrupted replacement candidate and restore "
                    f"{PIHOLE_ROLLBACK_CONTAINER} before retrying.",
                )
            )
            return StepResult(True, True, messages, evidence)
        recovery = (
            rollback_pihole_recreation(PIHOLE_ROLLBACK_CONTAINER)
            if inspect.get("present", False)
            else restore_pihole_rollback_container()
        )
        evidence["interrupted_transaction_recovery"] = recovery
        if not recovery["success"]:
            messages.append(
                (
                    Severity.ERROR,
                    "Could not restore the preserved Pi-hole rollback container; "
                    "left it untouched for operator recovery.",
                )
            )
            return StepResult(False, changed, messages, evidence)
        changed = True
        inspect = inspect_pihole_container(settings)
        evidence["after_interrupted_transaction_recovery"] = inspect

    recreate_required = inspect.get("recreate_required", True)

    def fail_after_replacement(message: str) -> StepResult:
        nonlocal changed
        if replacement_started:
            rollback = rollback_pihole_recreation(rollback_container)
            evidence["rollback"] = rollback
            if rollback["success"]:
                messages.append(
                    (
                        Severity.WARNING,
                        "The replacement failed validation; restored the previous Pi-hole "
                        "container. Encrypted DNS fallback remained available.",
                    )
                )
            else:
                messages.append(
                    (
                        Severity.ERROR,
                        "The replacement failed and automatic Pi-hole rollback also failed; "
                        "encrypted DNS fallback must carry internet resolution.",
                    )
                )
        messages.append((Severity.ERROR, message))
        return StepResult(False, changed, messages, evidence)

    if recreate_required:
        if dry_run:
            messages.append(
                (Severity.INFO, "Would recreate the Pi-hole container to match the canonical spec.")
            )
            changed = True
        else:
            try:
                password_changed = ensure_pihole_password_file(
                    settings,
                    rotate=bool(inspect.get("legacy_inline_password")),
                )
            except (OSError, RuntimeError) as exc:
                evidence["password_error"] = f"{type(exc).__name__}: {exc}"
                messages.append(
                    (
                        Severity.ERROR,
                        "Refusing Pi-hole replacement because its password file could not be "
                        "safely prepared.",
                    )
                )
                return StepResult(False, changed, messages, evidence)
            evidence["password_created"] = password_changed
            evidence["password_file_changed"] = password_changed
            if password_changed:
                changed = True
                messages.append(
                    (
                        Severity.INFO,
                        f"Securely created or updated the Pi-hole password file at {PASSWORD_PATH}.",
                    )
                )
            pull = _run(
                docker_command(["pull", settings.pihole_image], context=PIHOLE_DOCKER_CONTEXT),
                timeout=600,
            )
            evidence["pull"] = _serialize_command(pull)
            if not pull.success:
                messages.append((Severity.ERROR, "Failed to pull the pinned Pi-hole image."))
                return StepResult(False, changed, messages, evidence)

            volume_pihole = _run(
                docker_command(
                    ["volume", "create", PIHOLE_DATA],
                    context=PIHOLE_DOCKER_CONTEXT,
                ),
                timeout=30,
            )
            volume_dnsmasq = _run(
                docker_command(
                    ["volume", "create", DNSMASQ_DATA],
                    context=PIHOLE_DOCKER_CONTEXT,
                ),
                timeout=30,
            )
            evidence["volume_pihole"] = _serialize_command(volume_pihole)
            evidence["volume_dnsmasq"] = _serialize_command(volume_dnsmasq)
            if not volume_pihole.success or not volume_dnsmasq.success:
                messages.append(
                    (
                        Severity.ERROR,
                        "Failed to prepare Pi-hole volumes; the existing container was not touched.",
                    )
                )
                return StepResult(False, changed, messages, evidence)

            if inspect.get("present", False):
                stop = _run(
                    docker_command(
                        ["stop", PIHOLE_CONTAINER],
                        context=PIHOLE_DOCKER_CONTEXT,
                    ),
                    timeout=60,
                )
                evidence["stop_previous"] = _serialize_command(stop)
                if not stop.success:
                    messages.append(
                        (
                            Severity.ERROR,
                            "Failed to stop the existing Pi-hole container; it was not replaced.",
                        )
                    )
                    return StepResult(False, changed, messages, evidence)
                rename = _run(
                    docker_command(
                        ["rename", PIHOLE_CONTAINER, PIHOLE_ROLLBACK_CONTAINER],
                        context=PIHOLE_DOCKER_CONTEXT,
                    ),
                    timeout=30,
                )
                evidence["preserve_previous"] = _serialize_command(rename)
                if not rename.success:
                    restart = _run(
                        docker_command(
                            ["start", PIHOLE_CONTAINER],
                            context=PIHOLE_DOCKER_CONTEXT,
                        ),
                        timeout=60,
                    )
                    evidence["restart_after_preserve_failure"] = _serialize_command(restart)
                    messages.append(
                        (
                            Severity.ERROR,
                            "Failed to preserve the existing Pi-hole container under a rollback "
                            "name; replacement was aborted.",
                        )
                    )
                    return StepResult(False, changed, messages, evidence)
                rollback_container = PIHOLE_ROLLBACK_CONTAINER
                changed = True

            run_cmd = docker_command(
                [
                    "run",
                    "-d",
                    "--name",
                    PIHOLE_CONTAINER,
                    "--label",
                    "com.nextlevelapex.managed=dns-stack",
                    "-p",
                    f"{settings.resolver_ip}:53:53/tcp",
                    "-p",
                    f"{settings.resolver_ip}:53:53/udp",
                    "-p",
                    f"{settings.pihole_loopback_ip}:{settings.pihole_loopback_port}:53/tcp",
                    "-p",
                    f"{settings.pihole_loopback_ip}:{settings.pihole_loopback_port}:53/udp",
                    "-p",
                    f"{settings.resolver_ip}:{settings.pihole_web_port}:80",
                    "--restart",
                    "unless-stopped",
                    "--add-host",
                    PIHOLE_HOST_MAPPING,
                    "-v",
                    f"{PIHOLE_DATA}:/etc/pihole",
                    "-v",
                    f"{DNSMASQ_DATA}:/etc/dnsmasq.d",
                    "-v",
                    f"{PASSWORD_PATH}:/run/secrets/pihole_admin_password:ro",
                    "-e",
                    f"TZ={os.environ.get('TZ', 'America/New_York')}",
                    "-e",
                    "WEBPASSWORD_FILE=pihole_admin_password",
                    "-e",
                    "FTLCONF_dns_listeningMode=ALL",
                    "-e",
                    f"FTLCONF_dns_upstreams={settings.pihole_upstream}",
                    settings.pihole_image,
                ],
                context=PIHOLE_DOCKER_CONTEXT,
            )
            create = _run(run_cmd, timeout=120)
            evidence["create"] = _serialize_command(create)
            replacement_started = True
            if not create.success:
                return fail_after_replacement("Failed to create the Pi-hole container.")
            changed = True
            messages.append(
                (Severity.INFO, "Recreated the Pi-hole container from the pinned image.")
            )

    if dry_run:
        messages.append(
            (Severity.INFO, "Would verify Pi-hole health and enforce upstream persistence.")
        )
        return StepResult(True, changed, messages, evidence)

    if not wait_for_pihole_health():
        return fail_after_replacement("Pi-hole did not become healthy in time.")

    upstream = get_pihole_upstreams()
    evidence["before_upstream"] = sorted(upstream)
    if settings.pihole_upstream not in upstream or len(upstream) != 1:
        set_result = set_pihole_upstream(settings.pihole_upstream)
        evidence["set_upstream"] = set_result
        if not set_result["success"]:
            return fail_after_replacement("Failed to persist the canonical Pi-hole upstream.")
        restart = _run(
            docker_command(
                ["restart", PIHOLE_CONTAINER],
                context=PIHOLE_DOCKER_CONTEXT,
            ),
            timeout=60,
        )
        evidence["restart"] = _serialize_command(restart)
        if not restart.success:
            return fail_after_replacement("Failed to restart Pi-hole after upstream update.")
        changed = True
        if not wait_for_pihole_health():
            return fail_after_replacement("Pi-hole did not recover after upstream update.")

    validation = validate_pihole_endpoints(settings)
    evidence["validation"] = validation
    if not validation["success"]:
        return fail_after_replacement("Pi-hole endpoint validation failed.")

    final_inspect = inspect_pihole_container(settings)
    evidence["after_inspect"] = final_inspect
    if final_inspect.get("recreate_required", True):
        return fail_after_replacement(
            "Pi-hole answered probes but its final container identity did not match the "
            "credential-safe canonical specification."
        )

    stale_rollback_present = rollback_container is not None or (
        inspect_container(
            PIHOLE_ROLLBACK_CONTAINER,
            context=PIHOLE_DOCKER_CONTEXT,
        )
        is not None
    )
    if stale_rollback_present:
        cleanup_args = (
            ["rename", PIHOLE_ROLLBACK_CONTAINER, rollback_archive]
            if rollback_archive is not None
            else ["rm", PIHOLE_ROLLBACK_CONTAINER]
        )
        cleanup = _run(
            docker_command(
                cleanup_args,
                context=PIHOLE_DOCKER_CONTEXT,
            ),
            timeout=60,
        )
        evidence["rollback_cleanup"] = _serialize_command(cleanup)
        if cleanup.success:
            if rollback_archive is not None:
                evidence["rollback_archive"] = rollback_archive
                messages.append(
                    (Severity.INFO, "Retained the stopped Pi-hole preimage for operator rollback.")
                )
            else:
                messages.append(
                    (Severity.INFO, "Removed the validated Pi-hole rollback container.")
                )
        else:
            messages.append(
                (
                    Severity.WARNING,
                    f"Pi-hole is validated, but stopped rollback container "
                    f"{PIHOLE_ROLLBACK_CONTAINER} could not be removed.",
                )
            )

    messages.append(
        (
            Severity.INFO,
            "Pi-hole is healthy on "
            f"{settings.resolver_ip}:53, "
            f"{settings.pihole_loopback_ip}:{settings.pihole_loopback_port}, "
            f"and {settings.resolver_ip}:{settings.pihole_web_port}.",
        )
    )
    return StepResult(True, changed, messages, evidence)


def rollback_pihole_recreation(previous_container: str | None) -> dict[str, Any]:
    """Remove a failed replacement and restore the preserved container, if any."""

    evidence: dict[str, Any] = {"success": False}
    remove = _run(
        docker_command(
            ["rm", "-f", PIHOLE_CONTAINER],
            context=PIHOLE_DOCKER_CONTEXT,
        ),
        timeout=60,
    )
    evidence["remove_failed_replacement"] = _serialize_command(remove)

    if previous_container is None:
        evidence["success"] = (
            remove.success
            or inspect_container(PIHOLE_CONTAINER, context=PIHOLE_DOCKER_CONTEXT) is None
        )
        return evidence

    rename = _run(
        docker_command(
            ["rename", previous_container, PIHOLE_CONTAINER],
            context=PIHOLE_DOCKER_CONTEXT,
        ),
        timeout=30,
    )
    evidence["restore_name"] = _serialize_command(rename)
    if not rename.success:
        return evidence

    start = _run(
        docker_command(
            ["start", PIHOLE_CONTAINER],
            context=PIHOLE_DOCKER_CONTEXT,
        ),
        timeout=60,
    )
    evidence["restore_start"] = _serialize_command(start)
    evidence["success"] = start.success
    return evidence


def restore_pihole_rollback_container() -> dict[str, Any]:
    """Recover the only safe pre-transaction state after an interrupted run."""

    evidence: dict[str, Any] = {"success": False}
    rename = _run(
        docker_command(
            ["rename", PIHOLE_ROLLBACK_CONTAINER, PIHOLE_CONTAINER],
            context=PIHOLE_DOCKER_CONTEXT,
        ),
        timeout=30,
    )
    evidence["restore_name"] = _serialize_command(rename)
    if not rename.success:
        return evidence

    start = _run(
        docker_command(
            ["start", PIHOLE_CONTAINER],
            context=PIHOLE_DOCKER_CONTEXT,
        ),
        timeout=60,
    )
    evidence["restore_start"] = _serialize_command(start)
    evidence["success"] = start.success
    return evidence


def _root_file_contract(
    path: Path,
    *,
    mode: int,
    source: Path | None = None,
) -> dict[str, Any]:
    """Inspect a privileged policy file without following a replaced symlink."""

    evidence: dict[str, Any] = {
        "success": False,
        "path": str(path),
        "expected_mode": f"{mode:04o}",
    }
    try:
        path_stat = path.lstat()
    except OSError as exc:
        evidence["error"] = f"{type(exc).__name__}: {exc}"
        return evidence

    observed_mode = stat.S_IMODE(path_stat.st_mode)
    evidence.update(
        {
            "owner_uid": path_stat.st_uid,
            "owner_gid": path_stat.st_gid,
            "mode": f"{observed_mode:04o}",
            "is_regular": stat.S_ISREG(path_stat.st_mode),
            "is_symlink": stat.S_ISLNK(path_stat.st_mode),
        }
    )
    safe_metadata = (
        evidence["is_regular"]
        and not evidence["is_symlink"]
        and path_stat.st_uid == 0
        and path_stat.st_gid == 0
        and observed_mode == mode
    )
    if source is None:
        evidence["success"] = bool(safe_metadata)
        return evidence

    try:
        evidence["source"] = str(source)
        evidence["source_matches"] = path.read_bytes() == source.read_bytes()
    except OSError as exc:
        evidence["error"] = f"{type(exc).__name__}: {exc}"
        return evidence
    evidence["success"] = bool(safe_metadata and evidence["source_matches"])
    return evidence


def _root_binary_contract(path: Path, *, mode: int, sha256: str) -> dict[str, Any]:
    """Prove a privileged executable is an exact root-owned regular file."""

    evidence = _root_file_contract(path, mode=mode)
    evidence["expected_sha256"] = sha256
    if not evidence["success"]:
        return evidence
    try:
        observed_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        evidence["success"] = False
        evidence["error"] = f"{type(exc).__name__}: {exc}"
        return evidence
    evidence["sha256"] = observed_sha256
    evidence["success"] = observed_sha256 == sha256
    return evidence


def validate_root_frontdoor() -> dict[str, Any]:
    """Prove the dedicated root-owned 127.0.0.2:53 service and alias."""

    root_files = {
        "binary": _root_binary_contract(
            FRONTDOOR_BINARY_PATH,
            mode=0o555,
            sha256=COREDNS_REQUIRED_SHA256,
        ),
        "config": _root_file_contract(
            FRONTDOOR_CONFIG_PATH,
            mode=0o644,
            source=FRONTDOOR_CONFIG_SOURCE,
        ),
        "frontdoor_plist": _root_file_contract(
            FRONTDOOR_PLIST_PATH,
            mode=0o644,
            source=FRONTDOOR_PLIST_SOURCE,
        ),
        "alias_plist": _root_file_contract(
            FRONTDOOR_ALIAS_PLIST_PATH,
            mode=0o644,
            source=FRONTDOOR_ALIAS_PLIST_SOURCE,
        ),
    }
    frontdoor_job = _run(["launchctl", "print", f"system/{FRONTDOOR_LABEL}"], timeout=10)
    alias_job = _run(["launchctl", "print", f"system/{FRONTDOOR_ALIAS_LABEL}"], timeout=10)
    ifconfig = _run(["/sbin/ifconfig", "lo0"], timeout=5)
    udp = _run(
        [
            "dig",
            f"@{SYSTEM_RESOLVER_IP}",
            "example.com",
            "+short",
            "+time=2",
            "+tries=1",
        ],
        timeout=5,
    )
    tcp = _run(
        [
            "dig",
            "+tcp",
            f"@{SYSTEM_RESOLVER_IP}",
            "example.com",
            "+short",
            "+time=2",
            "+tries=1",
        ],
        timeout=5,
    )

    frontdoor_identity = bool(
        frontdoor_job.success
        and "state = running" in frontdoor_job.stdout
        and f"program = {FRONTDOOR_BINARY_PATH}" in frontdoor_job.stdout
        and str(FRONTDOOR_CONFIG_PATH) in frontdoor_job.stdout
    )
    alias_identity = bool(
        alias_job.success
        and ("state = running" in alias_job.stdout or "last exit code = 0" in alias_job.stdout)
    )
    alias_present = bool(
        ifconfig.success
        and re.search(
            rf"^\s*inet\s+{re.escape(SYSTEM_RESOLVER_IP)}\s+",
            ifconfig.stdout,
            re.MULTILINE,
        )
    )
    evidence = {
        "success": False,
        "root_files": root_files,
        "frontdoor_job": _serialize_command(frontdoor_job),
        "alias_job": _serialize_command(alias_job),
        "ifconfig": _serialize_command(ifconfig),
        "frontdoor_identity": frontdoor_identity,
        "alias_identity": alias_identity,
        "alias_present": alias_present,
        "udp": _serialize_command(udp),
        "tcp": _serialize_command(tcp),
    }
    evidence["success"] = bool(
        all(item["success"] for item in root_files.values())
        and frontdoor_identity
        and alias_identity
        and alias_present
        and _successful_dns_answer(udp)
        and _successful_dns_answer(tcp)
    )
    return evidence


def _normalized_pf_rules(source: Path) -> tuple[list[str], dict[str, Any]]:
    parsed = _run(["/sbin/pfctl", "-vnf", str(source)], timeout=10)
    evidence = _serialize_command(parsed)
    rules = [line.strip() for line in parsed.stdout.splitlines() if line.strip()]
    return (rules if parsed.success else []), evidence


def _dns_response_received(result: CommandOutcome) -> bool:
    """Recognize any DNS response, including negative and failure rcodes."""

    return re.search(r"\bstatus:\s+[A-Z0-9]+,", result.stdout) is not None


def _plaintext_dns_probe(address: str, *, tcp: bool) -> tuple[bool, dict[str, Any]]:
    command = ["dig"]
    if tcp:
        command.append("+tcp")
    command.extend(
        [
            "+time=1",
            "+tries=1",
            f"@{address}",
            "example.com",
            "A",
        ]
    )
    started = time.monotonic()
    result = _run(command, timeout=5)
    elapsed_seconds = time.monotonic() - started
    evidence = _serialize_command(result)
    evidence["dns_response_received"] = _dns_response_received(result)
    evidence["elapsed_seconds"] = round(elapsed_seconds, 3)
    # A missing executable is not proof of blocking. A real, bounded dig
    # invocation must fail without receiving even a SERVFAIL/NXDOMAIN response.
    # This behavioral proof is accepted only alongside exact enabled/live PF
    # main and child rules, so a remote blackhole alone cannot prove privacy.
    blocked = (
        result.returncode not in {-1, 0}
        and not evidence["dns_response_received"]
        and elapsed_seconds <= 2.5
    )
    evidence["blocked"] = blocked
    return blocked, evidence


def _route_interface(result: CommandOutcome) -> str | None:
    match = re.search(r"^\s*interface:\s*(\S+)", result.stdout, re.MULTILINE)
    return match.group(1) if match else None


def _live_main_anchor_order(
    lines: list[str],
    *,
    directive: str,
) -> dict[str, Any]:
    custom_pattern = re.compile(rf'^{re.escape(directive)} "{re.escape(PF_ANCHOR_NAME)}"(?: all)?$')
    apple_pattern = re.compile(rf'^{re.escape(directive)} "com\.apple/\*"(?: all)?$')
    custom_positions = [index for index, line in enumerate(lines) if custom_pattern.fullmatch(line)]
    apple_positions = [index for index, line in enumerate(lines) if apple_pattern.fullmatch(line)]
    return {
        "success": bool(
            len(custom_positions) == 1
            and apple_positions
            and custom_positions[0] < apple_positions[0]
        ),
        "custom_positions": custom_positions,
        "apple_positions": apple_positions,
    }


def _pf_reference_contains_token(reference_output: str, token: str) -> bool:
    """Match a decimal token as a complete field on a PF starter row."""

    if not token.isdecimal():
        return False
    for line in reference_output.splitlines():
        fields = line.split()
        if fields and fields[0].isdecimal() and token in fields[1:]:
            return True
    return False


def validate_pf_privacy_guard() -> dict[str, Any]:
    """Prove the exact installed and live fail-closed plaintext-DNS policy."""

    evidence: dict[str, Any] = {"success": False}
    root_files = {
        "anchor": _root_file_contract(
            PF_ANCHOR_PATH,
            mode=0o644,
            source=PF_ANCHOR_SOURCE,
        ),
        "guard_script": _root_file_contract(
            PF_GUARD_SCRIPT_PATH,
            mode=0o755,
            source=PF_GUARD_SCRIPT_SOURCE,
        ),
        "guard_plist": _root_file_contract(
            PF_GUARD_PLIST_PATH,
            mode=0o644,
            source=PF_GUARD_PLIST_SOURCE,
        ),
        "enable_script": _root_file_contract(
            PF_ENABLE_SCRIPT_PATH,
            mode=0o755,
            source=PF_ENABLE_SCRIPT_SOURCE,
        ),
        "enable_plist": _root_file_contract(
            PF_ENABLE_PLIST_PATH,
            mode=0o644,
            source=PF_ENABLE_PLIST_SOURCE,
        ),
        "enable_token": _root_file_contract(PF_ENABLE_TOKEN_PATH, mode=0o600),
        "pf_main_config": _root_file_contract(PF_MAIN_CONFIG_PATH, mode=0o644),
    }
    evidence["root_files"] = root_files

    try:
        main_config = PF_MAIN_CONFIG_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        evidence["main_config"] = {
            "success": False,
            "error": f"{type(exc).__name__}: {exc}",
        }
        return evidence

    required_main_lines = (
        f'anchor "{PF_ANCHOR_NAME}"',
        (f'load anchor "{PF_ANCHOR_NAME}" from "/etc/pf.anchors/{PF_ANCHOR_NAME}"'),
        'anchor "com.apple/*"',
    )
    optional_rdr_line = f'rdr-anchor "{PF_ANCHOR_NAME}"'
    normalized_main_lines = [line.strip() for line in main_config.splitlines()]
    attachment_counts = {line: normalized_main_lines.count(line) for line in required_main_lines}
    custom_reference_lines = [line for line in normalized_main_lines if PF_ANCHOR_NAME in line]
    allowed_custom_lines = {required_main_lines[0], required_main_lines[1], optional_rdr_line}
    unexpected_custom_lines = [
        line for line in custom_reference_lines if line not in allowed_custom_lines
    ]
    optional_rdr_count = normalized_main_lines.count(optional_rdr_line)
    attachment_order_ok = bool(
        attachment_counts[f'anchor "{PF_ANCHOR_NAME}"'] == 1
        and attachment_counts['anchor "com.apple/*"'] == 1
        and normalized_main_lines.index(f'anchor "{PF_ANCHOR_NAME}"')
        < normalized_main_lines.index('anchor "com.apple/*"')
    )
    main_parse = _run(["/sbin/pfctl", "-vnf", str(PF_MAIN_CONFIG_PATH)], timeout=10)
    evidence["main_config"] = {
        "success": bool(
            main_parse.success
            and all(count == 1 for count in attachment_counts.values())
            and optional_rdr_count <= 1
            and not unexpected_custom_lines
            and attachment_order_ok
        ),
        "custom_reference_lines": custom_reference_lines,
        "optional_rdr_count": optional_rdr_count,
        "unexpected_custom_lines": unexpected_custom_lines,
        "attachment_order_ok": attachment_order_ok,
        "attachment_counts": attachment_counts,
        "parse": _serialize_command(main_parse),
    }

    commands = {
        "info": ["sudo", "-n", "/sbin/pfctl", "-s", "info"],
        "main_filter": ["sudo", "-n", "/sbin/pfctl", "-sr"],
        "filter": [
            "sudo",
            "-n",
            "/sbin/pfctl",
            "-a",
            PF_ANCHOR_NAME,
            "-sr",
        ],
        "nat": [
            "sudo",
            "-n",
            "/sbin/pfctl",
            "-a",
            PF_ANCHOR_NAME,
            "-sn",
        ],
        "guard": ["launchctl", "print", f"system/{PF_GUARD_LABEL}"],
        "enable_owner": ["launchctl", "print", f"system/{PF_ENABLE_LABEL}"],
        "enable_token": ["sudo", "-n", "/bin/cat", str(PF_ENABLE_TOKEN_PATH)],
        "references": ["sudo", "-n", "/sbin/pfctl", "-s", "References"],
    }
    results = {name: _run(command, timeout=10) for name, command in commands.items()}
    evidence["live_commands"] = {
        name: _serialize_command(result) for name, result in results.items()
    }
    if not all(result.success for result in results.values()):
        return evidence

    expected_filter, expected_parse = _normalized_pf_rules(PF_ANCHOR_SOURCE)
    observed_filter = [
        line.strip() for line in results["filter"].stdout.splitlines() if line.strip()
    ]
    observed_nat = [line.strip() for line in results["nat"].stdout.splitlines() if line.strip()]
    observed_main_filter = [
        line.strip() for line in results["main_filter"].stdout.splitlines() if line.strip()
    ]
    main_filter_contract = _live_main_anchor_order(
        observed_main_filter,
        directive="anchor",
    )
    guard_output = results["guard"].stdout
    enable_output = results["enable_owner"].stdout
    enable_token = results["enable_token"].stdout.strip()
    durable_enable = {
        "success": bool(
            enable_token.isdecimal()
            and _pf_reference_contains_token(results["references"].stdout, enable_token)
            and f"path = {PF_ENABLE_PLIST_PATH}" in enable_output
            and f"program = {PF_ENABLE_SCRIPT_PATH}" in enable_output
            and "run interval = 10 seconds" in enable_output
            and ("state = running" in enable_output or "last exit code = 0" in enable_output)
        ),
        "token": enable_token,
        "reference_present": _pf_reference_contains_token(
            results["references"].stdout,
            enable_token,
        ),
    }
    live_policy = {
        "success": bool(
            expected_parse["success"]
            and re.search(r"^Status:\s+Enabled", results["info"].stdout, re.MULTILINE)
            and observed_filter == expected_filter
            and not observed_nat
            and main_filter_contract["success"]
            and f"program = {PF_GUARD_SCRIPT_PATH}" in guard_output
            and ("state = running" in guard_output or "last exit code = 0" in guard_output)
            and durable_enable["success"]
        ),
        "expected_parse": expected_parse,
        "expected_filter": expected_filter,
        "observed_filter": observed_filter,
        "observed_nat": observed_nat,
        "observed_main_filter": observed_main_filter,
        "main_filter_contract": main_filter_contract,
        "durable_enable": durable_enable,
    }
    evidence["live_policy"] = live_policy

    plaintext_probes: dict[str, Any] = {}
    probes_ok = True
    ipv4_route = _run(
        ["route", "-n", "get", PLAINTEXT_DNS_IPV4_PROBE],
        timeout=5,
    )
    ipv4_route_interface = _route_interface(ipv4_route)
    plaintext_probes["ipv4_route"] = {
        **_serialize_command(ipv4_route),
        "interface": ipv4_route_interface,
    }
    probes_ok = bool(
        probes_ok and ipv4_route.success and ipv4_route_interface and ipv4_route_interface != "lo0"
    )
    for transport, tcp in (("udp", False), ("tcp", True)):
        blocked, probe = _plaintext_dns_probe(PLAINTEXT_DNS_IPV4_PROBE, tcp=tcp)
        plaintext_probes[f"ipv4_{transport}"] = probe
        probes_ok = probes_ok and blocked

    ipv6_route = _run(
        ["route", "-n", "get", "-inet6", PLAINTEXT_DNS_IPV6_PROBE],
        timeout=5,
    )
    ipv6_route_interface = _route_interface(ipv6_route)
    plaintext_probes["ipv6_route"] = _serialize_command(ipv6_route)
    plaintext_probes["ipv6_route"]["interface"] = ipv6_route_interface
    if ipv6_route.success:
        probes_ok = bool(probes_ok and ipv6_route_interface and ipv6_route_interface != "lo0")
        for transport, tcp in (("udp", False), ("tcp", True)):
            blocked, probe = _plaintext_dns_probe(PLAINTEXT_DNS_IPV6_PROBE, tcp=tcp)
            plaintext_probes[f"ipv6_{transport}"] = probe
            probes_ok = probes_ok and blocked
    else:
        plaintext_probes["ipv6_not_applicable"] = True

    bridge_route = _run(
        ["route", "-n", "get", EXPECTED_RESOLVER_IP],
        timeout=5,
    )
    bridge_route_interface = _route_interface(bridge_route)
    plaintext_probes["pihole_bridge_route"] = {
        **_serialize_command(bridge_route),
        "interface": bridge_route_interface,
    }
    if not bridge_route.success or not bridge_route_interface:
        probes_ok = False
    elif bridge_route_interface != "bridge100":
        if bridge_route_interface == "lo0":
            probes_ok = False
        for transport, tcp in (("udp", False), ("tcp", True)):
            blocked, probe = _plaintext_dns_probe(EXPECTED_RESOLVER_IP, tcp=tcp)
            plaintext_probes[f"pihole_bridge_off_route_{transport}"] = probe
            probes_ok = probes_ok and blocked
    else:
        plaintext_probes["pihole_bridge_exception_bound"] = True
    evidence["plaintext_dns_probes"] = plaintext_probes

    evidence["success"] = bool(
        all(item["success"] for item in root_files.values())
        and evidence["main_config"]["success"]
        and live_policy["success"]
        and probes_ok
    )
    return evidence


def validate_privacy_fallback_health(
    settings: DNSSettings,
    *,
    require_system_resolver: bool,
) -> dict[str, Any]:
    """Prove the local encrypted path without depending on Pi-hole."""

    evidence: dict[str, Any] = {"success": False}
    try:
        managed_files = {
            "dnscrypt_config": (
                read_managed_text(settings.dnscrypt_proxy_config_path)
                == render_dnscrypt_proxy_config(settings)
            ),
            "dnscrypt_launch_agent": (
                read_managed_text(LAUNCH_AGENT_PATH)
                == render_launch_agent(settings, settings.dnscrypt_proxy_binary_path)
            ),
            "coredns_config": (
                read_managed_text(settings.coredns_config_path) == render_coredns_config(settings)
            ),
            "coredns_launch_agent": (
                read_managed_text(COREDNS_LAUNCH_AGENT_PATH)
                == render_coredns_launch_agent(settings, settings.coredns_binary_path)
            ),
        }
    except RuntimeError as exc:
        evidence["managed_files"] = {"success": False, "error": str(exc)}
        return evidence

    dnscrypt_udp = _run(
        [
            "dig",
            f"@{settings.dnscrypt_proxy_address}",
            "-p",
            str(settings.dnscrypt_proxy_port),
            "example.com",
            "+short",
        ],
        timeout=15,
    )
    dnscrypt_tcp = _run(
        [
            "dig",
            "+tcp",
            f"@{settings.dnscrypt_proxy_address}",
            "-p",
            str(settings.dnscrypt_proxy_port),
            "example.com",
            "+short",
        ],
        timeout=15,
    )
    coredns_udp = _run(
        [
            "dig",
            f"@{settings.coredns_address}",
            "-p",
            str(settings.coredns_port),
            "example.com",
            "+short",
        ],
        timeout=15,
    )
    coredns_tcp = _run(
        [
            "dig",
            "+tcp",
            f"@{settings.coredns_address}",
            "-p",
            str(settings.coredns_port),
            "example.com",
            "+short",
        ],
        timeout=15,
    )
    coredns_dnssec = _run(
        [
            "dig",
            f"@{settings.coredns_address}",
            "-p",
            str(settings.coredns_port),
            "dnssec-failed.org",
            "+dnssec",
        ],
        timeout=15,
    )
    default_query = _run(["dig", "example.com", "+short"], timeout=15)
    default_server = _run(["dig", "example.com"], timeout=15)
    active_service = active_network_service_name() if require_system_resolver else None
    configured_resolvers = (
        configured_dns_servers(active_service) if active_service is not None else []
    )
    dnscrypt_identity = launch_agent_identity(settings, settings.dnscrypt_proxy_binary_path)
    coredns_identity = coredns_launch_agent_identity(settings, settings.coredns_binary_path)
    versions = {
        "dnscrypt_proxy": dnscrypt_proxy_version(settings.dnscrypt_proxy_binary_path),
        "coredns": coredns_version(settings.coredns_binary_path),
    }
    binary_security = {
        "dnscrypt_proxy": validate_dnscrypt_proxy_binary(settings.dnscrypt_proxy_binary_path),
        "coredns": validate_dnscrypt_proxy_binary(settings.coredns_binary_path),
    }
    root_frontdoor = validate_root_frontdoor()
    pf_privacy_guard = validate_pf_privacy_guard()

    evidence.update(
        {
            "managed_files": managed_files,
            "dnscrypt_udp": _serialize_command(dnscrypt_udp),
            "dnscrypt_tcp": _serialize_command(dnscrypt_tcp),
            "coredns_udp": _serialize_command(coredns_udp),
            "coredns_tcp": _serialize_command(coredns_tcp),
            "coredns_dnssec": _serialize_command(coredns_dnssec),
            "default_query": _serialize_command(default_query),
            "default_server": _serialize_command(default_server),
            "active_service": active_service,
            "configured_resolvers": configured_resolvers,
            "dnscrypt_identity": dnscrypt_identity,
            "coredns_identity": coredns_identity,
            "versions": versions,
            "binary_security": binary_security,
            "provisional_coredns_loaded": launch_agent_loaded(PROVISIONAL_COREDNS_LABEL),
            "root_frontdoor": root_frontdoor,
            "pf_privacy_guard": pf_privacy_guard,
        }
    )

    direct_queries_ok = all(
        _successful_dns_answer(result)
        for result in (dnscrypt_udp, dnscrypt_tcp, coredns_udp, coredns_tcp)
    )
    identities_ok = dnscrypt_identity["success"] and coredns_identity["success"]
    versions_ok = (
        versions["dnscrypt_proxy"] == settings.dnscrypt_proxy_required_version
        and versions["coredns"] == settings.coredns_required_version
    )
    binaries_ok = all(item["success"] for item in binary_security.values())
    system_ok = not require_system_resolver or (
        active_service is not None
        and configured_resolvers == [settings.system_resolver_ip]
        and _successful_dns_answer(default_query)
        and f"SERVER: {settings.system_resolver_ip}#53" in default_server.stdout
    )
    evidence["success"] = bool(
        all(managed_files.values())
        and direct_queries_ok
        and "SERVFAIL" in coredns_dnssec.stdout
        and identities_ok
        and versions_ok
        and binaries_ok
        and not evidence["provisional_coredns_loaded"]
        and root_frontdoor["success"]
        and system_ok
        and pf_privacy_guard["success"]
    )
    return evidence


def degraded_primary_result(
    component: str,
    settings: DNSSettings,
    changed: bool,
    messages: list[tuple[Severity, str]],
    evidence: dict[str, Any],
    *,
    require_system_resolver: bool,
) -> StepResult:
    """Return partial success only when the privacy fallback is independently proven."""

    fallback_health = validate_privacy_fallback_health(
        settings,
        require_system_resolver=require_system_resolver,
    )
    evidence["privacy_fallback_health"] = fallback_health
    evidence["primary_repair_failure"] = {
        "component": component,
        "filtering_available": False,
        "self_heal_required": True,
        "retry_class": "primary_dns_filtering",
    }
    if not fallback_health["success"]:
        evidence["operational_status"] = "privacy_failure"
        messages.append(
            (
                Severity.ERROR,
                f"{component} repair failed and the encrypted CoreDNS/DNSCrypt fallback could not be proven.",
            )
        )
        return StepResult(False, changed, messages, evidence)

    messages[:] = [
        (Severity.WARNING if level is Severity.ERROR else level, message)
        for level, message in messages
    ]
    messages.append(
        (
            Severity.WARNING,
            "DEGRADED FILTERING: "
            f"{component} repair failed, so Pi-hole filtering is unavailable. "
            "Encrypted DNS privacy and internet resolution remain independently verified through CoreDNS and DNSCrypt Proxy; primary self-healing is still required.",
        )
    )
    evidence["operational_status"] = "degraded_filtering"
    return StepResult(True, changed, messages, evidence)


def validate_dns_stack(settings: DNSSettings, require_default_resolver: bool) -> StepResult:
    active_service = active_network_service_name() if require_default_resolver else None
    configured_resolvers = (
        configured_dns_servers(active_service) if active_service is not None else []
    )
    evidence = {
        "pihole_bridge_udp": _run(
            ["dig", f"@{settings.resolver_ip}", "example.com", "+short"],
            timeout=15,
        ),
        "pihole_bridge_tcp": _run(
            ["dig", "+tcp", f"@{settings.resolver_ip}", "example.com", "+short"], timeout=15
        ),
        "pihole_bridge_dnssec": _run(
            ["dig", f"@{settings.resolver_ip}", "dnssec-failed.org", "+dnssec"],
            timeout=15,
        ),
        "pihole_loopback_udp": _run(
            [
                "dig",
                f"@{settings.pihole_loopback_ip}",
                "-p",
                str(settings.pihole_loopback_port),
                "example.com",
                "+short",
            ],
            timeout=15,
        ),
        "pihole_loopback_tcp": _run(
            [
                "dig",
                "+tcp",
                f"@{settings.pihole_loopback_ip}",
                "-p",
                str(settings.pihole_loopback_port),
                "example.com",
                "+short",
            ],
            timeout=15,
        ),
        "pihole_admin": _run(
            [
                "curl",
                "-sS",
                "-o",
                "/dev/null",
                "-w",
                "%{http_code}",
                f"http://{settings.resolver_ip}:{settings.pihole_web_port}/admin/",
            ],
            timeout=15,
        ),
        "coredns_udp": _run(
            [
                "dig",
                f"@{settings.coredns_address}",
                "-p",
                str(settings.coredns_port),
                "example.com",
                "+short",
            ],
            timeout=15,
        ),
        "coredns_tcp": _run(
            [
                "dig",
                "+tcp",
                f"@{settings.coredns_address}",
                "-p",
                str(settings.coredns_port),
                "example.com",
                "+short",
            ],
            timeout=15,
        ),
        "coredns_dnssec": _run(
            [
                "dig",
                f"@{settings.coredns_address}",
                "-p",
                str(settings.coredns_port),
                "dnssec-failed.org",
                "+dnssec",
            ],
            timeout=15,
        ),
        "doh_proxy_udp": _run(
            [
                "dig",
                f"@{settings.dnscrypt_proxy_address}",
                "-p",
                str(settings.dnscrypt_proxy_port),
                "example.com",
                "+short",
            ],
            timeout=15,
        ),
        "doh_proxy_tcp": _run(
            [
                "dig",
                "+tcp",
                f"@{settings.dnscrypt_proxy_address}",
                "-p",
                str(settings.dnscrypt_proxy_port),
                "example.com",
                "+short",
            ],
            timeout=15,
        ),
        "doh_proxy_dnssec": _run(
            [
                "dig",
                f"@{settings.dnscrypt_proxy_address}",
                "-p",
                str(settings.dnscrypt_proxy_port),
                "dnssec-failed.org",
                "+dnssec",
            ],
            timeout=15,
        ),
        "pihole_upstream": _run(
            docker_command(
                ["exec", PIHOLE_CONTAINER, "pihole-FTL", "--config", "dns.upstreams"],
                context=PIHOLE_DOCKER_CONTEXT,
            ),
            timeout=15,
        ),
        "default_query": _run(["dig", "example.com", "+short"], timeout=15),
        "default_server": _run(["dig", "example.com"], timeout=15),
        "connectivity": _run(["curl", "-sI", "https://example.com"], timeout=20),
        "containers": _run(
            docker_command(
                ["ps", "--format", "{{.Names}}"],
                context=PIHOLE_DOCKER_CONTEXT,
            ),
            timeout=10,
        ),
        "resolver_configuration": {
            "active_service": active_service,
            "servers": configured_resolvers,
        },
        "noncanonical_artifacts": audit_noncanonical_dns_artifacts(),
        "browser_dns_posture": audit_browser_dns_posture(),
    }
    messages: list[tuple[Severity, str]] = []

    pihole_bridge_udp_ok = _successful_dns_answer(evidence["pihole_bridge_udp"])
    pihole_bridge_tcp_ok = _successful_dns_answer(evidence["pihole_bridge_tcp"])
    pihole_loopback_udp_ok = _successful_dns_answer(evidence["pihole_loopback_udp"])
    pihole_loopback_tcp_ok = _successful_dns_answer(evidence["pihole_loopback_tcp"])
    pihole_admin_ok = _successful_http_status(evidence["pihole_admin"], 200)
    pihole_dnssec_ok = "SERVFAIL" in evidence["pihole_bridge_dnssec"].stdout
    coredns_udp_ok = _successful_dns_answer(evidence["coredns_udp"])
    coredns_tcp_ok = _successful_dns_answer(evidence["coredns_tcp"])
    coredns_dnssec_ok = "SERVFAIL" in evidence["coredns_dnssec"].stdout
    doh_proxy_udp_ok = _successful_dns_answer(evidence["doh_proxy_udp"])
    doh_proxy_tcp_ok = _successful_dns_answer(evidence["doh_proxy_tcp"])
    doh_proxy_dnssec_ok = "SERVFAIL" in evidence["doh_proxy_dnssec"].stdout
    upstream_ok = settings.pihole_upstream in evidence["pihole_upstream"].stdout
    containers = {
        line.strip() for line in evidence["containers"].stdout.splitlines() if line.strip()
    }
    no_conflicts = not any(name in containers for name in LEGACY_CONTAINERS)
    connectivity_ok = (
        evidence["connectivity"].success and "HTTP/" in evidence["connectivity"].stdout
    )
    system_resolution_ok = _successful_dns_answer(evidence["default_query"])
    default_server_ok = (
        not require_default_resolver
        or f"SERVER: {settings.system_resolver_ip}#53" in evidence["default_server"].stdout
    )
    resolver_configuration_ok = not require_default_resolver or configured_resolvers == [
        settings.system_resolver_ip
    ]

    if not pihole_bridge_udp_ok:
        messages.append((Severity.ERROR, "UDP queries to the Pi-hole bridge resolver failed."))
    if not pihole_bridge_tcp_ok:
        messages.append((Severity.ERROR, "TCP queries to the Pi-hole bridge resolver failed."))
    if not pihole_loopback_udp_ok or not pihole_loopback_tcp_ok:
        messages.append(
            (
                Severity.WARNING,
                "Optional Lima loopback relay at 127.0.0.1:53053 is unavailable; "
                "the active DNS primary uses the Pi-hole bridge endpoint.",
            )
        )
    if not pihole_admin_ok:
        messages.append((Severity.ERROR, "Pi-hole admin endpoint did not return HTTP 200."))
    if not pihole_dnssec_ok:
        messages.append((Severity.ERROR, "Pi-hole did not return SERVFAIL for dnssec-failed.org."))
    if not coredns_udp_ok or not coredns_tcp_ok or not coredns_dnssec_ok:
        messages.append(
            (
                Severity.ERROR,
                "CoreDNS high-port backend failed UDP, TCP, or DNSSEC response validation.",
            )
        )
    if not doh_proxy_udp_ok or not doh_proxy_tcp_ok or not doh_proxy_dnssec_ok:
        messages.append(
            (Severity.ERROR, "Host DNSCrypt Proxy listener validation failed over UDP or TCP.")
        )
    if not upstream_ok:
        messages.append((Severity.ERROR, "Pi-hole upstream does not match the canonical DoH path."))
    if not no_conflicts:
        messages.append(
            (Severity.ERROR, "Legacy cloudflared/unbound containers are still running.")
        )
    if require_default_resolver and not resolver_configuration_ok:
        messages.append(
            (
                Severity.ERROR,
                f"The active macOS network service is not configured exclusively for {settings.system_resolver_ip}.",
            )
        )
    if require_default_resolver and (not default_server_ok or not system_resolution_ok):
        messages.append(
            (
                Severity.ERROR,
                f"macOS default resolution is not succeeding through {settings.system_resolver_ip}:53.",
            )
        )
    if not connectivity_ok:
        messages.append((Severity.ERROR, "General internet connectivity check failed."))
    append_noncanonical_dns_artifact_messages(messages, evidence["noncanonical_artifacts"])
    append_browser_dns_posture_messages(messages, evidence["browser_dns_posture"])

    if not any(level is Severity.ERROR for level, _ in messages):
        messages.append((Severity.INFO, "Canonical single-device DNS stack validation passed."))

    return StepResult(
        success=not any(level is Severity.ERROR for level, _ in messages),
        changed=False,
        messages=messages,
        evidence={
            key: _serialize_command(value) if isinstance(value, CommandOutcome) else value
            for key, value in evidence.items()
        },
    )


def capture_runtime_snapshot() -> dict[str, Any]:
    active_service = active_network_service_name()
    configured_resolvers = (
        configured_dns_servers(active_service) if active_service is not None else []
    )
    default_server = _run(["dig", "example.com"], timeout=15)
    connectivity = _run(["curl", "-sI", "https://example.com"], timeout=20)
    listeners = _run(
        [
            "lsof",
            "-nP",
            "-iTCP:53",
            "-iUDP:53",
            "-iTCP:5053",
            "-iUDP:5053",
            "-iTCP:15053",
            "-iUDP:15053",
            "-iTCP:53053",
            "-iUDP:53053",
        ],
        timeout=20,
    )
    return {
        "active_service": active_service,
        "configured_resolvers": configured_resolvers,
        "docker_context": docker_context(),
        "colima": colima_status(),
        "containers": docker_ps_names(all_containers=False),
        "default_server": default_server.stdout,
        "connectivity": connectivity.stdout,
        "listeners": listeners.stdout,
        "noncanonical_artifacts": audit_noncanonical_dns_artifacts(),
        "browser_dns_posture": audit_browser_dns_posture(),
    }


def inspect_colima_runtime(settings: DNSSettings) -> dict[str, Any]:
    status = colima_status()
    return {
        "running": status.get("running", False),
        "ip_address": status.get("ip_address"),
        "restart_required": status.get("ip_address") != settings.resolver_ip,
    }


def inspect_pihole_container(settings: DNSSettings) -> dict[str, Any]:
    container = inspect_container(PIHOLE_CONTAINER, context=PIHOLE_DOCKER_CONTEXT)
    if not container:
        return {"present": False, "recreate_required": True}

    config = container.get("Config") or {}
    host_config = container.get("HostConfig") or {}
    state = container.get("State") or {}
    health = (state.get("Health") or {}).get("Status")

    recreate = False
    if config.get("Image") != settings.pihole_image:
        recreate = True

    environment = config.get("Env") or []
    labels = config.get("Labels") or {}
    managed_label = labels.get("com.nextlevelapex.managed") == "dns-stack"
    expected_managed_environment = {
        "WEBPASSWORD_FILE=pihole_admin_password",
        "FTLCONF_dns_listeningMode=ALL",
        f"FTLCONF_dns_upstreams={settings.pihole_upstream}",
    }
    managed_environment_prefixes = (
        "WEBPASSWORD=",
        "WEBPASSWORD_FILE=",
        "FTLCONF_dns_listeningMode=",
        "FTLCONF_dns_upstreams=",
        "DNS1=",
        "DNS2=",
        "PIHOLE_DNS_=",
        "DNSMASQ_LISTENING=",
        "DNS_ALLOW_REMOTE=",
    )
    observed_managed_environment = [
        item
        for item in environment
        if isinstance(item, str) and item.startswith(managed_environment_prefixes)
    ]
    environment_contract = (
        len(observed_managed_environment) == len(expected_managed_environment)
        and set(observed_managed_environment) == expected_managed_environment
    )
    legacy_inline_password = any(
        item.startswith("WEBPASSWORD=") for item in observed_managed_environment
    )
    legacy_upstream_env = any(
        item.startswith(("DNS1=", "DNS2=", "PIHOLE_DNS_=")) for item in observed_managed_environment
    )
    expected_binds = {
        f"{PIHOLE_DATA}:/etc/pihole",
        f"{DNSMASQ_DATA}:/etc/dnsmasq.d",
        f"{PASSWORD_PATH}:/run/secrets/pihole_admin_password:ro",
    }
    binds = host_config.get("Binds") or []
    bind_contract = len(binds) == len(expected_binds) and set(binds) == expected_binds
    network_contract = (
        host_config.get("NetworkMode") == "bridge"
        and host_config.get("Privileged") is False
        and not (host_config.get("CapAdd") or [])
        and host_config.get("ExtraHosts") == [PIHOLE_HOST_MAPPING]
    )
    if (
        legacy_inline_password
        or legacy_upstream_env
        or not managed_label
        or not environment_contract
        or not bind_contract
        or not network_contract
    ):
        recreate = True

    port_bindings = host_config.get("PortBindings") or {}
    expected_port_bindings = {
        "53/tcp": {
            (settings.resolver_ip, "53"),
            (settings.pihole_loopback_ip, str(settings.pihole_loopback_port)),
        },
        "53/udp": {
            (settings.resolver_ip, "53"),
            (settings.pihole_loopback_ip, str(settings.pihole_loopback_port)),
        },
        "80/tcp": {(settings.resolver_ip, str(settings.pihole_web_port))},
    }
    observed_port_bindings = {
        port: {
            (str(item.get("HostIp", "")), str(item.get("HostPort", ""))) for item in entries or []
        }
        for port, entries in port_bindings.items()
    }
    port_contract = observed_port_bindings == expected_port_bindings
    if not port_contract:
        recreate = True
    if (host_config.get("RestartPolicy") or {}).get("Name") != "unless-stopped":
        recreate = True
    if not state.get("Running") or health not in {"healthy", "starting", None}:
        recreate = True

    return {
        "present": True,
        "recreate_required": recreate,
        "image": config.get("Image"),
        "health": health,
        "running": state.get("Running", False),
        "legacy_inline_password": legacy_inline_password,
        "legacy_upstream_env": legacy_upstream_env,
        "managed_label": managed_label,
        "environment_contract": environment_contract,
        "bind_contract": bind_contract,
        "network_contract": network_contract,
        "port_contract": port_contract,
    }


def set_network_service_dns(
    service: str,
    servers: list[str],
    dry_run: bool = False,
    *,
    snapshot: NetworkServiceDNSSnapshot | None = None,
) -> StepResult:
    messages: list[tuple[Severity, str]] = []
    evidence: dict[str, Any] = {"service": service, "servers": servers}
    if not servers:
        messages.append(
            (
                Severity.ERROR,
                "Refusing an empty DNS server set; the managed resolver must never be released to DHCP or an external default.",
            )
        )
        return StepResult(False, False, messages, evidence)

    try:
        target = tuple(str(ipaddress.ip_address(server)) for server in servers)
    except ValueError:
        messages.append(
            (
                Severity.ERROR,
                "Refusing DNS servers that are not an exact IPv4 or IPv6 address list.",
            )
        )
        return StepResult(False, False, messages, evidence)
    evidence["servers"] = list(target)

    if snapshot is None:
        snapshot, snapshot_evidence = capture_network_service_dns_snapshot(service)
        evidence["snapshot_capture"] = snapshot_evidence
        if snapshot is None:
            messages.append(
                (
                    Severity.ERROR,
                    f"Could not safely capture the existing DNS state for {service}; "
                    "no resolver mutation was attempted.",
                )
            )
            return StepResult(False, False, messages, evidence)
    elif snapshot.service != service:
        messages.append(
            (
                Severity.ERROR,
                "Resolver snapshot service does not match the exact service selected "
                "for mutation; no resolver mutation was attempted.",
            )
        )
        return StepResult(False, False, messages, evidence)

    evidence["snapshot"] = {
        "service": snapshot.service,
        "servers": list(snapshot.servers),
        "automatic": not snapshot.servers,
    }
    if snapshot.servers == target:
        messages.append((Severity.INFO, f"DNS for {service} already set to {list(target)}."))
        return StepResult(True, False, messages, evidence)

    if dry_run:
        messages.append((Severity.INFO, f"Would set DNS for {service} to {list(target)}."))
        return StepResult(True, True, messages, evidence)

    rollback_preauthorization = resolver_command_preauthorized(
        service,
        snapshot.replay_args,
    )
    evidence["rollback_preauthorization"] = _serialize_command(rollback_preauthorization)
    if not rollback_preauthorization.success:
        messages.append(
            (
                Severity.ERROR,
                "Refusing resolver mutation because exact rollback to the captured DNS "
                f"state for {service} is not preauthorized.",
            )
        )
        return StepResult(False, False, messages, evidence)

    target_preauthorization = resolver_command_preauthorized(service, list(target))
    evidence["target_preauthorization"] = _serialize_command(target_preauthorization)
    if not target_preauthorization.success:
        messages.append(
            (
                Severity.ERROR,
                f"Refusing resolver mutation because the exact DNS target for {service} "
                "is not preauthorized.",
            )
        )
        return StepResult(False, False, messages, evidence)

    current, current_evidence = capture_network_service_dns_snapshot(service)
    evidence["snapshot_revalidation"] = current_evidence
    if current != snapshot:
        messages.append(
            (
                Severity.ERROR,
                f"DNS for {service} changed after its transaction snapshot; no resolver "
                "mutation was attempted.",
            )
        )
        return StepResult(False, False, messages, evidence)

    def fail_after_mutation(message: str) -> StepResult:
        messages.append((Severity.ERROR, message))
        rollback = restore_network_service_dns(snapshot)
        messages.extend(rollback.messages)
        evidence["rollback"] = {
            "success": rollback.success,
            **rollback.evidence,
        }
        return StepResult(False, True, messages, evidence)

    cmd = ["sudo", "-n", "/usr/sbin/networksetup", "-setdnsservers", service]
    cmd.extend(target)
    set_result = _run(cmd, timeout=20)
    evidence["set"] = _serialize_command(set_result)
    if not set_result.success:
        return fail_after_mutation(
            f"Failed to set DNS for {service}; restoring the exact transaction snapshot."
        )

    observed, observed_evidence = capture_network_service_dns_snapshot(service)
    evidence["observed_after_set"] = observed_evidence
    if observed is None or observed.servers != target:
        observed_servers = None if observed is None else list(observed.servers)
        return fail_after_mutation(
            f"DNS mutation for {service} returned success but exact resolver verification "
            f"failed: expected {list(target)}, observed {observed_servers}; restoring the "
            "exact transaction snapshot."
        )

    flush = _run(["dscacheutil", "-flushcache"], timeout=5)
    evidence["flush"] = _serialize_command(flush)
    messages.append((Severity.INFO, f"Set DNS for {service} to {list(target)}."))
    return StepResult(True, True, messages, evidence)


def resolver_command_preauthorized(service: str, resolver_args: list[str]) -> CommandOutcome:
    return _run(
        [
            "sudo",
            "-n",
            "-l",
            "/usr/sbin/networksetup",
            "-setdnsservers",
            service,
            *resolver_args,
        ],
        timeout=10,
    )


def restore_network_service_dns(snapshot: NetworkServiceDNSSnapshot) -> StepResult:
    messages: list[tuple[Severity, str]] = []
    evidence: dict[str, Any] = {
        "service": snapshot.service,
        "snapshot_servers": list(snapshot.servers),
        "snapshot_automatic": not snapshot.servers,
    }
    preauthorization = resolver_command_preauthorized(snapshot.service, snapshot.replay_args)
    evidence["preauthorization"] = _serialize_command(preauthorization)
    if not preauthorization.success:
        messages.append(
            (
                Severity.ERROR,
                "CRITICAL: Exact DNS rollback is no longer preauthorized for "
                f"{snapshot.service}; no alternate service was guessed or mutated.",
            )
        )
        return StepResult(False, False, messages, evidence)

    cmd = [
        "sudo",
        "-n",
        "/usr/sbin/networksetup",
        "-setdnsservers",
        snapshot.service,
        *snapshot.replay_args,
    ]
    restore = _run(cmd, timeout=20)
    evidence["restore"] = _serialize_command(restore)
    if not restore.success:
        messages.append(
            (
                Severity.ERROR,
                f"CRITICAL: Failed to restore the exact DNS snapshot for {snapshot.service}; "
                "no alternate service was guessed or mutated.",
            )
        )
        return StepResult(False, False, messages, evidence)

    flush = _run(["dscacheutil", "-flushcache"], timeout=5)
    evidence["flush"] = _serialize_command(flush)
    observed, observed_evidence = capture_network_service_dns_snapshot(snapshot.service)
    evidence["observed_after_restore"] = observed_evidence
    if observed != snapshot:
        messages.append(
            (
                Severity.ERROR,
                "CRITICAL: DNS rollback command completed but exact verification failed for "
                f"{snapshot.service}; no alternate service was guessed or mutated.",
            )
        )
        return StepResult(False, True, messages, evidence)

    messages.append(
        (
            Severity.INFO,
            f"Restored and verified the exact DNS snapshot for {snapshot.service}.",
        )
    )
    return StepResult(True, True, messages, evidence)


def _dns_resolver_interfaces(scutil_dns_output: str) -> tuple[list[str], bool]:
    resolver_interfaces: list[str] = []
    in_resolver = False
    saw_resolver = False
    parseable = True
    for raw_line in scutil_dns_output.splitlines():
        stripped = raw_line.strip()
        if stripped.lower().startswith("dns configuration"):
            in_resolver = False
            continue
        if re.fullmatch(r"resolver #\d+", stripped):
            saw_resolver = True
            in_resolver = True
            continue
        if stripped.lower().startswith("resolver #"):
            parseable = False
            in_resolver = False
            continue
        if not in_resolver:
            continue
        if_index_match = re.fullmatch(
            r"if_index\s*:\s*\d+\s*\(([A-Za-z0-9_.:-]+)\)",
            stripped,
            re.IGNORECASE,
        )
        if if_index_match:
            interface = if_index_match.group(1)
            if interface not in resolver_interfaces:
                resolver_interfaces.append(interface)
            continue
        if stripped.lower().startswith("if_index"):
            parseable = False
            continue
        interface_match = re.fullmatch(
            r"interface\s*:\s*([A-Za-z0-9_.:-]+)",
            stripped,
            re.IGNORECASE,
        )
        if interface_match:
            interface = interface_match.group(1)
            if interface not in resolver_interfaces:
                resolver_interfaces.append(interface)
            continue
        if stripped.lower().startswith("interface"):
            parseable = False

    return resolver_interfaces, saw_resolver and parseable


def validate_tunnel_dns_mutation_safety() -> dict[str, Any]:
    result = _run(["scutil", "--dns"], timeout=10)
    evidence: dict[str, Any] = {"scutil_dns": _serialize_command(result)}
    if not result.success:
        evidence.update(
            {
                "success": False,
                "failure": "scutil_dns_unavailable",
                "resolver_interfaces": [],
                "active_tunnel_dns_interfaces": [],
            }
        )
        return evidence

    resolver_interfaces, parseable = _dns_resolver_interfaces(result.stdout)
    tunnel_pattern = re.compile(r"^(?:utun|tun|tap|ppp|ipsec)\d*$", re.IGNORECASE)
    tunnel_interfaces = [
        interface for interface in resolver_interfaces if tunnel_pattern.fullmatch(interface)
    ]
    evidence.update(
        {
            "success": parseable and not tunnel_interfaces,
            "resolver_interfaces": resolver_interfaces,
            "active_tunnel_dns_interfaces": tunnel_interfaces,
        }
    )
    if not parseable:
        evidence["failure"] = "scutil_dns_unparseable"
    elif tunnel_interfaces:
        evidence["failure"] = "active_tunnel_dns"
    return evidence


def validate_scoped_dns_mutation_safety() -> dict[str, Any]:
    """Compatibility wrapper for callers using the former scoped-only guard name."""

    return validate_tunnel_dns_mutation_safety()


def active_network_service_name() -> str | None:
    route = _run(["route", "-n", "get", "default"], timeout=10)
    if not route.success:
        return None
    interface = None
    for line in route.stdout.splitlines():
        if "interface:" in line:
            interface = line.split(":", 1)[1].strip()
            break
    if not interface:
        return None

    service_order = _run(["networksetup", "-listnetworkserviceorder"], timeout=10)
    if not service_order.success:
        return None
    service: str | None = None
    disabled = False
    matching_services: list[str] = []
    for line in service_order.stdout.splitlines():
        stripped = line.strip()
        service_match = re.match(r"^\((\*|\d+)\)\s+(.+)$", stripped)
        if service_match:
            disabled = service_match.group(1) == "*"
            service = service_match.group(2).strip()
            continue
        device_match = re.search(r"Device:\s*([^)]+)\)", stripped)
        if service and not disabled and device_match and device_match.group(1).strip() == interface:
            matching_services.append(service)
    return matching_services[0] if len(matching_services) == 1 else None


def capture_network_service_dns_snapshot(
    service: str,
) -> tuple[NetworkServiceDNSSnapshot | None, dict[str, Any]]:
    evidence: dict[str, Any] = {"service": service}
    if not service:
        evidence["failure"] = "empty_service"
        return None, evidence

    result = _run(["networksetup", "-getdnsservers", service], timeout=10)
    evidence["read"] = _serialize_command(result)
    if not result.success:
        evidence["failure"] = "read_failed"
        return None, evidence

    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if len(lines) == 1 and "There aren't any DNS Servers set" in lines[0]:
        snapshot = NetworkServiceDNSSnapshot(service=service, servers=())
        evidence.update({"success": True, "servers": [], "automatic": True})
        return snapshot, evidence
    if not lines:
        evidence["failure"] = "empty_or_unrecognized_output"
        return None, evidence

    servers: list[str] = []
    for candidate in lines:
        try:
            servers.append(str(ipaddress.ip_address(candidate)))
        except ValueError:
            evidence["failure"] = "unsafe_or_unrecognized_output"
            evidence["unrecognized_line"] = candidate
            return None, evidence

    snapshot = NetworkServiceDNSSnapshot(service=service, servers=tuple(servers))
    evidence.update({"success": True, "servers": servers, "automatic": False})
    return snapshot, evidence


def configured_dns_servers(service: str) -> list[str]:
    result = _run(["networksetup", "-getdnsservers", service], timeout=10)
    if not result.success or "There aren't any DNS Servers set" in result.stdout:
        return []
    servers: list[str] = []
    for line in result.stdout.splitlines():
        candidate = line.strip()
        try:
            servers.append(str(ipaddress.ip_address(candidate)))
        except ValueError:
            continue
    return servers


def docker_context() -> str | None:
    result = _run(["docker", "context", "show"], timeout=10)
    return result.stdout.strip() if result.success and result.stdout.strip() else None


def docker_command(args: list[str], context: str | None = None) -> list[str]:
    cmd = ["docker"]
    if context:
        cmd.extend(["--context", context])
    cmd.extend(args)
    return cmd


def legacy_container_contexts() -> list[str]:
    contexts: list[str] = []
    for candidate in (docker_context(), "colima", "default"):
        if candidate and candidate not in contexts:
            contexts.append(candidate)
    return contexts


def docker_ps_names(all_containers: bool) -> list[str]:
    cmd = docker_command(["ps"])
    if all_containers:
        cmd.append("-a")
    cmd.extend(["--format", "{{.Names}}"])
    result = _run(cmd, timeout=10)
    if not result.success:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def colima_status() -> dict[str, Any]:
    result = _run(["colima", "status", "--json"], timeout=20)
    if not result.success or not result.stdout:
        return {"running": False, "ip_address": None}
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"running": False, "ip_address": None}
    ip_address = data.get("ip_address")
    # Colima 0.8.4 returns a successful runtime descriptor with no ``status``
    # field. A successful command plus its live IP/socket descriptor is the
    # authoritative running signal; requiring the removed field caused the
    # false "Colima unavailable" degradation notification.
    running = data.get("status") in {"Running", "running"} or bool(
        ip_address and data.get("docker_socket")
    )
    return {
        "running": running,
        "ip_address": ip_address,
        "raw": data,
    }


def build_colima_start_command(colima_cfg: dict[str, Any]) -> list[str]:
    cmd = ["colima", "start", "--network-address"]
    if vm_arch := colima_cfg.get("vm_arch"):
        cmd.extend(["--arch", str(vm_arch)])
    if vm_type := colima_cfg.get("vm_type"):
        cmd.extend(["--vm-type", str(vm_type)])
        if vm_type == "vz" and colima_cfg.get("vz_rosetta", False):
            cmd.append("--vz-rosetta")
    if cpu := colima_cfg.get("cpu"):
        cmd.extend(["--cpu", str(cpu)])
    if memory := colima_cfg.get("memory"):
        cmd.extend(["--memory", str(memory)])
    if disk := colima_cfg.get("disk"):
        cmd.extend(["--disk", str(disk)])
    return cmd


def dnscrypt_proxy_version(binary: Path | str | None = None) -> str | None:
    target = str(binary) if binary is not None else (shutil.which("dnscrypt-proxy") or "")
    if not target:
        return None
    result = _run([target, "-version"], timeout=10)
    if not result.success:
        return None
    match = re.search(r"\b([0-9]+\.[0-9]+\.[0-9]+)\b", result.stdout)
    return match.group(1) if match else None


def coredns_version(binary: Path | str | None = None) -> str | None:
    target = str(binary) if binary is not None else (shutil.which("coredns") or "")
    if not target:
        return None
    result = _run([target, "-version"], timeout=10)
    if not result.success:
        return None
    match = re.search(r"\bCoreDNS-([0-9]+\.[0-9]+\.[0-9]+)\b", result.stdout)
    return match.group(1) if match else None


def validate_dnscrypt_proxy_binary(path: Path) -> dict[str, Any]:
    evidence: dict[str, Any] = {"success": False, "path": str(path)}
    if not path.is_absolute():
        evidence["error"] = "binary path is not absolute"
        return evidence
    try:
        resolved = path.resolve(strict=True)
        path_stat = path.lstat()
        target_stat = resolved.stat()
    except OSError as exc:
        evidence["error"] = f"{type(exc).__name__}: {exc}"
        return evidence

    evidence["resolved_path"] = str(resolved)
    evidence["is_symlink"] = stat.S_ISLNK(path_stat.st_mode)
    if not stat.S_ISREG(target_stat.st_mode):
        evidence["error"] = "resolved binary is not a regular file"
        return evidence
    if not os.access(resolved, os.X_OK):
        evidence["error"] = "resolved binary is not executable"
        return evidence
    if target_stat.st_uid not in {0, os.getuid()}:
        evidence["error"] = f"resolved binary has unexpected owner uid {target_stat.st_uid}"
        return evidence
    if target_stat.st_mode & stat.S_IWOTH:
        evidence["error"] = "resolved binary is world-writable"
        return evidence

    evidence["success"] = True
    return evidence


def brew_available() -> bool:
    return shutil.which("brew") is not None


def is_brew_formula_installed(formula: str) -> bool:
    if not brew_available():
        return False
    result = _run(["brew", "list", "--formula", formula], timeout=20)
    return result.success


def render_launch_agent(settings: DNSSettings, dnscrypt_proxy_bin: Path) -> str:
    template = Environment(autoescape=True).from_string(
        LAUNCH_AGENT_TEMPLATE.read_text(encoding="utf-8")
    )
    rendered = template.render(
        DNSCRYPT_PROXY_BIN=str(dnscrypt_proxy_bin),
        CONFIG_PATH=str(settings.dnscrypt_proxy_config_path),
        LOG_PATH=str(LAUNCH_AGENT_LOG),
    )
    return f"{rendered.rstrip()}\n"


def render_dnscrypt_proxy_config(settings: DNSSettings) -> str:
    template = Template(DNSCRYPT_PROXY_CONFIG_TEMPLATE.read_text(encoding="utf-8"))
    rendered = template.render(
        LISTEN_ADDRESS=json.dumps(
            f"{settings.dnscrypt_proxy_address}:{settings.dnscrypt_proxy_port}"
        ),
        LOG_FILE=json.dumps(str(DNSCRYPT_PROXY_LOG)),
    )
    return f"{rendered.rstrip()}\n"


def render_coredns_config(settings: DNSSettings, listen_port: int | None = None) -> str:
    template = Template(COREDNS_CONFIG_TEMPLATE.read_text(encoding="utf-8"))
    rendered = template.render(
        LISTEN_ADDRESS=settings.coredns_address,
        LISTEN_PORT=settings.coredns_port if listen_port is None else listen_port,
        PIHOLE_UPSTREAM=f"{settings.resolver_ip}:53",
        DNSCRYPT_UPSTREAM=(f"{settings.dnscrypt_proxy_address}:{settings.dnscrypt_proxy_port}"),
    )
    return f"{rendered.rstrip()}\n"


def render_coredns_launch_agent(settings: DNSSettings, coredns_bin: Path) -> str:
    template = Environment(autoescape=True).from_string(
        COREDNS_LAUNCH_AGENT_TEMPLATE.read_text(encoding="utf-8")
    )
    rendered = template.render(
        COREDNS_BIN=str(coredns_bin),
        CONFIG_PATH=str(settings.coredns_config_path),
        LOG_PATH=str(COREDNS_LOG),
    )
    return f"{rendered.rstrip()}\n"


def _normalized_managed_path(path: Path) -> Path:
    expanded = path.expanduser()
    if not expanded.is_absolute():
        raise RuntimeError(f"Refusing non-absolute managed path: {path}")
    # Do not use Path.resolve() here: following symlinks before the component
    # checks below would defeat the refusal boundary.
    normalized = Path(os.path.abspath(expanded))  # noqa: PTH100
    try:
        normalized.relative_to(MANAGED_HOME)
    except ValueError as exc:
        raise RuntimeError(f"Refusing managed path outside {MANAGED_HOME}: {normalized}") from exc
    return normalized


def ensure_safe_managed_parent(path: Path, leaf_mode: int | None = None) -> None:
    target = _normalized_managed_path(path)
    home = MANAGED_HOME
    if home.is_symlink():
        raise RuntimeError(f"Refusing symlinked managed home: {home}")
    try:
        home_stat = home.stat()
    except OSError as exc:
        raise RuntimeError(f"Cannot inspect managed home {home}: {exc}") from exc
    if home_stat.st_uid != os.getuid():
        raise RuntimeError(f"Managed home has unexpected owner uid {home_stat.st_uid}: {home}")

    current = home
    for part in target.parent.relative_to(home).parts:
        current /= part
        if current.is_symlink():
            raise RuntimeError(f"Refusing symlinked managed directory: {current}")
        if current.exists():
            current_stat = current.stat()
            if not stat.S_ISDIR(current_stat.st_mode):
                raise RuntimeError(f"Managed parent component is not a directory: {current}")
            if current_stat.st_uid != os.getuid():
                raise RuntimeError(
                    f"Managed directory has unexpected owner uid {current_stat.st_uid}: {current}"
                )
            continue
        current.mkdir(mode=0o700)
    if leaf_mode is not None:
        target.parent.chmod(leaf_mode)


def read_managed_text(path: Path) -> str | None:
    target = _normalized_managed_path(path)
    if target.is_symlink():
        raise RuntimeError(f"Refusing symlinked managed file: {target}")
    if not target.exists():
        return None
    target_stat = target.lstat()
    if not stat.S_ISREG(target_stat.st_mode):
        raise RuntimeError(f"Managed path is not a regular file: {target}")
    if target_stat.st_uid != os.getuid():
        raise RuntimeError(f"Managed file has unexpected owner uid {target_stat.st_uid}: {target}")
    return target.read_text(encoding="utf-8")


def atomic_write_managed(path: Path, content: str, mode: int) -> bool:
    target = _normalized_managed_path(path)
    ensure_safe_managed_parent(target)
    previous = read_managed_text(target)
    current_mode = stat.S_IMODE(target.lstat().st_mode) if target.exists() else None
    if previous == content and current_mode == mode:
        return False

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            os.fchmod(temp_file.fileno(), mode)
            temp_file.write(content)
            temp_file.flush()
            os.fsync(temp_file.fileno())

        if target.is_symlink():
            raise RuntimeError(f"Refusing symlinked managed file during replace: {target}")
        temp_path.replace(target)
        temp_path = None
        directory_fd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return True


def _remove_managed_file(path: Path) -> None:
    target = _normalized_managed_path(path)
    if target.is_symlink():
        raise RuntimeError(f"Refusing to remove symlinked managed file: {target}")
    if not target.exists():
        return
    target_stat = target.lstat()
    if not stat.S_ISREG(target_stat.st_mode) or target_stat.st_uid != os.getuid():
        raise RuntimeError(f"Refusing to remove unsafe managed file: {target}")
    target.unlink()


def validate_dnscrypt_proxy_config(
    binary: Path,
    content: str,
    directory: Path,
) -> dict[str, Any]:
    evidence: dict[str, Any] = {"success": False}
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".dnscrypt-proxy.check.",
            suffix=".toml",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            os.fchmod(temp_file.fileno(), 0o600)
            temp_file.write(content)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        check = _run([str(binary), "-check", "-config", str(temp_path)], timeout=30)
        evidence["command"] = _serialize_command(check)
        evidence["success"] = check.success
    except OSError as exc:
        evidence["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return evidence


def validate_coredns_config(
    binary: Path,
    content: str,
    directory: Path,
) -> dict[str, Any]:
    """Validate both the failover contract and CoreDNS' ability to start it.

    The startup check uses port 0, so validation never competes with the live
    listener on 15053.
    """

    evidence: dict[str, Any] = {"success": False}
    active_lines = [
        line.strip()
        for line in content.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    directives = {line.split()[0] for line in active_lines if line}
    required_lines = {
        "policy sequential",
        "force_tcp",
        "max_fails 1",
        "health_check 1s",
        "failfast_all_unhealthy_upstreams",
        "max_connect_attempts 1",
        "read_timeout 1s",
        "expire 10s",
    }
    forward_lines = [line for line in active_lines if line.startswith("forward ")]
    evidence["active_lines"] = active_lines

    if len(forward_lines) != 1:
        evidence["error"] = "expected exactly one forward directive"
        return evidence
    if not re.fullmatch(
        r"forward \. 192\.168\.64\.2:53 \{",
        forward_lines[0],
    ):
        evidence["error"] = "user front must forward only to canonical Pi-hole"
        return evidence
    if not required_lines.issubset(set(active_lines)):
        evidence["error"] = "required transport-failover settings are missing"
        return evidence
    if directives.intersection({"next", "cache", "failover"}):
        evidence["error"] = "next, cache, and RCODE failover directives are forbidden"
        return evidence
    expected_active_lines = [
        ".:15053 {",
        "bind 127.0.0.1",
        "errors",
        "forward . 192.168.64.2:53 {",
        "policy sequential",
        "force_tcp",
        "max_fails 1",
        "health_check 1s",
        "failfast_all_unhealthy_upstreams",
        "max_connect_attempts 1",
        "read_timeout 1s",
        "expire 10s",
        "}",
        "}",
    ]
    if active_lines != expected_active_lines:
        evidence["error"] = "CoreDNS config does not exactly match the canonical minimal contract"
        return evidence

    validation_content, substitutions = re.subn(
        r"(?m)^\s*\.\:[0-9]+\s*\{",
        ".:0 {",
        content,
        count=1,
    )
    if substitutions != 1:
        evidence["error"] = "expected one explicit listener port"
        return evidence

    temp_path: Path | None = None
    process: subprocess.Popen[str] | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".coredns.check.",
            suffix=".Corefile",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            os.fchmod(temp_file.fileno(), 0o600)
            temp_file.write(validation_content)
            temp_file.flush()
            os.fsync(temp_file.fileno())

        command = [str(binary), "-conf", str(temp_path), "-quiet"]
        evidence["command"] = command
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.35)
        early_returncode = process.poll()
        evidence["early_returncode"] = early_returncode
        if early_returncode is not None:
            stdout, stderr = process.communicate(timeout=3)
            evidence["stdout"] = (stdout or "").strip()
            evidence["stderr"] = (stderr or "").strip()
            evidence["error"] = "CoreDNS exited during ephemeral startup validation"
            return evidence

        process.terminate()
        stdout, stderr = process.communicate(timeout=3)
        evidence["stdout"] = (stdout or "").strip()
        evidence["stderr"] = (stderr or "").strip()
        evidence["returncode_after_terminate"] = process.returncode
        evidence["success"] = True
    except (OSError, subprocess.TimeoutExpired) as exc:
        evidence["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            with suppress(subprocess.TimeoutExpired):
                process.communicate(timeout=3)
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return evidence


def validate_launch_agent_content(
    settings: DNSSettings,
    binary: Path,
    content: str,
) -> dict[str, Any]:
    evidence: dict[str, Any] = {"success": False}
    try:
        payload = plistlib.loads(content.encode("utf-8"))
    except (plistlib.InvalidFileException, ValueError) as exc:
        evidence["error"] = f"{type(exc).__name__}: {exc}"
        return evidence

    expected_arguments = [
        str(binary),
        "-config",
        str(settings.dnscrypt_proxy_config_path),
        "-logfile-truncate",
    ]
    evidence["label"] = payload.get("Label")
    evidence["program_arguments"] = payload.get("ProgramArguments")
    evidence["success"] = (
        payload.get("Label") == LAUNCH_AGENT_LABEL
        and payload.get("ProgramArguments") == expected_arguments
        and payload.get("RunAtLoad") is True
        and payload.get("KeepAlive") is True
        and payload.get("StandardOutPath") == str(LAUNCH_AGENT_LOG)
        and payload.get("StandardErrorPath") == str(LAUNCH_AGENT_LOG)
    )
    if not evidence["success"]:
        evidence["error"] = (
            "LaunchAgent content does not match the canonical DNSCrypt Proxy contract"
        )
    return evidence


def validate_coredns_launch_agent_content(
    settings: DNSSettings,
    binary: Path,
    content: str,
) -> dict[str, Any]:
    evidence: dict[str, Any] = {"success": False}
    try:
        payload = plistlib.loads(content.encode("utf-8"))
    except (plistlib.InvalidFileException, ValueError) as exc:
        evidence["error"] = f"{type(exc).__name__}: {exc}"
        return evidence

    expected_arguments = [str(binary), "-conf", str(settings.coredns_config_path)]
    evidence["label"] = payload.get("Label")
    evidence["program_arguments"] = payload.get("ProgramArguments")
    evidence["success"] = (
        payload.get("Label") == COREDNS_LABEL
        and payload.get("ProgramArguments") == expected_arguments
        and payload.get("RunAtLoad") is True
        and payload.get("KeepAlive") is True
        and payload.get("ProcessType") == "Background"
        and payload.get("ThrottleInterval") == 5
        and payload.get("StandardOutPath") == str(COREDNS_LOG)
        and payload.get("StandardErrorPath") == str(COREDNS_LOG)
    )
    if not evidence["success"]:
        evidence["error"] = "LaunchAgent content does not match the canonical CoreDNS contract"
    return evidence


def rollback_dnscrypt_proxy_files(
    settings: DNSSettings,
    previous_config: str | None,
    previous_plist: str | None,
    *,
    restore_agent: bool | None = None,
) -> dict[str, Any]:
    evidence: dict[str, Any] = {"success": False}
    bootout = _run(
        ["launchctl", "bootout", f"gui/{os.getuid()}", str(LAUNCH_AGENT_PATH)],
        timeout=15,
    )
    evidence["bootout"] = _serialize_command(bootout)
    try:
        if previous_config is None:
            _remove_managed_file(settings.dnscrypt_proxy_config_path)
        else:
            atomic_write_managed(
                settings.dnscrypt_proxy_config_path,
                previous_config,
                mode=0o600,
            )
        if previous_plist is None:
            _remove_managed_file(LAUNCH_AGENT_PATH)
        else:
            atomic_write_managed(LAUNCH_AGENT_PATH, previous_plist, mode=0o644)
    except (OSError, RuntimeError) as exc:
        evidence["error"] = f"{type(exc).__name__}: {exc}"
        return evidence

    should_restore_agent = previous_plist is not None if restore_agent is None else restore_agent
    if should_restore_agent and previous_plist is not None:
        bootstrap = _run(
            ["launchctl", "bootstrap", f"gui/{os.getuid()}", str(LAUNCH_AGENT_PATH)],
            timeout=15,
        )
        evidence["bootstrap"] = _serialize_command(bootstrap)
        evidence["success"] = bootstrap.success
        return evidence

    evidence["success"] = True
    return evidence


def rollback_coredns_files(
    settings: DNSSettings,
    previous_config: str | None,
    previous_plist: str | None,
    *,
    restore_canonical: bool = False,
    provisional_plist: str | None = None,
    restore_provisional: bool = False,
) -> dict[str, Any]:
    evidence: dict[str, Any] = {"success": False}
    bootout = _run(
        ["launchctl", "bootout", f"gui/{os.getuid()}", str(COREDNS_LAUNCH_AGENT_PATH)],
        timeout=15,
    )
    evidence["bootout"] = _serialize_command(bootout)
    if restore_provisional:
        provisional_bootout = _run(
            [
                "launchctl",
                "bootout",
                f"gui/{os.getuid()}",
                str(PROVISIONAL_COREDNS_LAUNCH_AGENT_PATH),
            ],
            timeout=15,
        )
        evidence["provisional_bootout"] = _serialize_command(provisional_bootout)
    try:
        if previous_config is None:
            _remove_managed_file(settings.coredns_config_path)
        else:
            atomic_write_managed(settings.coredns_config_path, previous_config, mode=0o600)
        if previous_plist is None:
            _remove_managed_file(COREDNS_LAUNCH_AGENT_PATH)
        else:
            atomic_write_managed(COREDNS_LAUNCH_AGENT_PATH, previous_plist, mode=0o644)
        if provisional_plist is not None:
            atomic_write_managed(
                PROVISIONAL_COREDNS_LAUNCH_AGENT_PATH,
                provisional_plist,
                mode=0o644,
            )
    except (OSError, RuntimeError) as exc:
        evidence["error"] = f"{type(exc).__name__}: {exc}"
        return evidence

    restore_commands: list[dict[str, Any]] = []
    if restore_provisional and provisional_plist is not None:
        bootstrap = _run(
            [
                "launchctl",
                "bootstrap",
                f"gui/{os.getuid()}",
                str(PROVISIONAL_COREDNS_LAUNCH_AGENT_PATH),
            ],
            timeout=15,
        )
        restore_commands.append(_serialize_command(bootstrap))
        if not bootstrap.success:
            evidence["restore_commands"] = restore_commands
            evidence["error"] = "failed to restore provisional CoreDNS agent"
            return evidence
    elif restore_canonical and previous_plist is not None:
        bootstrap = _run(
            [
                "launchctl",
                "bootstrap",
                f"gui/{os.getuid()}",
                str(COREDNS_LAUNCH_AGENT_PATH),
            ],
            timeout=15,
        )
        restore_commands.append(_serialize_command(bootstrap))
        if not bootstrap.success:
            evidence["restore_commands"] = restore_commands
            evidence["error"] = "failed to bootstrap previous canonical CoreDNS agent"
            return evidence

    evidence["restore_commands"] = restore_commands
    evidence["success"] = True
    return evidence


def launch_agent_loaded(label: str) -> bool:
    result = _run(
        ["launchctl", "print", f"gui/{os.getuid()}/{label}"],
        timeout=10,
    )
    return result.success


def launch_agent_running(label: str = LAUNCH_AGENT_LABEL) -> bool:
    result = _run(
        ["launchctl", "print", f"gui/{os.getuid()}/{label}"],
        timeout=10,
    )
    return result.success and "state = running" in result.stdout


def reload_launch_agent(
    label: str = LAUNCH_AGENT_LABEL,
    path: Path | None = None,
) -> dict[str, Any]:
    launch_path = LAUNCH_AGENT_PATH if path is None else path
    unload = _run(
        ["launchctl", "bootout", f"gui/{os.getuid()}", str(launch_path)],
        timeout=15,
    )
    load = _run(
        ["launchctl", "bootstrap", f"gui/{os.getuid()}", str(launch_path)],
        timeout=15,
    )
    return {
        "success": load.success,
        "label": label,
        "unload": _serialize_command(unload),
        "load": _serialize_command(load),
    }


def retire_provisional_coredns_agent(dry_run: bool = False) -> StepResult:
    loaded = launch_agent_loaded(PROVISIONAL_COREDNS_LABEL)
    path_present = PROVISIONAL_COREDNS_LAUNCH_AGENT_PATH.exists()
    evidence: dict[str, Any] = {
        "label": PROVISIONAL_COREDNS_LABEL,
        "loaded_before": loaded,
        "plist_present_before": path_present,
    }
    messages: list[tuple[Severity, str]] = []
    if not loaded and not path_present:
        return StepResult(True, False, messages, evidence)
    if dry_run:
        messages.append(
            (Severity.INFO, f"Would retire provisional CoreDNS agent {PROVISIONAL_COREDNS_LABEL}.")
        )
        return StepResult(True, True, messages, evidence)

    if loaded:
        bootout = _run(
            [
                "launchctl",
                "bootout",
                f"gui/{os.getuid()}/{PROVISIONAL_COREDNS_LABEL}",
            ],
            timeout=15,
        )
        evidence["bootout"] = _serialize_command(bootout)
        for _ in range(20):
            if not launch_agent_loaded(PROVISIONAL_COREDNS_LABEL):
                break
            time.sleep(0.25)
        else:
            messages.append(
                (
                    Severity.ERROR,
                    f"Could not retire provisional CoreDNS agent "
                    f"{PROVISIONAL_COREDNS_LABEL} within five seconds.",
                )
            )
            return StepResult(False, False, messages, evidence)

    try:
        if path_present:
            _remove_managed_file(PROVISIONAL_COREDNS_LAUNCH_AGENT_PATH)
    except (OSError, RuntimeError) as exc:
        evidence["remove_error"] = f"{type(exc).__name__}: {exc}"
        messages.append(
            (
                Severity.ERROR,
                f"Could not remove provisional CoreDNS plist: {exc}",
            )
        )
        return StepResult(False, loaded, messages, evidence)

    evidence["loaded_after"] = launch_agent_loaded(PROVISIONAL_COREDNS_LABEL)
    evidence["plist_present_after"] = PROVISIONAL_COREDNS_LAUNCH_AGENT_PATH.exists()
    messages.append(
        (Severity.INFO, f"Retired provisional CoreDNS agent {PROVISIONAL_COREDNS_LABEL}.")
    )
    return StepResult(True, True, messages, evidence)


def launch_agent_identity(settings: DNSSettings, binary: Path) -> dict[str, Any]:
    result = _run(
        ["launchctl", "print", f"gui/{os.getuid()}/{LAUNCH_AGENT_LABEL}"],
        timeout=10,
    )
    expected_program = f"program = {binary}"
    expected_config = str(settings.dnscrypt_proxy_config_path)
    evidence = {
        "success": False,
        "command": _serialize_command(result),
        "expected_program": str(binary),
        "expected_config": expected_config,
    }
    if not result.success:
        evidence["error"] = "LaunchAgent is not loaded"
        return evidence

    evidence["state_running"] = "state = running" in result.stdout
    evidence["program_matches"] = expected_program in result.stdout
    evidence["config_matches"] = (
        "-config" in result.stdout
        and expected_config in result.stdout
        and "-logfile-truncate" in result.stdout
    )
    evidence["success"] = bool(
        evidence["state_running"] and evidence["program_matches"] and evidence["config_matches"]
    )
    if not evidence["success"]:
        evidence["error"] = "Loaded LaunchAgent identity does not match DNSCrypt Proxy"
    return evidence


def coredns_launch_agent_identity(settings: DNSSettings, binary: Path) -> dict[str, Any]:
    result = _run(
        ["launchctl", "print", f"gui/{os.getuid()}/{COREDNS_LABEL}"],
        timeout=10,
    )
    expected_program = f"program = {binary}"
    expected_config = str(settings.coredns_config_path)
    evidence = {
        "success": False,
        "command": _serialize_command(result),
        "expected_program": str(binary),
        "expected_config": expected_config,
    }
    if not result.success:
        evidence["error"] = "CoreDNS LaunchAgent is not loaded"
        return evidence

    evidence["state_running"] = "state = running" in result.stdout
    evidence["program_matches"] = expected_program in result.stdout
    evidence["config_matches"] = "-conf" in result.stdout and expected_config in result.stdout
    evidence["success"] = bool(
        evidence["state_running"] and evidence["program_matches"] and evidence["config_matches"]
    )
    if not evidence["success"]:
        evidence["error"] = "Loaded LaunchAgent identity does not match CoreDNS"
    return evidence


def dnscrypt_proxy_listener_healthy(settings: DNSSettings) -> bool:
    udp = _run(
        [
            "dig",
            f"@{settings.dnscrypt_proxy_address}",
            "-p",
            str(settings.dnscrypt_proxy_port),
            "example.com",
            "+short",
        ],
        timeout=15,
    )
    tcp = _run(
        [
            "dig",
            "+tcp",
            f"@{settings.dnscrypt_proxy_address}",
            "-p",
            str(settings.dnscrypt_proxy_port),
            "example.com",
            "+short",
        ],
        timeout=15,
    )
    dnssec = _run(
        [
            "dig",
            f"@{settings.dnscrypt_proxy_address}",
            "-p",
            str(settings.dnscrypt_proxy_port),
            "dnssec-failed.org",
            "+dnssec",
        ],
        timeout=15,
    )
    return (
        _successful_dns_answer(udp) and _successful_dns_answer(tcp) and "SERVFAIL" in dnssec.stdout
    )


def wait_for_dnscrypt_proxy_health(settings: DNSSettings, timeout_seconds: int = 10) -> bool:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        if dnscrypt_proxy_listener_healthy(settings):
            return True
        time.sleep(0.5)
    return False


def coredns_listener_healthy(settings: DNSSettings) -> bool:
    udp = _run(
        [
            "dig",
            f"@{settings.coredns_address}",
            "-p",
            str(settings.coredns_port),
            "example.com",
            "+short",
        ],
        timeout=15,
    )
    tcp = _run(
        [
            "dig",
            "+tcp",
            f"@{settings.coredns_address}",
            "-p",
            str(settings.coredns_port),
            "example.com",
            "+short",
        ],
        timeout=15,
    )
    return _successful_dns_answer(udp) and _successful_dns_answer(tcp)


def wait_for_coredns_health(settings: DNSSettings, timeout_seconds: int = 10) -> bool:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        if coredns_listener_healthy(settings):
            return True
        time.sleep(0.5)
    return False


def remove_legacy_containers(
    dry_run: bool = False,
    container_names: tuple[str, ...] = LEGACY_CONTAINERS,
) -> StepResult:
    messages: list[tuple[Severity, str]] = []
    states, evidence = capture_legacy_container_states(container_names)
    changed = False

    for context in evidence["contexts"]:
        if context["list_success"]:
            continue
        severity = Severity.ERROR if context["active"] else Severity.WARNING
        messages.append(
            (
                severity,
                f"Could not inspect {'active' if context['active'] else 'inactive'} Docker "
                f"context {context['context']} for legacy DNS containers.",
            )
        )
    if any(level is Severity.ERROR for level, _message in messages):
        return StepResult(False, changed, messages, evidence)

    unowned = [state for state in states if not state["owned"]]
    if unowned:
        messages.extend(
            (
                Severity.ERROR,
                f"Refusing to remove same-named container {state['name']} from "
                f"{state['context']}; its image is not a known NextLevelApex legacy image.",
            )
            for state in unowned
        )
        return StepResult(False, changed, messages, evidence)

    for state in states:
        name = str(state["name"])
        context = str(state["context"])
        if dry_run:
            messages.append(
                (
                    Severity.INFO,
                    f"Would remove owned legacy container {name} from Docker context {context}.",
                )
            )
            changed = True
            continue
        remove = _run(docker_command(["rm", "-f", name], context=context), timeout=60)
        evidence.setdefault("removals", []).append(_serialize_command(remove))
        if not remove.success:
            messages.append(
                (
                    Severity.ERROR,
                    f"Failed to remove owned legacy container {name} from Docker context {context}.",
                )
            )
            return StepResult(False, changed, messages, evidence)
        changed = True
        messages.append(
            (
                Severity.INFO,
                f"Removed owned legacy container {name} from Docker context {context}.",
            )
        )
    return StepResult(True, changed, messages, evidence)


def capture_legacy_container_states(
    container_names: tuple[str, ...],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Capture only sanitized identity and state for exact same-named containers."""

    states: list[dict[str, Any]] = []
    active_context = docker_context()
    contexts: list[str] = []
    for candidate in (active_context, "colima", "default"):
        if candidate and candidate not in contexts:
            contexts.append(candidate)
    evidence: dict[str, Any] = {"active_context": active_context, "contexts": []}
    for context in contexts:
        all_cmd = docker_command(["ps", "-a", "--format", "{{.Names}}"], context=context)
        all_result = _run(all_cmd, timeout=10)
        context_evidence = {
            "context": context,
            "active": context == active_context,
            "list_success": all_result.success,
            "all": _serialize_command(all_result),
        }
        evidence["contexts"].append(context_evidence)
        if not all_result.success:
            continue

        all_names = {line.strip() for line in all_result.stdout.splitlines() if line.strip()}
        for name in container_names:
            if name not in all_names:
                continue
            inspect_cmd = docker_command(["inspect", name], context=context)
            inspect_result = _run(inspect_cmd, timeout=20)
            state: dict[str, Any] = {
                "context": context,
                "name": name,
                "running": False,
                "owned": False,
            }
            if inspect_result.success:
                try:
                    payload = json.loads(inspect_result.stdout)
                    container = payload[0] if payload else {}
                except json.JSONDecodeError:
                    container = {}
                config = container.get("Config") or {}
                image = config.get("Image")
                state["image"] = image
                state["running"] = bool((container.get("State") or {}).get("Running"))
                state["owned"] = image in LEGACY_CONTAINER_IMAGES.get(name, set())
            else:
                state["inspection_error"] = True
            states.append(state)
    evidence["states"] = states
    return states, evidence


def suspend_legacy_dns_components(
    services: list[tuple[str, str]],
    containers: list[dict[str, Any]],
) -> dict[str, Any]:
    """Stop conflicts reversibly, retaining containers until replacement validation."""

    evidence: dict[str, Any] = {
        "success": False,
        "changed": False,
        "stopped_services": [],
        "stopped_containers": [],
        "commands": [],
    }
    for formula, label in services:
        stop = _run(["brew", "services", "stop", formula], timeout=60)
        evidence["commands"].append(_serialize_command(stop))
        if not stop.success:
            evidence["error"] = f"failed to stop Homebrew service {formula}"
            return evidence
        evidence["stopped_services"].append({"formula": formula, "label": label})
        evidence["changed"] = True

    for container in containers:
        if not container.get("running"):
            continue
        stop = _run(
            docker_command(
                ["stop", str(container["name"])],
                context=str(container["context"]),
            ),
            timeout=60,
        )
        evidence["commands"].append(_serialize_command(stop))
        if not stop.success:
            evidence["error"] = (
                f"failed to stop container {container['name']} in {container['context']}"
            )
            return evidence
        evidence["stopped_containers"].append(dict(container))
        evidence["changed"] = True

    evidence["success"] = True
    return evidence


def restore_legacy_dns_components(suspension: dict[str, Any]) -> dict[str, Any]:
    """Best-effort restoration of every component stopped by a failed transition."""

    evidence: dict[str, Any] = {"success": True, "commands": []}
    for service in reversed(suspension.get("stopped_services", [])):
        start = _run(["brew", "services", "start", str(service["formula"])], timeout=60)
        evidence["commands"].append(_serialize_command(start))
        evidence["success"] = evidence["success"] and start.success
    for container in reversed(suspension.get("stopped_containers", [])):
        start = _run(
            docker_command(
                ["start", str(container["name"])],
                context=str(container["context"]),
            ),
            timeout=60,
        )
        evidence["commands"].append(_serialize_command(start))
        evidence["success"] = evidence["success"] and start.success
    return evidence


def retire_captured_legacy_containers(
    containers: list[dict[str, Any]],
) -> dict[str, Any]:
    """Remove only the exact containers captured before the proven transition."""

    evidence: dict[str, Any] = {"success": True, "changed": False, "commands": []}
    for container in containers:
        remove = _run(
            docker_command(
                ["rm", "-f", str(container["name"])],
                context=str(container["context"]),
            ),
            timeout=60,
        )
        evidence["commands"].append(_serialize_command(remove))
        evidence["success"] = evidence["success"] and remove.success
        evidence["changed"] = evidence["changed"] or remove.success
    return evidence


def canonical_resolver_health(settings: DNSSettings) -> dict[str, Any]:
    udp = _run(
        [
            "dig",
            f"@{settings.system_resolver_ip}",
            "example.com",
            "+short",
            "+time=2",
            "+tries=1",
        ],
        timeout=5,
    )
    tcp = _run(
        [
            "dig",
            "+tcp",
            f"@{settings.system_resolver_ip}",
            "example.com",
            "+short",
            "+time=2",
            "+tries=1",
        ],
        timeout=5,
    )
    return {
        "success": udp.success
        and bool(udp.stdout.strip())
        and tcp.success
        and bool(tcp.stdout.strip()),
        "udp": _serialize_command(udp),
        "tcp": _serialize_command(tcp),
    }


def audit_noncanonical_dns_artifacts(home: Path | None = None) -> dict[str, Any]:
    backup_path = (
        LAUNCH_AGENT_BACKUP_PATH
        if home is None
        else home / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist.bak"
    )
    unbound_binary = shutil.which("unbound")
    unbound_formula_installed = is_brew_formula_installed("unbound")
    return {
        "success": not bool(unbound_binary or unbound_formula_installed or backup_path.exists()),
        "unbound": {
            "binary_path": unbound_binary,
            "formula_installed": unbound_formula_installed,
        },
        "launchagent_backup": {
            "path": str(backup_path),
            "exists": backup_path.exists(),
        },
    }


def append_noncanonical_dns_artifact_messages(
    messages: list[tuple[Severity, str]],
    audit: dict[str, Any],
) -> bool:
    success = True
    unbound = audit.get("unbound", {})
    if unbound.get("binary_path") or unbound.get("formula_installed"):
        success = False
        detail = unbound.get("binary_path") or "Homebrew formula"
        messages.append(
            (
                Severity.ERROR,
                f"Non-canonical drift: local Unbound remains installed ({detail}) even though the authoritative single-device DNS path does not use Unbound.",
            )
        )

    backup = audit.get("launchagent_backup", {})
    if backup.get("exists"):
        success = False
        messages.append(
            (
                Severity.ERROR,
                f"Non-authoritative drift: stale cloudflared LaunchAgent backup artifact remains at {backup.get('path')}.",
            )
        )

    if success:
        messages.append(
            (
                Severity.INFO,
                "No non-canonical local Unbound or backup LaunchAgent artifacts were detected.",
            )
        )
    return success


def audit_browser_dns_posture(home: Path | None = None) -> dict[str, Any]:
    base_home = home or Path.home()
    targets: list[dict[str, Any]] = []
    explicit_dns_overrides: list[dict[str, Any]] = []
    parse_errors: list[dict[str, Any]] = []
    audited_browsers: list[str] = []

    for browser, parts in CHROMIUM_BROWSER_SUPPORT_DIRS:
        target = inspect_chromium_browser_dns_posture(browser, base_home.joinpath(*parts))
        targets.append(target)
        if target["audited"]:
            audited_browsers.append(browser)
        explicit_dns_overrides.extend(target["explicit_dns_overrides"])
        parse_errors.extend(target["parse_errors"])

    firefox = inspect_firefox_browser_dns_posture(base_home.joinpath(*FIREFOX_PROFILE_DIR))
    targets.append(firefox)
    if firefox["audited"]:
        audited_browsers.append("Firefox")
    explicit_dns_overrides.extend(firefox["explicit_dns_overrides"])
    parse_errors.extend(firefox["parse_errors"])

    return {
        "success": not explicit_dns_overrides and not parse_errors,
        "audited_browsers": audited_browsers,
        "targets": targets,
        "explicit_dns_overrides": explicit_dns_overrides,
        "parse_errors": parse_errors,
    }


def inspect_chromium_browser_dns_posture(browser: str, root: Path) -> dict[str, Any]:
    target: dict[str, Any] = {
        "browser": browser,
        "kind": "chromium",
        "root": str(root),
        "audited": False,
        "profiles": [],
        "explicit_dns_overrides": [],
        "parse_errors": [],
    }
    if not root.exists():
        return target

    local_state_path = root / "Local State"
    if local_state_path.exists():
        target["audited"] = True
        local_state_evidence: dict[str, Any] = {
            "profile": "Local State",
            "file": str(local_state_path),
        }
        try:
            payload = json.loads(local_state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            local_state_evidence["error"] = f"{type(exc).__name__}: {exc}"
            target["parse_errors"].append(local_state_evidence)
        else:
            findings = extract_chromium_dns_findings(payload)
            if findings:
                override = {
                    "browser": browser,
                    "profile": "Local State",
                    "file": str(local_state_path),
                    "findings": findings,
                }
                local_state_evidence["explicit_dns_override"] = True
                local_state_evidence["findings"] = findings
                target["explicit_dns_overrides"].append(override)
            else:
                local_state_evidence["explicit_dns_override"] = False
        target["profiles"].append(local_state_evidence)

    for profile_dir in sorted(path for path in root.iterdir() if path.is_dir()):
        preference_files = [
            profile_dir / "Preferences",
            profile_dir / "Secure Preferences",
        ]
        for pref_path in preference_files:
            if not pref_path.exists():
                continue
            target["audited"] = True
            profile_evidence: dict[str, Any] = {
                "profile": profile_dir.name,
                "file": str(pref_path),
            }
            try:
                payload = json.loads(pref_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                profile_evidence["error"] = f"{type(exc).__name__}: {exc}"
                target["parse_errors"].append(profile_evidence)
                target["profiles"].append(profile_evidence)
                continue

            findings = extract_chromium_dns_findings(payload)

            if findings:
                override = {
                    "browser": browser,
                    "profile": profile_dir.name,
                    "file": str(pref_path),
                    "findings": findings,
                }
                profile_evidence["explicit_dns_override"] = True
                profile_evidence["findings"] = findings
                target["explicit_dns_overrides"].append(override)
            else:
                profile_evidence["explicit_dns_override"] = False

            target["profiles"].append(profile_evidence)

    return target


def extract_chromium_dns_findings(payload: dict[str, Any]) -> dict[str, Any]:
    findings: dict[str, Any] = {}
    dns_over_https = payload.get("dns_over_https")
    if chromium_doh_bypasses_system_resolver(dns_over_https):
        findings["dns_over_https"] = {"present": True, "value": "<redacted>"}
    async_dns = payload.get("async_dns")
    if chromium_dns_client_bypasses_system_resolver(async_dns):
        findings["async_dns"] = {"present": True, "value": "<redacted>"}
    built_in_dns_client = payload.get("built_in_dns_client")
    if chromium_dns_client_bypasses_system_resolver(built_in_dns_client):
        findings["built_in_dns_client"] = {"present": True, "value": "<redacted>"}
    return findings


def chromium_doh_bypasses_system_resolver(value: Any) -> bool:
    if value in (None, {}, "", False):
        return False
    if not isinstance(value, dict):
        return str(value).strip().lower() not in {"", "off", "false", "0"}

    mode = str(value.get("mode", "")).strip().lower()
    templates = value.get("templates")
    templates_configured = templates not in (None, "", [], {})
    return templates_configured or mode not in {"", "off"}


def chromium_dns_client_bypasses_system_resolver(value: Any) -> bool:
    if value in (None, {}, "", False, 0):
        return False
    if not isinstance(value, dict):
        return str(value).strip().lower() not in {"", "off", "disabled", "false", "0"}

    enabled = value.get("enabled")
    other_values = {
        key: item
        for key, item in value.items()
        if key != "enabled" and item not in (None, "", False, 0, [], {})
    }
    if enabled in (False, 0, "false", "off", "disabled") and not other_values:
        return False
    return enabled not in (None, False, 0, "false", "off", "disabled") or bool(other_values)


def inspect_firefox_browser_dns_posture(root: Path) -> dict[str, Any]:
    target: dict[str, Any] = {
        "browser": "Firefox",
        "kind": "firefox",
        "root": str(root),
        "audited": False,
        "profiles": [],
        "explicit_dns_overrides": [],
        "parse_errors": [],
    }
    if not root.exists():
        return target

    for profile_dir in sorted(path for path in root.iterdir() if path.is_dir()):
        preference_files = [profile_dir / "prefs.js", profile_dir / "user.js"]
        for pref_path in preference_files:
            if not pref_path.exists():
                continue
            target["audited"] = True
            profile_evidence: dict[str, Any] = {
                "profile": profile_dir.name,
                "file": str(pref_path),
            }
            try:
                contents = pref_path.read_text(encoding="utf-8", errors="ignore")
            except OSError as exc:
                profile_evidence["error"] = f"{type(exc).__name__}: {exc}"
                target["parse_errors"].append(profile_evidence)
                target["profiles"].append(profile_evidence)
                continue

            findings: dict[str, str] = {}
            for line in contents.splitlines():
                match = re.match(r'^user_pref\("([^"]+)",\s*(.+)\);$', line.strip())
                if not match:
                    continue
                key, _value = match.groups()
                if key.startswith("network.trr."):
                    findings[key] = "<redacted>"

            if findings:
                override = {
                    "browser": "Firefox",
                    "profile": profile_dir.name,
                    "file": str(pref_path),
                    "findings": findings,
                }
                profile_evidence["explicit_dns_override"] = True
                profile_evidence["findings"] = findings
                target["explicit_dns_overrides"].append(override)
            else:
                profile_evidence["explicit_dns_override"] = False

            target["profiles"].append(profile_evidence)

    return target


def append_browser_dns_posture_messages(
    messages: list[tuple[Severity, str]],
    audit: dict[str, Any],
) -> bool:
    success = True
    if audit.get("parse_errors"):
        success = False
        locations = ", ".join(
            f"{item.get('browser')}:{item.get('file')}" for item in audit["parse_errors"]
        )
        messages.append(
            (
                Severity.ERROR,
                f"Browser/app DNS posture audit could not parse one or more local preference files: {locations}.",
            )
        )

    if audit.get("explicit_dns_overrides"):
        success = False
        details = "; ".join(
            (
                f"{item.get('browser')} {item.get('profile')} "
                f"({Path(item.get('file', '')).name}) -> {', '.join(sorted(item.get('findings', {}).keys()))}"
            )
            for item in audit["explicit_dns_overrides"]
        )
        messages.append(
            (
                Severity.ERROR,
                f"Browser/app DNS posture drift: explicit DNS override settings were found in local browser profiles: {details}.",
            )
        )

    if success:
        audited = audit.get("audited_browsers", [])
        if audited:
            messages.append(
                (
                    Severity.INFO,
                    "Browser/app DNS posture audit found no explicit DNS override settings in: "
                    + ", ".join(audited)
                    + ".",
                )
            )
        else:
            messages.append(
                (
                    Severity.INFO,
                    "Browser/app DNS posture audit found no supported local browser profile stores to inspect.",
                )
            )
    return success


def ensure_pihole_password_file(settings: DNSSettings, *, rotate: bool = False) -> bool:
    """Ensure Pi-hole's secret file exists without exposing the password in argv."""

    stored_text = read_managed_text(PASSWORD_PATH)
    env_password = os.environ.get(settings.password_env_var, "").strip()
    if env_password:
        password = env_password
    elif rotate:
        password = secrets.token_urlsafe(32)
    elif stored_text and stored_text.strip():
        password = stored_text.strip()
    else:
        configured = settings.default_web_password.strip()
        if configured and configured not in {"CHANGE_THIS_PASSWORD_NOW", "changeme"}:
            password = configured
        else:
            password = secrets.token_urlsafe(24)

    return atomic_write_managed(PASSWORD_PATH, password, mode=0o600)


def wait_for_pihole_health(timeout_seconds: int = 60) -> bool:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        inspect = inspect_container(PIHOLE_CONTAINER, context=PIHOLE_DOCKER_CONTEXT)
        if inspect:
            state = inspect.get("State") or {}
            if state.get("Running") and ((state.get("Health") or {}).get("Status") == "healthy"):
                return True
        time.sleep(2)
    return False


def get_pihole_upstreams() -> set[str]:
    result = _run(
        docker_command(
            ["exec", PIHOLE_CONTAINER, "pihole-FTL", "--config", "dns.upstreams"],
            context=PIHOLE_DOCKER_CONTEXT,
        ),
        timeout=15,
    )
    if not result.success:
        return set()
    tokens = set(re.findall(r"[A-Za-z0-9_.:-]+(?:#[0-9]+)?", result.stdout))
    return {token for token in tokens if token}


def set_pihole_upstream(upstream: str) -> dict[str, Any]:
    result = _run(
        docker_command(
            [
                "exec",
                PIHOLE_CONTAINER,
                "bash",
                "-lc",
                f'. /usr/bin/bash_functions.sh; setFTLConfigValue dns.upstreams "[\\"{upstream}\\"]"',
            ],
            context=PIHOLE_DOCKER_CONTEXT,
        ),
        timeout=30,
    )
    return {"success": result.success, "command": _serialize_command(result)}


def validate_pihole_endpoints(settings: DNSSettings) -> dict[str, Any]:
    bridge_udp = _run(
        ["dig", f"@{settings.resolver_ip}", "example.com", "+short"],
        timeout=15,
    )
    bridge_tcp = _run(
        ["dig", "+tcp", f"@{settings.resolver_ip}", "example.com", "+short"],
        timeout=15,
    )
    loopback_udp = _run(
        [
            "dig",
            f"@{settings.pihole_loopback_ip}",
            "-p",
            str(settings.pihole_loopback_port),
            "example.com",
            "+short",
        ],
        timeout=15,
    )
    loopback_tcp = _run(
        [
            "dig",
            "+tcp",
            f"@{settings.pihole_loopback_ip}",
            "-p",
            str(settings.pihole_loopback_port),
            "example.com",
            "+short",
        ],
        timeout=15,
    )
    admin = _run(
        [
            "curl",
            "-sS",
            "-o",
            "/dev/null",
            "-w",
            "%{http_code}",
            f"http://{settings.resolver_ip}:{settings.pihole_web_port}/admin/",
        ],
        timeout=15,
    )
    return {
        "success": _successful_dns_answer(bridge_udp)
        and _successful_dns_answer(bridge_tcp)
        and _successful_http_status(admin, 200),
        "bridge_udp": _serialize_command(bridge_udp),
        "bridge_tcp": _serialize_command(bridge_tcp),
        "loopback_udp": _serialize_command(loopback_udp),
        "loopback_tcp": _serialize_command(loopback_tcp),
        "admin": _serialize_command(admin),
    }


def inspect_container(name: str, context: str | None = None) -> dict[str, Any] | None:
    result = _run(docker_command(["inspect", name], context=context), timeout=20)
    if not result.success or not result.stdout:
        return None
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    return payload[0] if payload else None


def _has_binding(
    bindings: dict[str, Any],
    port_key: str,
    host_ip: str,
    host_port: str,
) -> bool:
    entries = bindings.get(port_key) or []
    for entry in entries:
        if entry.get("HostIp") == host_ip and entry.get("HostPort") == host_port:
            return True
    return False


def _successful_dns_answer(result: CommandOutcome) -> bool:
    return result.success and bool(result.stdout.strip())


def _successful_http_status(result: CommandOutcome, expected_status: int) -> bool:
    return result.success and result.stdout.strip() == str(expected_status)


def _run(cmd: list[str], timeout: int) -> CommandOutcome:
    if cmd and cmd[0] == "dig":
        cmd = ["/usr/bin/dig", *cmd[1:]]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return CommandOutcome(cmd=cmd, returncode=-1, stdout="", stderr=str(exc))

    return CommandOutcome(
        cmd=cmd,
        returncode=completed.returncode,
        stdout=(completed.stdout or "").strip(),
        stderr=(completed.stderr or "").strip(),
    )


def _serialize_command(result: CommandOutcome) -> dict[str, Any]:
    return {
        "cmd": _redact_command_args(result.cmd),
        "returncode": result.returncode,
        "success": result.success,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def _redact_command_args(cmd: list[str]) -> list[str]:
    """Prevent known credential-bearing argv forms from entering reports."""

    redacted: list[str] = []
    for arg in cmd:
        if arg.startswith("WEBPASSWORD="):
            redacted.append("WEBPASSWORD=<redacted>")
        else:
            redacted.append(arg)
    return redacted

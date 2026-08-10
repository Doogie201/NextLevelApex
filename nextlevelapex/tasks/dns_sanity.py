from __future__ import annotations

import subprocess
from typing import Any

from nextlevelapex.core.logger import LoggerProxy
from nextlevelapex.core.registry import task
from nextlevelapex.core.task import Severity, TaskContext, TaskResult
from nextlevelapex.tasks.dns_stack_runtime import (
    LEGACY_CONTAINERS,
    PIHOLE_DOCKER_CONTEXT,
    PIHOLE_UPSTREAM,
    SYSTEM_RESOLVER_IP,
    append_browser_dns_posture_messages,
    append_noncanonical_dns_artifact_messages,
    audit_browser_dns_posture,
    audit_noncanonical_dns_artifacts,
    get_pihole_upstreams,
    inspect_pihole_container,
    load_dns_settings,
    validate_pihole_endpoints,
    validate_privacy_fallback_health,
)

log = LoggerProxy(__name__)

PLAINTEXT_UPSTREAMS = (
    "8.8.8.8",
    "8.8.4.4",
    "1.1.1.1",
    "1.0.0.1",
    "9.9.9.9",
    "208.67.222.222",
    "208.67.220.220",
)


@task("DNS Stack Sanity Check")
def dns_sanity_check(context: TaskContext) -> TaskResult:
    """Read-only proof of the canonical DNS privacy and filtering paths."""

    settings, messages = load_dns_settings(context.get("config", {}))
    details: dict[str, Any] = {}

    privacy = validate_privacy_fallback_health(
        settings,
        require_system_resolver=True,
    )
    details["privacy_fallback_health"] = privacy
    privacy_proven = privacy.get("success") is True
    success = privacy_proven

    active_service = privacy.get("active_service")
    configured_resolvers = privacy.get("configured_resolvers")
    if privacy_proven:
        messages.append(
            (
                Severity.INFO,
                "Proven: the encrypted CoreDNS/DNSCrypt fallback is healthy for "
                f"active network service {active_service}; its resolver is exclusively "
                f"{SYSTEM_RESOLVER_IP}, and live PF plaintext-DNS enforcement passed.",
            )
        )
    else:
        messages.append(
            (
                Severity.ERROR,
                "Encrypted fallback privacy is unproven. Listener responses alone are "
                "not accepted: managed identities, the active service's exclusive "
                f"{SYSTEM_RESOLVER_IP} resolver, live PF policy/behavior, and UDP/TCP "
                "resolution must all pass.",
            )
        )
        messages.append(
            (
                Severity.DEBUG,
                "Privacy proof context: "
                f"active_service={active_service or 'unresolved'} "
                f"configured_resolvers={configured_resolvers!r}.",
            )
        )

    colima_containers, colima_ok = _docker_ps_names(PIHOLE_DOCKER_CONTEXT)
    default_containers, default_ok = _docker_ps_names("default")
    if not colima_ok:
        messages.append(
            (
                Severity.DEBUG,
                "Could not list containers from explicit Docker context 'colima'.",
            )
        )
    if not default_ok:
        messages.append(
            (
                Severity.DEBUG,
                "Docker context 'default' unavailable; legacy conflict inspection "
                "continues through explicit per-container reads.",
            )
        )

    pihole_state = inspect_pihole_container(settings)
    details["pihole_container"] = pihole_state
    pihole_running = bool(pihole_state.get("present") and pihole_state.get("running"))
    pihole_endpoints: dict[str, Any]
    if pihole_running:
        pihole_endpoints = validate_pihole_endpoints(settings)
    else:
        pihole_endpoints = {
            "success": False,
            "skipped": "Pi-hole is not running in Docker context colima.",
        }
    details["pihole_endpoints"] = pihole_endpoints

    pihole_healthy = bool(
        pihole_running
        and pihole_state.get("health") == "healthy"
        and not pihole_state.get("recreate_required", True)
        and pihole_endpoints.get("success") is True
    )
    if pihole_healthy:
        messages.append(
            (
                Severity.INFO,
                "Confirmed: the canonical Pi-hole container is healthy in Docker "
                "context colima and its bridge/loopback UDP and TCP endpoints passed.",
            )
        )
    else:
        success = False
        messages.append(
            (
                Severity.ERROR,
                "Pi-hole filtering is unavailable or unproven in Docker context colima; "
                "container health, canonical identity, and bridge/loopback UDP/TCP "
                "endpoints must all pass.",
            )
        )
        if privacy_proven:
            messages.append(
                (
                    Severity.WARNING,
                    "DEGRADED FILTERING: encrypted DNS privacy and internet resolution "
                    "remain independently proven through CoreDNS and DNSCrypt Proxy; "
                    "Pi-hole self-healing must continue.",
                )
            )

    for name in LEGACY_CONTAINERS:
        in_colima = (name in colima_containers) or _container_running(
            name,
            PIHOLE_DOCKER_CONTEXT,
        )
        in_default = (name in default_containers) or _container_running(
            name,
            "default",
        )
        if in_colima or in_default:
            success = False
            contexts = ", ".join(
                context_name
                for context_name, present in (
                    (PIHOLE_DOCKER_CONTEXT, in_colima),
                    ("default", in_default),
                )
                if present
            )
            messages.append(
                (
                    Severity.ERROR,
                    f"Conflict: legacy {name} container is present in Docker context(s) "
                    f"{contexts}. Remove it to keep the canonical local DNS chain deterministic.",
                )
            )

    upstreams = get_pihole_upstreams() if pihole_running else None
    details["pihole_upstreams"] = sorted(upstreams) if upstreams is not None else None
    if pihole_running and not upstreams:
        success = False
        messages.append(
            (
                Severity.ERROR,
                "Could not prove Pi-hole's upstream configuration through Docker "
                "context colima.",
            )
        )
    elif upstreams is not None:
        plaintext = _find_plaintext_upstreams(upstreams)
        if plaintext:
            success = False
            messages.append(
                (
                    Severity.ERROR,
                    "Security drift: Pi-hole upstream includes plaintext resolver(s): "
                    f"{', '.join(sorted(plaintext))}",
                )
            )
        elif upstreams != {PIHOLE_UPSTREAM}:
            success = False
            messages.append(
                (
                    Severity.ERROR,
                    f"Pi-hole upstream drift: expected only {PIHOLE_UPSTREAM}, observed "
                    f"{', '.join(sorted(upstreams))}.",
                )
            )
        else:
            messages.append(
                (
                    Severity.INFO,
                    "Pi-hole upstream matches the canonical DNSCrypt Proxy path.",
                )
            )

    noncanonical_artifacts = audit_noncanonical_dns_artifacts()
    details["noncanonical_artifacts"] = noncanonical_artifacts
    if not append_noncanonical_dns_artifact_messages(messages, noncanonical_artifacts):
        success = False

    browser_dns_posture = audit_browser_dns_posture()
    details["browser_dns_posture"] = browser_dns_posture
    if not append_browser_dns_posture_messages(messages, browser_dns_posture):
        success = False

    if privacy_proven and not pihole_healthy:
        details["operational_status"] = "degraded_filtering"
    elif not privacy_proven:
        details["operational_status"] = "privacy_unproven"
    elif success:
        details["operational_status"] = "healthy"
    else:
        details["operational_status"] = "policy_drift"

    return TaskResult(
        name="DNS Stack Sanity Check",
        success=success,
        changed=False,
        messages=messages,
        details=details,
    )


def _docker_ps_names(context: str) -> tuple[set[str], bool]:
    cmd = ["docker", "--context", context, "ps", "--format", "{{.Names}}"]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.debug("Error while checking Docker containers for context '%s': %s", context, exc)
        return set(), False
    if result.returncode != 0:
        return set(), False
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}, True


def _container_running(name: str, context: str) -> bool:
    cmd = [
        "docker",
        "--context",
        context,
        "inspect",
        "-f",
        "{{.State.Running}}",
        name,
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.debug("Error while inspecting container '%s' in context '%s': %s", name, context, exc)
        return False

    return result.returncode == 0 and result.stdout.strip().lower() == "true"


def _find_plaintext_upstreams(upstreams: set[str]) -> set[str]:
    findings: set[str] = set()
    for upstream in upstreams:
        normalized = upstream.lower()
        for resolver in PLAINTEXT_UPSTREAMS:
            if normalized == resolver or normalized.startswith(
                (f"{resolver}#53", f"{resolver}:53")
            ):
                findings.add(upstream)
    return findings

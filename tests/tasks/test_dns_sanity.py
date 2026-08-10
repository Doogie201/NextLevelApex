from __future__ import annotations

from types import SimpleNamespace

import pytest

import nextlevelapex.tasks.dns_sanity as dns_sanity
from nextlevelapex.core.task import Severity

REAL_DOCKER_PS_NAMES = dns_sanity._docker_ps_names
REAL_CONTAINER_RUNNING = dns_sanity._container_running


def _context() -> dict:
    return {"config": {}, "dry_run": False, "verbose": False}


def _msg_contains(result, severity: Severity, needle: str) -> bool:
    return any(level == severity and needle in text for level, text in result.messages)


@pytest.fixture(autouse=True)
def _canonical_healthy_inputs(monkeypatch):
    settings = SimpleNamespace(system_resolver_ip="127.0.0.2")
    monkeypatch.setattr(
        dns_sanity,
        "load_dns_settings",
        lambda config: (settings, []),
    )
    monkeypatch.setattr(
        dns_sanity,
        "validate_privacy_fallback_health",
        lambda observed, *, require_system_resolver: {
            "success": observed is settings and require_system_resolver,
            "active_service": "USB 10/100/1000 LAN",
            "configured_resolvers": ["127.0.0.2"],
            "pf_privacy_guard": {"success": True},
        },
    )
    monkeypatch.setattr(
        dns_sanity,
        "inspect_pihole_container",
        lambda observed: {
            "present": observed is settings,
            "running": True,
            "health": "healthy",
            "recreate_required": False,
        },
    )
    monkeypatch.setattr(
        dns_sanity,
        "validate_pihole_endpoints",
        lambda observed: {"success": observed is settings},
    )
    monkeypatch.setattr(
        dns_sanity,
        "get_pihole_upstreams",
        lambda: {"host.docker.internal#5053"},
    )
    monkeypatch.setattr(
        dns_sanity,
        "_docker_ps_names",
        lambda context: (set(), True),
    )
    monkeypatch.setattr(
        dns_sanity,
        "_container_running",
        lambda name, context: False,
    )
    monkeypatch.setattr(
        dns_sanity,
        "audit_noncanonical_dns_artifacts",
        lambda: {
            "success": True,
            "unbound": {"binary_path": None, "formula_installed": False},
            "launchagent_backup": {
                "path": "/tmp/com.local.doh.plist.bak",
                "exists": False,
            },
        },
    )
    monkeypatch.setattr(
        dns_sanity,
        "audit_browser_dns_posture",
        lambda: {
            "success": True,
            "audited_browsers": ["Google Chrome"],
            "explicit_dns_overrides": [],
            "parse_errors": [],
        },
    )


def test_dns_sanity_reuses_canonical_privacy_proof_and_active_service():
    result = dns_sanity.dns_sanity_check(_context())

    assert result.success is True
    assert result.details["operational_status"] == "healthy"
    assert _msg_contains(
        result,
        Severity.INFO,
        "active network service USB 10/100/1000 LAN",
    )
    assert _msg_contains(result, Severity.INFO, "live PF plaintext-DNS enforcement passed")
    assert _msg_contains(result, Severity.INFO, "Docker context colima")


def test_dns_sanity_never_reassures_when_canonical_privacy_is_unproven(monkeypatch):
    monkeypatch.setattr(
        dns_sanity,
        "validate_privacy_fallback_health",
        lambda _settings, *, require_system_resolver: {
            "success": False,
            "active_service": "Thunderbolt Ethernet",
            "configured_resolvers": ["127.0.0.2"],
            "pf_privacy_guard": {"success": False},
        },
    )

    result = dns_sanity.dns_sanity_check(_context())

    assert result.success is False
    assert result.details["operational_status"] == "privacy_unproven"
    assert _msg_contains(result, Severity.ERROR, "Encrypted fallback privacy is unproven")
    assert not _msg_contains(result, Severity.WARNING, "DEGRADED FILTERING")


def test_dns_sanity_reports_retryable_degraded_filtering_only_when_privacy_is_proven(
    monkeypatch,
):
    monkeypatch.setattr(
        dns_sanity,
        "inspect_pihole_container",
        lambda _settings: {
            "present": False,
            "running": False,
            "recreate_required": True,
        },
    )

    result = dns_sanity.dns_sanity_check(_context())

    assert result.success is False
    assert result.details["operational_status"] == "degraded_filtering"
    assert result.details["pihole_endpoints"]["success"] is False
    assert _msg_contains(result, Severity.ERROR, "Pi-hole filtering is unavailable or unproven")
    assert _msg_contains(
        result,
        Severity.WARNING,
        "encrypted DNS privacy and internet resolution remain independently proven",
    )


def test_dns_sanity_requires_healthy_canonical_container_and_endpoint_proofs(monkeypatch):
    monkeypatch.setattr(
        dns_sanity,
        "inspect_pihole_container",
        lambda _settings: {
            "present": True,
            "running": True,
            "health": "starting",
            "recreate_required": False,
        },
    )
    monkeypatch.setattr(
        dns_sanity,
        "validate_pihole_endpoints",
        lambda _settings: {"success": False, "loopback_tcp": {"returncode": 9}},
    )

    result = dns_sanity.dns_sanity_check(_context())

    assert result.success is False
    assert result.details["operational_status"] == "degraded_filtering"
    assert _msg_contains(result, Severity.ERROR, "bridge/loopback UDP/TCP endpoints")


def test_dns_sanity_uses_only_explicit_colima_and_default_docker_contexts(monkeypatch):
    ps_contexts: list[str] = []
    inspect_contexts: list[tuple[str, str]] = []

    def fake_ps(context: str):
        ps_contexts.append(context)
        return set(), True

    def fake_running(name: str, context: str):
        inspect_contexts.append((name, context))
        return False

    monkeypatch.setattr(dns_sanity, "_docker_ps_names", fake_ps)
    monkeypatch.setattr(dns_sanity, "_container_running", fake_running)

    result = dns_sanity.dns_sanity_check(_context())

    assert result.success is True
    assert ps_contexts == ["colima", "default"]
    assert inspect_contexts
    assert {context for _name, context in inspect_contexts} == {"colima", "default"}


def test_docker_helpers_require_explicit_context_in_every_command(monkeypatch):
    commands: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        commands.append(cmd)
        stdout = "pihole\n" if "ps" in cmd else "true\n"
        return SimpleNamespace(returncode=0, stdout=stdout)

    monkeypatch.setattr(dns_sanity.subprocess, "run", fake_run)

    names, ok = REAL_DOCKER_PS_NAMES("colima")
    running = REAL_CONTAINER_RUNNING("pihole", "colima")

    assert ok is True
    assert names == {"pihole"}
    assert running is True
    assert commands == [
        ["docker", "--context", "colima", "ps", "--format", "{{.Names}}"],
        [
            "docker",
            "--context",
            "colima",
            "inspect",
            "-f",
            "{{.State.Running}}",
            "pihole",
        ],
    ]


def test_dns_sanity_flags_legacy_container_in_explicit_context(monkeypatch):
    monkeypatch.setattr(
        dns_sanity,
        "_docker_ps_names",
        lambda context: (
            ({"cloudflared"} if context == "colima" else set()),
            True,
        ),
    )

    result = dns_sanity.dns_sanity_check(_context())

    assert result.success is False
    assert _msg_contains(
        result,
        Severity.ERROR,
        "legacy cloudflared container is present in Docker context(s) colima",
    )


def test_dns_sanity_flags_plaintext_pihole_upstream(monkeypatch):
    monkeypatch.setattr(
        dns_sanity,
        "get_pihole_upstreams",
        lambda: {"8.8.8.8", "host.docker.internal#5053"},
    )

    result = dns_sanity.dns_sanity_check(_context())

    assert result.success is False
    assert _msg_contains(result, Severity.ERROR, "plaintext resolver(s): 8.8.8.8")


def test_dns_sanity_fails_when_noncanonical_artifacts_exist(monkeypatch):
    monkeypatch.setattr(
        dns_sanity,
        "audit_noncanonical_dns_artifacts",
        lambda: {
            "success": False,
            "unbound": {
                "binary_path": "/opt/homebrew/sbin/unbound",
                "formula_installed": True,
            },
            "launchagent_backup": {
                "path": "/Users/test/Library/LaunchAgents/com.local.doh.plist.bak",
                "exists": True,
            },
        },
    )

    result = dns_sanity.dns_sanity_check(_context())

    assert result.success is False
    assert _msg_contains(result, Severity.ERROR, "local Unbound remains installed")
    assert _msg_contains(
        result,
        Severity.ERROR,
        "stale cloudflared LaunchAgent backup artifact",
    )


def test_dns_sanity_fails_when_browser_dns_override_detected(monkeypatch):
    monkeypatch.setattr(
        dns_sanity,
        "audit_browser_dns_posture",
        lambda: {
            "success": False,
            "audited_browsers": ["Google Chrome"],
            "explicit_dns_overrides": [
                {
                    "browser": "Google Chrome",
                    "profile": "Default",
                    "file": "/tmp/Preferences",
                    "findings": {"dns_over_https": {"mode": "secure"}},
                }
            ],
            "parse_errors": [],
        },
    )

    result = dns_sanity.dns_sanity_check(_context())

    assert result.success is False
    assert _msg_contains(result, Severity.ERROR, "Browser/app DNS posture drift")

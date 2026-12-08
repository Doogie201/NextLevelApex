from __future__ import annotations

from pathlib import Path

from nextlevelapex.core.task import Severity, TaskResult
from nextlevelapex.main2 import (
    ALLOWED_MODULES,
    discover_files_for_hashing,
    discover_tasks,
    run_task,
)

ROOT = Path(__file__).resolve().parents[1]


def test_dns_stack_is_the_only_registered_dns_mutator() -> None:
    tasks = discover_tasks()

    assert "DNS Stack Setup" in tasks
    assert "DNSCrypt Proxy" not in tasks
    assert "Pi-hole DNS Sinkhole" not in tasks
    assert "dnscrypt_proxy" not in ALLOWED_MODULES
    assert "pihole" not in ALLOWED_MODULES


def test_dns_control_plane_assets_participate_in_drift_hashing() -> None:
    tracked = {path.name for path in discover_files_for_hashing()}

    assert {
        "Corefile.j2",
        "Corefile-frontdoor",
        "com.nextlevelapex.coredns-frontdoor.plist",
        "com.nextlevelapex.dns",
        "com.nextlevelapex.dns-fallback",
        "com.nextlevelapex.dns-health.plist.j2",
        "com.nextlevelapex.dns-pf.plist",
        "com.nextlevelapex.dns-pf-enable.plist",
        "com.nextlevelapex.lo0-alias.plist",
        "dns-pf-ensure.sh",
        "dns-pf-enable.sh",
        "dns-stack-healthcheck.sh",
        "dns-stack-selfheal.sh",
        "dns-watchdog-reconcile.sh",
        "dnscrypt-proxy.toml.j2",
        "nextlevelapex-dns-cutover-lease.sh",
    } <= tracked


def test_human_facing_dns_sources_describe_static_no_rdr_failover() -> None:
    user_corefile = (ROOT / "assets/coredns/Corefile.j2").read_text(encoding="utf-8")
    legacy_entrypoint = (ROOT / "docker/orchestrate.sh").read_text(encoding="utf-8")

    assert "PF is a static no-rdr layer" in user_corefile
    assert "within ten seconds" not in user_corefile
    assert "it redirects the whole local endpoint" not in user_corefile

    assert "macOS resolver 127.0.0.2:53" in legacy_entrypoint
    assert "PF is a static no-rdr enforcement layer" in legacy_entrypoint
    assert "PF loopback redirect" not in legacy_entrypoint


def test_degraded_filtering_remains_retryable_and_preserves_evidence() -> None:
    evidence = {
        "operational_status": "degraded_filtering",
        "primary_repair_failure": {
            "component": "Pi-hole",
            "self_heal_required": True,
        },
    }

    def task(_context: dict) -> TaskResult:
        return TaskResult(
            name="DNS Stack Setup",
            success=True,
            messages=[(Severity.WARNING, "encrypted fallback remains available")],
            details=evidence,
        )

    result = run_task("DNS Stack Setup", task, {})

    assert result["status"] == "DEGRADED"
    assert result["details"] == evidence
    assert "encrypted fallback remains available" in result["messages"]

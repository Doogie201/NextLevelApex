from __future__ import annotations

from nextlevelapex.core.task import TaskContext, TaskResult
from nextlevelapex.tasks.dns_stack_runtime import (
    ensure_dnscrypt_proxy_service,
    load_dns_settings,
)

TASK_NAME = "DNSCrypt Proxy"


def setup_dnscrypt_proxy(context: TaskContext) -> TaskResult:
    """Compatibility helper; only ``DNS Stack Setup`` is task-registered."""

    settings, messages = load_dns_settings(context["config"])
    result = ensure_dnscrypt_proxy_service(settings, dry_run=context["dry_run"])
    return TaskResult(
        name=TASK_NAME,
        success=result.success,
        changed=result.changed,
        messages=messages + result.messages,
        details=result.evidence,
    )

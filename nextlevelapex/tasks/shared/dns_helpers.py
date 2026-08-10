"""Compatibility shim for non-authoritative DNS helper imports.

Keeps `from nextlevelapex.tasks.shared.dns_helpers import ...` working by re-exporting
from `nextlevelapex.tasks.dns_helpers`.

This shim is not part of the canonical single-device DNS control plane.
Authoritative runtime truth lives in `nextlevelapex.tasks.dns_stack_runtime`.
"""

from __future__ import annotations

from .. import dns_helpers as _dns

# Public API
dnscrypt_proxy_status_check = _dns.dnscrypt_proxy_status_check
pihole_status_check = _dns.pihole_status_check
dns_sanity_check = _dns.dns_sanity_check
run_all_dns_checks = _dns.run_all_dns_checks
is_container_running = _dns.is_container_running

# (Optional) test hooks you intentionally expose
_run = _dns._run
_cmd_exists = _dns._cmd_exists
_engine_name = _dns._engine_name
_engine_context = _dns._engine_context
_engine_inspect = _dns._engine_inspect
_inspect_one = _dns._inspect_one
_is_running = _dns._is_running
_health = _dns._health
_last_health_log = _dns._last_health_log
EXPECTED_CONTEXT = _dns.EXPECTED_CONTEXT
DNSCRYPT_PROXY_ADDRESS = _dns.DNSCRYPT_PROXY_ADDRESS
DNSCRYPT_PROXY_PORT = _dns.DNSCRYPT_PROXY_PORT

__all__ = [
    "DNSCRYPT_PROXY_ADDRESS",
    "DNSCRYPT_PROXY_PORT",
    "EXPECTED_CONTEXT",
    "_cmd_exists",
    "_engine_context",
    "_engine_inspect",
    "_engine_name",
    "_health",
    "_inspect_one",
    "_is_running",
    "_last_health_log",
    "_run",
    "dns_sanity_check",
    "dnscrypt_proxy_status_check",
    "is_container_running",
    "pihole_status_check",
    "run_all_dns_checks",
]

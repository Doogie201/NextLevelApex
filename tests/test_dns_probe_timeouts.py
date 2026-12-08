from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = [
    ROOT / "assets/bin/dns-stack-healthcheck.sh",
    ROOT / "assets/bin/dns-stack-selfheal.sh",
]


def _function(source: str, name: str) -> str:
    marker = f"{name}() {{"
    return marker + source.split(marker, 1)[1].split("\n}\n", 1)[0] + "\n}\n"


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.stem)
@pytest.mark.parametrize("frontdoor", [True, False], ids=["frontdoor", "backend"])
def test_dns_probe_call_paths_use_only_the_endpoint_specific_budget(
    script: Path, frontdoor: bool, tmp_path: Path
) -> None:
    source = script.read_text(encoding="utf-8")
    names = [
        "dns_probe_timeout",
        "dns_a_answer",
        "dns_uncached_probe",
        "dns_query_evidence",
        "test_frontdoor_runtime",
        "test_system_endpoint",
    ]
    if script.name == "dns-stack-selfheal.sh":
        names += ["dns_status_is_servfail", "test_ai_endpoint_via_dns"]
    trace = tmp_path / "dig-arguments"
    server, port = ("127.0.0.2", "53") if frontdoor else ("127.0.0.1", "5053")
    commands = [
        f"dns_a_answer {server} {port} udp",
        f"dns_a_answer {server} {port} tcp",
        f"dns_uncached_probe {server} {port}",
        f"dns_query_evidence {server} {port} udp example.com",
        f"dns_query_evidence {server} {port} tcp example.com",
    ]
    if script.name == "dns-stack-selfheal.sh":
        commands += [
            f"dns_status_is_servfail {server} {port}",
            f"test_ai_endpoint_via_dns {server} {port} api.openai.com /v1/models",
        ]
    if frontdoor:
        commands += ["test_frontdoor_runtime", "test_system_endpoint"]
    program = f"""
set -eu
FRONTDOOR_ADDRESS=127.0.0.2
FRONTDOOR_PORT=53
EXPECTED_RESOLVER=127.0.0.2
SYSTEM_DNS_PORT=53
dig() {{
  printf '%s\n' "$*" >> {shlex.quote(str(trace))}
  case "$*" in
    *dnssec-failed.org*) printf ';; status: SERVFAIL,\n' ;;
    *) printf ';; status: NOERROR,\n93.184.216.34\n' ;;
  esac
}}
curl() {{ printf '401'; }}
""" + "\n".join(_function(source, name) for name in names)
    result = subprocess.run(
        ["/bin/zsh", "-c", program + "\n" + "\n".join(commands)],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    calls = trace.read_text(encoding="utf-8").splitlines()
    expected_count = 6 + (3 if script.name == "dns-stack-selfheal.sh" else 0)
    expected_count += 6 if frontdoor else 0
    assert len(calls) == expected_count
    expected_timeout = "+time=5" if frontdoor else "+time=2"
    for call in calls:
        arguments = shlex.split(call)
        assert expected_timeout in arguments
        assert "+tries=1" in arguments
        assert f"@{server}" in arguments
        assert arguments[arguments.index("-p") + 1] == port


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.stem)
@pytest.mark.parametrize("endpoint", ["127.0.0.2 5053", "127.0.0.1 53"])
def test_budget_requires_both_canonical_frontdoor_address_and_port(
    script: Path, endpoint: str
) -> None:
    result = subprocess.run(
        [
            "/bin/zsh",
            "-c",
            "FRONTDOOR_ADDRESS=127.0.0.2\nFRONTDOOR_PORT=53\n"
            + _function(script.read_text(encoding="utf-8"), "dns_probe_timeout")
            + f"\ndns_probe_timeout {endpoint}",
        ],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"

from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FRONTDOOR = ROOT / "assets" / "coredns" / "Corefile-frontdoor"
HEALTHCHECK = ROOT / "assets" / "bin" / "dns-stack-healthcheck.sh"
SELFHEAL = ROOT / "assets" / "bin" / "dns-stack-selfheal.sh"
ROOT_INSTALLER = ROOT / ".codex-dns-root-plane-install.sh"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _active_lines(path: Path) -> list[str]:
    return [
        line.strip()
        for line in _text(path).splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def _function(source: str, name: str, next_name: str) -> str:
    return (
        f"{name}() {{"
        + source.split(f"{name}() {{", 1)[1].split(f"\n}}\n\n{next_name}()", 1)[0]
        + "\n}\n"
    )


def test_root_frontdoor_has_exact_three_stage_bounded_dot_topology() -> None:
    assert _active_lines(FRONTDOOR) == [
        ".:53 {",
        "bind 127.0.0.2",
        "errors",
        "forward . 127.0.0.1:15053 127.0.0.1:5053 tls://1.1.1.1 tls://1.0.0.1 {",
        "tls_servername cloudflare-dns.com",
        "policy sequential",
        "force_tcp",
        "max_fails 1",
        "health_check 1s",
        "failfast_all_unhealthy_upstreams",
        "max_connect_attempts 4",
        "read_timeout 1s",
        "expire 10s",
        "next SERVFAIL REFUSED",
        "}",
        "forward . 127.0.0.1:5053 tls://1.1.1.1 tls://1.0.0.1 {",
        "tls_servername cloudflare-dns.com",
        "policy sequential",
        "force_tcp",
        "max_fails 1",
        "health_check 1s",
        "failfast_all_unhealthy_upstreams",
        "max_connect_attempts 3",
        "read_timeout 1s",
        "expire 10s",
        "next SERVFAIL REFUSED",
        "}",
        "forward . tls://1.1.1.1 tls://1.0.0.1 {",
        "tls_servername cloudflare-dns.com",
        "policy sequential",
        "force_tcp",
        "max_fails 1",
        "health_check 1s",
        "failfast_all_unhealthy_upstreams",
        "max_connect_attempts 2",
        "read_timeout 1s",
        "expire 10s",
        "}",
        "}",
    ]


def test_root_frontdoor_has_no_plaintext_or_discovered_public_upstream() -> None:
    active = "\n".join(_active_lines(FRONTDOOR))

    assert active.count("forward .") == 3
    assert "forward . 1.1.1.1" not in active
    assert "forward . 1.0.0.1" not in active
    assert "tls://1.1.1.1" in active
    assert "tls://1.0.0.1" in active
    assert "tls_servername cloudflare-dns.com" in active
    assert "/etc/resolv.conf" not in active
    assert "system" not in active


def test_watchdogs_pin_the_exact_root_frontdoor_corefile_hash() -> None:
    digest = hashlib.sha256(FRONTDOOR.read_bytes()).hexdigest()

    for script in (HEALTHCHECK, SELFHEAL):
        content = _text(script)
        assert f'FRONTDOOR_CONFIG_SHA256="{digest}"' in content
        assert 'sha256_is_exact "$FRONTDOOR_CONFIG" "$FRONTDOOR_CONFIG_SHA256"' in content


def test_root_installer_outage_probes_cover_the_stopped_socket_fallback_envelope() -> None:
    source = _text(ROOT_INSTALLER)
    first_proof = source.split("prove_frontdoor_encrypted_fallback()\n{", 1)[1].split(
        "\n}\n\nprove_full_user_plane_dot_fallback()", 1
    )[0]
    full_proof = source.split("prove_full_user_plane_dot_fallback()\n{", 1)[1].split(
        "\n}\n\nprove_pf_launchdaemon()", 1
    )[0]

    assert 'readonly OUTAGE_DNS_TIMEOUT_SECONDS="5"' in source
    assert 'readonly SYSTEM_RESOLVER_API_TIMEOUT_SECONDS="5"' in source
    assert 'readonly SINGLE_OUTAGE_RESUME_WATCHDOG_SECONDS="90"' in source
    assert 'readonly DUAL_OUTAGE_RESUME_WATCHDOG_SECONDS="150"' in source
    for proof in (first_proof, full_proof):
        assert 'dns_answer "$FRONTDOOR_DNS" 53 udp "$OUTAGE_DNS_TIMEOUT_SECONDS"' in proof
        assert 'dns_answer "$FRONTDOOR_DNS" 53 tcp "$OUTAGE_DNS_TIMEOUT_SECONDS"' in proof
        assert (
            'dnssec_valid_signed_answer "$FRONTDOOR_DNS" 53 udp "$OUTAGE_DNS_TIMEOUT_SECONDS"'
        ) in proof
        assert (
            'dnssec_valid_signed_answer "$FRONTDOOR_DNS" 53 tcp "$OUTAGE_DNS_TIMEOUT_SECONDS"'
        ) in proof
        assert 'dnssec_servfail "$FRONTDOOR_DNS" 53 udp "$OUTAGE_DNS_TIMEOUT_SECONDS"' in proof
        assert 'dnssec_servfail "$FRONTDOOR_DNS" 53 tcp "$OUTAGE_DNS_TIMEOUT_SECONDS"' in proof
        assert 'ai_reachable_via_dns "$FRONTDOOR_DNS" 53 "$OUTAGE_DNS_TIMEOUT_SECONDS"' in proof
        for stage in (
            "frontdoor-dnssec-valid-udp",
            "frontdoor-dnssec-valid-tcp",
            "frontdoor-dnssec-bogus-udp",
            "frontdoor-dnssec-bogus-tcp",
        ):
            assert f'outage_proof_step="{stage}"' in proof

    assert 'system_dns_and_ai_proven "$FRONTDOOR_DNS" "$OUTAGE_DNS_TIMEOUT_SECONDS"' in full_proof
    assert 'arm_resume_watchdog "$SINGLE_OUTAGE_RESUME_WATCHDOG_SECONDS"' in first_proof
    assert 'arm_resume_watchdog "$DUAL_OUTAGE_RESUME_WATCHDOG_SECONDS"' in full_proof
    assert 'arm_dnscrypt_resume_watchdog "$DUAL_OUTAGE_RESUME_WATCHDOG_SECONDS"' in full_proof
    assert "outage proof failed at $outage_proof_step" in source
    assert "outage did not retain encrypted DoT Internet at $outage_proof_step" in source

    signed_proof = source.split("dnssec_valid_signed_answer()\n{", 1)[1].split(
        "\n}\n\nfiltering_exact()", 1
    )[0]
    assert "cloudflare.com A" in signed_proof
    assert "+dnssec" in signed_proof
    assert "status: NOERROR," in signed_proof
    assert " ad( |;)" in signed_proof
    assert "public_ipv4_answer" in signed_proof


def test_root_installer_watchdogs_are_parameterized_and_identity_bound() -> None:
    source = _text(ROOT_INSTALLER)
    primary = source.split("arm_resume_watchdog()\n{", 1)[1].split(
        "\n}\n\nresume_primary_if_needed()", 1
    )[0]
    dnscrypt = source.split("arm_dnscrypt_resume_watchdog()\n{", 1)[1].split(
        "\n}\n\nresume_dnscrypt_if_needed()", 1
    )[0]

    for watchdog in (primary, dnscrypt):
        assert 'watchdog_delay_seconds="${1:-}"' in watchdog
        assert 'trap "" HUP' in watchdog
        assert "/usr/bin/nohup" not in watchdog
        assert '/bin/sleep "$delay_seconds"' in watchdog
        assert "/bin/sleep 45" not in watchdog
        for identity_check in (
            'current_pid" = "$wanted_pid',
            'current_uid" = "$wanted_uid',
            'current_start" = "$wanted_start',
            'current_command" = "$wanted_command',
        ):
            assert identity_check in watchdog


def test_root_installer_bounds_the_system_resolver_api_with_system_binaries() -> None:
    source = _text(ROOT_INSTALLER)
    lookup = source.split("bounded_system_host_lookup()\n{", 1)[1].split(
        "\n}\n\nsystem_dns_and_ai_proven()", 1
    )[0]
    system_proof = source.split("system_dns_and_ai_proven()\n{", 1)[1].split(
        "\n}\n\nset_system_dns_and_prove()", 1
    )[0]

    assert "/usr/bin/perl -e" in lookup
    assert "alarm($seconds)" in lookup
    assert 'exec { "/usr/bin/dscacheutil" }' in lookup
    assert '"$SYSTEM_RESOLVER_API_TIMEOUT_SECONDS" "$lookup_name"' in lookup
    assert "bounded_system_host_lookup example.com" in system_proof
    assert "/usr/bin/dscacheutil -q host" not in system_proof
    assert 'system_proof_step="resolver-api"' in system_proof
    assert 'outage_proof_step="system-dns-and-ai-$system_proof_step"' in source


def test_first_outage_proof_cannot_pass_after_the_resume_watchdog_fires() -> None:
    source = _text(ROOT_INSTALLER)
    proof = source.split("prove_frontdoor_encrypted_fallback()\n{", 1)[1].split(
        "\n}\n\nprove_full_user_plane_dot_fallback()", 1
    )[0]

    assert proof.index('outage_proof_step="frontdoor-ai"') < proof.index(
        'outage_proof_step="primary-remained-stopped"'
    )
    assert proof.index('outage_proof_step="primary-remained-stopped"') < proof.index(
        'outage_proof_step="primary-resume"'
    )


def test_root_recovery_proof_succeeds_with_entire_user_plane_down() -> None:
    source = _text(SELFHEAL)
    proof = _function(
        source,
        "prove_root_frontdoor_recovery_plane_direct",
        "prove_encrypted_recovery_plane_now",
    )
    stubs = """
test_dnscrypt_identity() { return 97; }
test_dnscrypt_runtime() { return 97; }
test_direct_encrypted_internet_reachability() { return 97; }
test_coredns_identity() { return 97; }
test_coredns_runtime() { return 97; }
test_frontdoor_identity() { return 0; }
test_frontdoor_local_upstreams_trusted_or_nonanswering() { return 0; }
test_frontdoor_runtime() { return 0; }
dns_status_is_servfail() { return 0; }
test_direct_frontdoor_internet_reachability() { return 0; }
test_pf_source_exact() { return 0; }
test_pf_guard() { return 0; }
test_pf_enable_owner() { return 0; }
test_pf_live_privileged() { return 0; }
test_plaintext_block_behavior() { return 0; }
test_colima_bridge_dns_policy() { return 0; }
"""
    result = subprocess.run(
        ["/bin/zsh", "-c", stubs + proof + "\nprove_root_frontdoor_recovery_plane_direct"],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def test_root_recovery_proof_rejects_failed_direct_frontdoor_behavior() -> None:
    source = _text(SELFHEAL)
    proof = _function(
        source,
        "prove_root_frontdoor_recovery_plane_direct",
        "prove_encrypted_recovery_plane_now",
    )
    stubs = """
test_frontdoor_identity() { return 0; }
test_frontdoor_local_upstreams_trusted_or_nonanswering() { return 0; }
test_frontdoor_runtime() { return 0; }
dns_status_is_servfail() { return 0; }
test_direct_frontdoor_internet_reachability() { return 1; }
test_pf_source_exact() { return 0; }
test_pf_guard() { return 0; }
test_pf_enable_owner() { return 0; }
test_pf_live_privileged() { return 0; }
test_plaintext_block_behavior() { return 0; }
test_colima_bridge_dns_policy() { return 0; }
"""
    result = subprocess.run(
        ["/bin/zsh", "-c", stubs + proof + "\nprove_root_frontdoor_recovery_plane_direct"],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0


def test_health_certifies_canonical_root_fallback_without_dnscrypt() -> None:
    source = _text(HEALTHCHECK)
    fallback = source.split("fallback_ok=false", 1)[1].split("\nif ! $fallback_ok", 1)[0]

    assert '[ "$frontdoor" = "ok" ] && [ "$system_dns" = "ok" ]' in fallback
    assert "$frontdoor_local_upstreams_safe" in fallback
    assert "test_frontdoor_local_upstreams_trusted_or_nonanswering" in fallback
    assert 'if [ "$doh_proxy" = "ok" ]' not in fallback
    assert 'if [ "$doh_proxy" != "ok" ]' in fallback
    assert "frontdoor_independent_dot_fallback" in fallback


def test_user_plane_failure_is_fallback_safe_and_blocks_colima_mutation() -> None:
    source = _text(SELFHEAL)
    repair = _function(source, "repair_privacy_services", "test_pihole_password_file")
    stubs = """
USER_PRIVACY_FRONT_READY=true
log_human() { print -r -- "$1"; }
test_frontdoor_identity() { return 0; }
test_frontdoor_local_upstreams_trusted_or_nonanswering() { return 0; }
test_frontdoor_runtime() { return 0; }
test_dnscrypt_static_identity() { return 1; }
test_coredns_static_identity() { return 1; }
test_resolver_contract() { return 0; }
test_system_endpoint() { return 0; }
test_system_api() { return 0; }
test_internet_reachability() { return 0; }
test_pf_source_exact() { return 0; }
test_pf_guard() { return 0; }
test_pf_enable_owner() { return 0; }
test_pf_live_privileged() { return 0; }
test_plaintext_block_behavior() { return 0; }
test_colima_bridge_dns_policy() { return 0; }
"""
    result = subprocess.run(
        [
            "/bin/zsh",
            "-c",
            stubs
            + repair
            + "\nrepair_privacy_services; rc=$?; "
            + "print -r -- rc=$rc ready=$USER_PRIVACY_FRONT_READY; exit $rc",
        ],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "FALLBACK_MODE=frontdoor-independent-dot" in result.stdout
    assert "rc=0 ready=false" in result.stdout

    worker = source.split("run_worker() {", 1)[1].split(
        "\n}\n\n# shellcheck disable=SC2317\nrelease_coordinator_owner()", 1
    )[0]
    assert worker.index("if ! $USER_PRIVACY_FRONT_READY") < worker.index(
        'current_mode="$(classify_repair_mode'
    )
    assert worker.index("if ! $USER_PRIVACY_FRONT_READY") < worker.index('case "$repair_mode" in')

    coordinator = source.rsplit("if ! repair_privacy_services; then", 1)[1]
    assert coordinator.index("if ! $USER_PRIVACY_FRONT_READY") < coordinator.index(
        'repair_mode="$(classify_repair_mode'
    )

    preflight = source.split("mutation_preflight() {", 1)[1].split(
        "\n}\n\ncommit_mutation_attempt()", 1
    )[0]
    commit = source.split("commit_mutation_attempt() {", 1)[1].split(
        "\n}\n\nrun_repair_mutation()", 1
    )[0]
    mutation_runner = source.split("run_repair_mutation() {", 1)[1].split(
        "\n}\n\nstart_existing_profile()", 1
    )[0]
    for gate in (
        "test_dnscrypt_identity",
        "test_dnscrypt_runtime",
        "test_direct_encrypted_internet_reachability",
        "test_coredns_identity",
        "test_coredns_runtime",
        "prove_encrypted_recovery_plane_now",
    ):
        assert preflight.count(gate) == 1
        assert commit.count(gate) == 1
        assert mutation_runner.count(gate) == 1
    assert preflight.index("prove_encrypted_recovery_plane_now") < preflight.index(
        "mode_budget_available"
    )
    assert commit.index("mode_budget_available") < commit.index(
        "prove_encrypted_recovery_plane_now"
    )
    assert commit.index("prove_encrypted_recovery_plane_now") < commit.index(
        "mode_attempts=$(( mode_attempts + 1 ))"
    )
    assert commit.index("mode_attempts=$(( mode_attempts + 1 ))") < commit.index("write_state")
    assert mutation_runner.index("prove_encrypted_recovery_plane_now") < mutation_runner.index(
        '"$@" >> "$HUMAN_LOG"'
    )


def test_noncanonical_answering_local_upstream_cannot_mask_dot() -> None:
    for script in (HEALTHCHECK, SELFHEAL):
        source = _text(script)
        safety = _function(
            source,
            "test_frontdoor_local_upstreams_trusted_or_nonanswering",
            "test_system_endpoint",
        )
        base_stubs = """
test_coredns_identity() { return 1; }
test_dnscrypt_identity() { return 1; }
"""
        silent = subprocess.run(
            [
                "/bin/zsh",
                "-c",
                base_stubs
                + "dns_a_answer() { return 1; }\n"
                + safety
                + "\ntest_frontdoor_local_upstreams_trusted_or_nonanswering",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        answering = subprocess.run(
            [
                "/bin/zsh",
                "-c",
                base_stubs
                + "dns_a_answer() { return 0; }\n"
                + safety
                + "\ntest_frontdoor_local_upstreams_trusted_or_nonanswering",
            ],
            text=True,
            capture_output=True,
            check=False,
        )

        assert silent.returncode == 0, silent.stderr
        assert answering.returncode != 0


def _unused_loopback_ports(count: int) -> list[int]:
    reservations: list[socket.socket] = []
    ports: list[int] = []
    try:
        while len(ports) < count:
            tcp_probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            udp_probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                tcp_probe.bind(("127.0.0.1", 0))
                port = int(tcp_probe.getsockname()[1])
                udp_probe.bind(("127.0.0.1", port))
            except OSError:
                tcp_probe.close()
                udp_probe.close()
                continue
            reservations.extend((tcp_probe, udp_probe))
            ports.append(port)
        return ports
    finally:
        for reservation in reservations:
            reservation.close()


def _public_ipv4_answers(output: str) -> list[str]:
    answers: list[str] = []
    for line in output.splitlines():
        try:
            address = ipaddress.ip_address(line.strip())
        except ValueError:
            continue
        if isinstance(address, ipaddress.IPv4Address) and address.is_global:
            answers.append(str(address))
    return answers


def _public_a_record_answers(output: str) -> list[str]:
    return _public_ipv4_answers(
        "\n".join(
            fields[-1]
            for line in output.splitlines()
            if len(fields := line.split()) >= 5 and fields[-2] == "A"
        )
    )


@pytest.mark.skipif(
    os.environ.get("NLX_RUN_LIVE_DOT_TESTS") != "1",
    reason="set NLX_RUN_LIVE_DOT_TESTS=1 for the bounded external DoT outage proof",
)
def test_live_root_frontdoor_dot_when_both_local_stages_are_absent(tmp_path: Path) -> None:
    coredns = Path("/opt/homebrew/bin/coredns")
    dig = shutil.which("dig")
    assert coredns.exists() and dig is not None
    assert hashlib.sha256(coredns.read_bytes()).hexdigest() == (
        "b7ac3ea69f86bb837d3892ec9574aae47b0766cc139042a66d0a84dde4565d7e"
    )

    frontdoor_port, absent_coredns_port, absent_dnscrypt_port = _unused_loopback_ports(3)
    canonical = _text(FRONTDOOR)
    isolated = (
        canonical.replace(".:53 {", f".:{frontdoor_port} {{", 1)
        .replace("bind 127.0.0.2", "bind 127.0.0.1", 1)
        .replace("127.0.0.1:15053", f"127.0.0.1:{absent_coredns_port}")
        .replace("127.0.0.1:5053", f"127.0.0.1:{absent_dnscrypt_port}")
    )
    config = tmp_path / "Corefile"
    config.write_text(isolated, encoding="utf-8")

    process = subprocess.Popen(
        [str(coredns), "-quiet", "-conf", str(config)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        for _ in range(20):
            assert process.poll() is None, process.stderr.read() if process.stderr else ""
            try:
                with socket.create_connection(("127.0.0.1", frontdoor_port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("isolated CoreDNS frontdoor did not start within two seconds")

        for transport_args in ([], ["+tcp"]):
            query = subprocess.run(
                [
                    dig,
                    *transport_args,
                    "+time=6",
                    "+tries=1",
                    "+short",
                    "@127.0.0.1",
                    "-p",
                    str(frontdoor_port),
                    "example.com",
                    "A",
                ],
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
            assert query.returncode == 0, query.stderr
            assert _public_ipv4_answers(query.stdout), query.stdout

        dnssec = subprocess.run(
            [
                dig,
                "+tcp",
                "+time=6",
                "+tries=1",
                "+noall",
                "+comments",
                "@127.0.0.1",
                "-p",
                str(frontdoor_port),
                "dnssec-failed.org",
                "A",
            ],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        assert dnssec.returncode == 0, dnssec.stderr
        assert "status: SERVFAIL," in dnssec.stdout
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


@pytest.mark.skipif(
    os.environ.get("NLX_RUN_LIVE_DOT_TESTS") != "1",
    reason="set NLX_RUN_LIVE_DOT_TESTS=1 for the bounded external DoT outage proof",
)
def test_live_outage_timeout_covers_two_bound_nonresponsive_local_stages(
    tmp_path: Path,
) -> None:
    coredns = Path("/opt/homebrew/bin/coredns")
    dig = shutil.which("dig")
    assert coredns.exists() and dig is not None

    frontdoor_port, primary_port, dnscrypt_port = _unused_loopback_ports(3)
    blackholes = subprocess.Popen(
        [
            sys.executable,
            "-c",
            """
import socket
import sys
import time

sockets = []
for value in sys.argv[1:]:
    port = int(value)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", port))
    tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    tcp.bind(("127.0.0.1", port))
    tcp.listen(32)
    sockets.extend((udp, tcp))
print("ready", flush=True)
# Keep both silent listeners present throughout the bounded dig and watchdog
# proofs. The owning test terminates this fixture in its finally block.
time.sleep(150)
""",
            str(primary_port),
            str(dnscrypt_port),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert blackholes.stdout is not None
    assert blackholes.stdout.readline().strip() == "ready"

    canonical = _text(FRONTDOOR)
    isolated = (
        canonical.replace(".:53 {", f".:{frontdoor_port} {{", 1)
        .replace("bind 127.0.0.2", "bind 127.0.0.1", 1)
        .replace("127.0.0.1:15053", f"127.0.0.1:{primary_port}")
        .replace("127.0.0.1:5053", f"127.0.0.1:{dnscrypt_port}")
    )
    config = tmp_path / "Corefile"
    config.write_text(isolated, encoding="utf-8")
    frontdoor = subprocess.Popen(
        [str(coredns), "-quiet", "-conf", str(config)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        for _ in range(20):
            assert frontdoor.poll() is None, frontdoor.stderr.read() if frontdoor.stderr else ""
            try:
                with socket.create_connection(("127.0.0.1", frontdoor_port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("isolated CoreDNS frontdoor did not start within two seconds")

        for transport_args in ([], ["+tcp"]):
            answer = subprocess.run(
                [
                    dig,
                    *transport_args,
                    "+time=5",
                    "+tries=1",
                    "+short",
                    "@127.0.0.1",
                    "-p",
                    str(frontdoor_port),
                    "example.com",
                    "A",
                ],
                text=True,
                capture_output=True,
                timeout=8,
                check=False,
            )
            assert answer.returncode == 0, answer.stderr
            assert _public_ipv4_answers(answer.stdout), answer.stdout

            signed = subprocess.run(
                [
                    dig,
                    *transport_args,
                    "+time=5",
                    "+tries=1",
                    "+dnssec",
                    "+noall",
                    "+comments",
                    "+answer",
                    "@127.0.0.1",
                    "-p",
                    str(frontdoor_port),
                    "cloudflare.com",
                    "A",
                ],
                text=True,
                capture_output=True,
                timeout=8,
                check=False,
            )
            assert signed.returncode == 0, signed.stderr
            assert "status: NOERROR," in signed.stdout
            assert re.search(r"^;; flags: .* ad(?: |;)", signed.stdout, re.MULTILINE)
            assert _public_a_record_answers(signed.stdout), signed.stdout

            dnssec = subprocess.run(
                [
                    dig,
                    *transport_args,
                    "+time=5",
                    "+tries=1",
                    "+noall",
                    "+comments",
                    "@127.0.0.1",
                    "-p",
                    str(frontdoor_port),
                    "dnssec-failed.org",
                    "A",
                ],
                text=True,
                capture_output=True,
                timeout=8,
                check=False,
            )
            assert dnssec.returncode == 0, dnssec.stderr
            assert "status: SERVFAIL," in dnssec.stdout

        # Exercise the real watchdog entry points, not just a generous dig
        # timeout in this fixture. Their previous two-second budget expired
        # before the two silent local hops could reach the working DoT stage.
        for watchdog in (HEALTHCHECK, SELFHEAL):
            source = _text(watchdog)
            function_names = (
                "dns_probe_timeout",
                "dns_a_answer",
                "dns_uncached_probe",
                "test_frontdoor_runtime",
                "test_system_endpoint",
            )
            functions = []
            for name in function_names:
                marker = f"{name}() {{"
                functions.append(marker + source.split(marker, 1)[1].split("\n}\n", 1)[0] + "\n}\n")
            result = subprocess.run(
                [
                    "/bin/zsh",
                    "-c",
                    f"FRONTDOOR_ADDRESS=127.0.0.1\nFRONTDOOR_PORT={frontdoor_port}\n"
                    f"EXPECTED_RESOLVER=127.0.0.1\nSYSTEM_DNS_PORT={frontdoor_port}\n"
                    + "\n".join(functions)
                    + "\ntest_frontdoor_runtime && test_system_endpoint",
                ],
                capture_output=True,
                text=True,
                timeout=35,
                check=False,
            )
            assert result.returncode == 0, f"{watchdog.name}: {result.stderr}"
    finally:
        frontdoor.terminate()
        try:
            frontdoor.wait(timeout=5)
        except subprocess.TimeoutExpired:
            frontdoor.kill()
            frontdoor.wait(timeout=5)
        blackholes.terminate()
        try:
            blackholes.wait(timeout=5)
        except subprocess.TimeoutExpired:
            blackholes.kill()
            blackholes.wait(timeout=5)


@pytest.mark.skipif(
    os.environ.get("NLX_RUN_LIVE_DOT_TESTS") != "1",
    reason="set NLX_RUN_LIVE_DOT_TESTS=1 for the bounded local fallback proof",
)
def test_live_concurrent_fallback_past_silent_primary_to_actual_dnscrypt(
    tmp_path: Path,
) -> None:
    coredns = Path("/Library/Application Support/NextLevelApex/coredns-frontdoor/coredns")
    dig = shutil.which("dig")
    assert coredns.exists() and dig is not None
    backend = subprocess.run(
        [dig, "+time=2", "+tries=1", "+short", "@127.0.0.1", "-p", "5053", "example.com", "A"],
        capture_output=True,
        text=True,
        timeout=4,
        check=False,
    )
    assert backend.returncode == 0 and _public_ipv4_answers(backend.stdout)
    frontdoor_port, primary_port = _unused_loopback_ports(2)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as silent_primary:
        silent_primary.bind(("127.0.0.1", primary_port))
        config = tmp_path / "Corefile"
        config.write_text(
            _text(FRONTDOOR)
            .replace(".:53 {", f".:{frontdoor_port} {{", 1)
            .replace("bind 127.0.0.2", "bind 127.0.0.1", 1)
            .replace("127.0.0.1:15053", f"127.0.0.1:{primary_port}"),
            encoding="utf-8",
        )
        process = subprocess.Popen(
            [str(coredns), "-quiet", "-conf", str(config)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            for _ in range(20):
                assert process.poll() is None
                try:
                    with socket.create_connection(("127.0.0.1", frontdoor_port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise AssertionError("isolated CoreDNS did not start within two seconds")

            def query(_: int) -> float:
                started = time.monotonic()
                result = subprocess.run(
                    [
                        dig,
                        "+time=6",
                        "+tries=1",
                        "+short",
                        "@127.0.0.1",
                        "-p",
                        str(frontdoor_port),
                        "example.com",
                        "A",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    check=False,
                )
                elapsed = time.monotonic() - started
                assert result.returncode == 0, result.stderr + result.stdout
                assert _public_ipv4_answers(result.stdout), result.stdout
                return elapsed

            with ThreadPoolExecutor(max_workers=20) as executor:
                durations = list(executor.map(query, range(20)))
            assert max(durations) < 6
            print(f"20 concurrent fallback queries: {min(durations):.3f}-{max(durations):.3f}s")
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

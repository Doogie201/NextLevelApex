#!/usr/bin/env python3
"""Qualify the signed native candidate on isolated loopback ports at one query/sec."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import secrets
import socket
import statistics
import struct
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import candidate

BINARY_SHA256 = '03c52933503595c22e654e07571d5849f2dd9b472cb5dd1ad1005bf29140c413'
_last_query = 0.0


def pace() -> None:
    global _last_query
    time.sleep(max(0, 1.01 - (time.monotonic() - _last_query)))
    _last_query = time.monotonic()


def free_port() -> int:
    with socket.socket() as stream:
        stream.bind(('127.0.0.1', 0))
        port = int(stream.getsockname()[1])
    candidate.validate_port(port)
    return port


def query(
    port: int, name: str, *, tcp: bool = False, kind: str = 'A', host: str = '127.0.0.1'
) -> dict[str, Any]:
    pace()
    result = subprocess.run(
        [
            '/usr/bin/dig',
            '@' + host,
            '-p',
            str(port),
            name,
            kind,
            '+time=3',
            '+tries=1',
            '+noall',
            '+comments',
            '+answer',
            '+stats',
            '+dnssec',
        ]
        + (['+tcp'] if tcp else []),
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    status = re.search(r'status: ([A-Z]+),', result.stdout)
    addresses = re.findall(r'\sIN\s+A\s+([0-9.]+)\s*$', result.stdout, re.M)
    return {
        'status': status[1] if status else 'NO_REPLY',
        'addresses': addresses,
        'exit': result.returncode,
        'evidence': result.stdout,
    }


@contextlib.contextmanager
def server(binary: Path, config: dict[str, Any], directory: Path) -> Iterator[int]:
    directory.mkdir(mode=0o700)
    config_path = directory / 'AdGuardHome.yaml'
    candidate.write_json(config_path, config)
    subprocess.run(
        [str(binary), '--check-config', '--config', str(config_path), '--work-dir', str(directory)],
        capture_output=True,
        check=True,
        timeout=15,
    )
    with (directory / 'process.log').open('wb') as log:
        process = subprocess.Popen(
            [
                str(binary),
                '--no-check-update',
                '--config',
                str(config_path),
                '--work-dir',
                str(directory),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(8):
                if process.poll() is not None:
                    raise RuntimeError('Native candidate exited before readiness')
                probe = query(config['dns']['port'], 'doubleclick.net')
                if probe['addresses'] == ['0.0.0.0']:
                    break
            else:
                raise RuntimeError('Native candidate did not become ready')
            yield process.pid
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def cached_round_trip(port: int, name: str) -> float:
    pace()
    ident = secrets.randbelow(65536)
    request = struct.pack('!HHHHHH', ident, 0x100, 1, 0, 0, 0)
    request += b''.join(bytes([len(label)]) + label.encode() for label in name.split('.'))
    request += b'\0' + struct.pack('!HH', 1, 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stream:
        stream.settimeout(3)
        start = time.perf_counter()
        stream.sendto(request, ('127.0.0.1', port))
        response, _ = stream.recvfrom(4096)
        elapsed = (time.perf_counter() - start) * 1000
    if (
        len(response) < 12
        or struct.unpack('!H', response[:2])[0] != ident
        or response[3] & 15
        or not struct.unpack('!H', response[6:8])[0]
    ):
        raise RuntimeError('Cached latency sample was not a valid successful DNS reply')
    return elapsed


def qualify(binary: Path, policy_path: Path, output: Path) -> dict[str, Any]:
    if os.geteuid() == 0:
        raise RuntimeError('Run candidate qualification as the owning user')
    if binary.is_symlink() or hashlib.sha256(binary.read_bytes()).hexdigest() != BINARY_SHA256:
        raise RuntimeError('Native executable differs from the signature-verified release')
    policy = json.loads(policy_path.read_text())
    output.mkdir(mode=0o700)
    results: dict[str, Any] = {
        'candidate_binary_sha256': BINARY_SHA256,
        'policy_sha256': candidate.sha256(policy_path),
        'policy_domains': len(policy['blocked']),
        'variants': {},
        'qualified_for_production': False,
    }
    port, web = free_port(), free_port()
    while web == port:
        web = free_port()
    config = candidate.build_config(policy, port, web)
    records: list[dict[str, Any]] = []
    with server(binary, config, output / 'normal') as pid:
        for tcp in (False, True):
            for name in (
                'example.com',
                'doubleclick.net',
                'nlx-native-qualification.invalid',
                'dnssec-failed.org',
            ):
                value = query(port, name, tcp=tcp)
                expected = (
                    'NXDOMAIN'
                    if name.endswith('.invalid')
                    else 'SERVFAIL' if name == 'dnssec-failed.org' else 'NOERROR'
                )
                if value['status'] != expected or (
                    name == 'doubleclick.net' and value['addresses'] != ['0.0.0.0']
                ):
                    raise RuntimeError(f'Candidate semantics failed for {name}: {value}')
                records.append({'name': name, 'tcp': tcp, **value})
        blocked = policy['blocked']
        # Deterministic coverage across the full imported set, without flooding.
        for index in sorted(
            {0, len(blocked) // 4, len(blocked) // 2, 3 * len(blocked) // 4, len(blocked) - 1}
        ):
            name = blocked[index]
            native, legacy = query(port, name), query(53, name, host='192.168.64.2')
            if native['addresses'] != ['0.0.0.0'] or legacy['addresses'] != ['0.0.0.0']:
                raise RuntimeError('Imported block decision differs from live Pi-hole')
            records.append(
                {
                    'domain_sha256': hashlib.sha256(name.encode()).hexdigest(),
                    'native_blocked': True,
                    'pihole_blocked': True,
                }
            )
        # Exact blocks must not widen to arbitrary subdomains.
        native = query(port, 'nlx-native-subdomain.doubleclick.net')
        legacy = query(53, 'nlx-native-subdomain.doubleclick.net', host='192.168.64.2')
        if (native['addresses'] == ['0.0.0.0']) != (legacy['addresses'] == ['0.0.0.0']):
            raise RuntimeError('Subdomain filtering parity failed')
        samples = [cached_round_trip(port, 'example.com') for _ in range(20)]
        results['cached_latency_ms'] = {
            'samples': len(samples),
            'p50': round(statistics.median(samples), 3),
            'p95': round(sorted(samples)[18], 3),
            'max': round(max(samples), 3),
        }
        results['normal_process'] = subprocess.check_output(
            ['/bin/ps', '-p', str(pid), '-o', 'rss=,%cpu='], text=True
        ).strip()
    # Prove provider independence and filtered fallback after an authenticated TLS failure.
    for mode in (
        'independent-provider',
        'certificate-failure-fallback',
        'all-certificate-failures',
    ):
        changed = json.loads(json.dumps(config))
        if mode == 'independent-provider':
            changed['dns']['upstream_dns'] = config['dns']['fallback_dns']
            changed['dns']['fallback_dns'] = []
        else:
            changed['dns']['upstream_dns'] = [
                candidate.dot_stamp('1.1.1.1', 'deliberately-wrong.invalid')
            ]
            changed['dns']['fallback_dns'] = (
                [] if mode == 'all-certificate-failures' else config['dns']['fallback_dns']
            )
        changed['dns']['cache_enabled'] = False
        with server(binary, changed, output / mode):
            answer = query(port, 'example.com')
            expected = 'SERVFAIL' if mode == 'all-certificate-failures' else 'NOERROR'
            if answer['status'] != expected:
                raise RuntimeError(f'{mode} failed: {answer}')
            if query(port, 'doubleclick.net')['addresses'] != ['0.0.0.0']:
                raise RuntimeError('Filtering disappeared during upstream failure')
            if (
                mode == 'independent-provider'
                and query(port, 'dnssec-failed.org')['status'] != 'SERVFAIL'
            ):
                raise RuntimeError('Independent provider did not reject bogus DNSSEC')
            results['variants'][mode] = 'passed'
    results['records'] = records
    results['qualified_features'] = [
        'signature-pinned binary',
        'UDP/TCP semantics',
        'imported exact block decisions',
        'subdomain parity',
        'DNSSEC bogus rejection',
        'independent encrypted upstream',
        'TLS-name rejection without plaintext fallback',
        'filtering during encrypted upstream failure',
    ]
    results['remaining_gates'] = [
        'packet-level bootstrap/egress proof',
        'production admin authentication',
        'root-owned installation and rollback',
        'real sleep/wake and seven-day normal-use observation',
    ]
    candidate.write_json(output / 'qualification.json', results)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--policy', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = qualify(args.binary, args.policy, args.output)
    print(json.dumps({key: value for key, value in result.items() if key != 'records'}, indent=2))


if __name__ == '__main__':
    main()

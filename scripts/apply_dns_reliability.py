#!/usr/bin/env python3
"""Activate a reviewed DNS reliability bundle as the owning user, under its lease."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

LABELS = ('com.nextlevelapex.dns-selfheal', 'com.nextlevelapex.dns-health')


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(
    argv: list[str], *, timeout: int = 90, capture: bool = True
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(argv, text=True, capture_output=capture, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(
            f'Command failed ({result.returncode}): {argv!r}'
            + (f'\n{result.stderr}' if capture else '')
        )
    return result


def reload_jobs(home: Path) -> None:
    domain = f'gui/{os.getuid()}'
    for label in LABELS:
        subprocess.run(
            ['/bin/launchctl', 'bootout', f'{domain}/{label}'],
            capture_output=True,
            check=False,
            timeout=15,
        )
        run(
            [
                '/bin/launchctl',
                'bootstrap',
                domain,
                str(home / 'Library/LaunchAgents' / f'{label}.plist'),
            ]
        )


def activate(bundle: Path) -> None:
    if os.geteuid() == 0:
        raise RuntimeError('The activation coordinator must run as the owning user')
    source = bundle / 'assets/bin/dns-watchdog-reconcile.sh'
    plan: dict[str, Any] = json.loads((bundle / 'user-plan.json').read_text())
    for relative, expected in plan['bundle_hashes'].items():
        path = bundle / relative
        if path.is_symlink() or digest(path) != expected:
            raise RuntimeError(f'Reviewed bundle drift: {relative}')
    for target, expected in plan['user_preimages'].items():
        path = Path(target)
        if path.is_symlink() or digest(path) != expected:
            raise RuntimeError(f'User preimage changed: {target}')
    home = Path.home()
    sentinel = home / 'Library/Application Support/NextLevelApex/.dns-cutover-in-progress'
    if not sentinel.is_file() or not os.environ.get('NEXTLEVELAPEX_DNS_CUTOVER_TOKEN'):
        raise RuntimeError('Canonical cutover lease required')
    backup = Path(
        tempfile.mkdtemp(prefix='dns-reliability-before-', dir=home / 'Library/Logs/NextLevelApex')
    )
    originals = {
        Path(target): backup / str(index) for index, target in enumerate(plan['user_preimages'])
    }
    for target, saved in originals.items():
        shutil.copy2(target, saved)
    root_backup = None
    root_stdout = ''
    user_mutated = False
    evidence: dict[str, Any] = {'phase': 'preflight', 'user_backup': str(backup)}
    try:
        # Root code is first copied to a private root-owned directory and hash
        # checked by a fixed shell bootstrap. The bundle is data, not root code.
        root_result = subprocess.run(
            plan['root_argv'], text=True, capture_output=True, timeout=600, check=False
        )
        root_stdout = root_result.stdout
        match = re.search(
            r'^APPLIED backup=(/private/var/backups/nla-dns-root-update-[A-Za-z0-9_-]+)$',
            root_stdout,
            re.M,
        )
        if not match:
            raise RuntimeError('Root updater did not return an exact backup receipt')
        root_backup = match[1]
        if root_result.returncode:
            raise RuntimeError(
                'Root updater failed after returning its receipt: ' + root_result.stderr
            )
        evidence['root_backup'] = root_backup
        user_mutated = True
        run(['/bin/sh', str(source), '--install'], timeout=90)
        corefile = home / 'Library/Application Support/NextLevelApex/coredns/Corefile'
        stage = corefile.with_name('Corefile.reliability-stage')
        if stage.exists() or stage.is_symlink():
            raise RuntimeError('Unsafe Corefile staging path already exists')
        shutil.copyfile(bundle / 'Corefile-user', stage)
        stage.chmod(0o600)
        stage.replace(corefile)
        run(['/bin/launchctl', 'kickstart', '-k', f'gui/{os.getuid()}/com.nextlevelapex.coredns'])
        reload_jobs(home)
        run(['/bin/sh', str(source), '--check'], timeout=90)
        evidence['phase'] = 'applied'
    except BaseException as error:
        failures = []
        # Even an interrupted updater can have completed the root transaction.
        if root_backup is None:
            match = re.search(
                r'^APPLIED backup=(/private/var/backups/nla-dns-root-update-[A-Za-z0-9_-]+)$',
                root_stdout,
                re.M,
            )
            root_backup = match[1] if match else None
        if root_backup is not None:
            try:
                rollback = [*plan['root_argv'][:-1], 'rollback', root_backup]
                run(rollback, timeout=180)
            except BaseException as rollback_error:
                failures.append('root rollback: ' + str(rollback_error))
        if user_mutated:
            for target, saved in originals.items():
                try:
                    stage = target.with_name(target.name + '.reliability-rollback')
                    shutil.copy2(saved, stage)
                    stage.replace(target)
                except BaseException as rollback_error:
                    failures.append('user rollback: ' + str(rollback_error))
            try:
                run(
                    [
                        '/bin/launchctl',
                        'kickstart',
                        '-k',
                        f'gui/{os.getuid()}/com.nextlevelapex.coredns',
                    ]
                )
                reload_jobs(home)
            except BaseException as rollback_error:
                failures.append('user service restore: ' + str(rollback_error))
        evidence.update(phase='failed', error=str(error), rollback_failures=failures)
        raise
    finally:
        output = bundle / 'activation-result.json'
        output.write_text(json.dumps(evidence, indent=2) + '\n')
        output.chmod(0o600)
    print('DNS_RELIABILITY_APPLIED root_backup=' + str(root_backup), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--inside-lease', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    if args.inside_lease:
        activate(bundle)
        return 0
    # The same reviewed coordinator is executed in the authenticated lease scope.
    lease = bundle / 'assets/bin/nextlevelapex-dns-cutover-lease.sh'
    result = subprocess.run(
        [
            '/bin/sh',
            str(lease),
            '--seconds',
            '900',
            '--',
            sys.executable,
            str(Path(__file__).resolve()),
            '--bundle',
            str(bundle),
            '--inside-lease',
        ],
        check=False,
    )
    if result.returncode == 0:
        run(['/bin/launchctl', 'kickstart', f'gui/{os.getuid()}/com.nextlevelapex.dns-health'])
    return result.returncode


if __name__ == '__main__':
    raise SystemExit(main())

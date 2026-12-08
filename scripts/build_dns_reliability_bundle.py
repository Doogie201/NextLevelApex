#!/usr/bin/env python3
"""Freeze a reviewed root/user update bundle without changing installed services."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_updater() -> Any:
    spec = importlib.util.spec_from_file_location(
        'root_update_builder', ROOT / 'scripts/apply_dns_root_update.py'
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_activation() -> Any:
    spec = importlib.util.spec_from_file_location(
        'dns_activation_builder', ROOT / 'scripts/apply_dns_reliability.py'
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build(output: Path) -> dict[str, Any]:
    if os.geteuid() == 0:
        raise ValueError('Build as the owning user, not root')
    subprocess.run(
        [sys.executable, str(ROOT / 'scripts/sync_dns_contracts.py'), '--check'], check=True
    )
    updater = load_updater()
    activation = load_activation()
    if activation.PYTHON != updater.PYTHON:
        raise ValueError('Coordinator and root updater require different interpreters')
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise ValueError('Refusing to replace an existing bundle')
    output.mkdir(mode=0o700, parents=True)
    sources = {
        'frontdoor': ROOT / 'assets/coredns/Corefile-frontdoor',
        'pf_anchor': ROOT / 'assets/pf/com.nextlevelapex.dns',
        'pf_guard': ROOT / 'assets/bin/dns-pf-ensure.sh',
        'pf_enable': ROOT / 'assets/bin/dns-pf-enable.sh',
    }
    manifest: dict[str, Any] = {
        'version': 1,
        'installer_sha256': digest(ROOT / 'scripts/apply_dns_root_update.py'),
        'files': {},
        'protected': {},
    }
    for key, (target, mode, asset) in updater.TARGETS.items():
        current = Path(target)
        metadata = current.lstat()
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != 0
            or metadata.st_gid != 0
            or stat.S_IMODE(metadata.st_mode) != mode
        ):
            raise ValueError('Unsafe root preimage: ' + target)
        shutil.copyfile(sources[key], output / asset)
        manifest['files'][key] = {
            'target': target,
            'mode': mode,
            'asset': asset,
            'before_sha256': digest(current),
            'after_sha256': digest(output / asset),
        }
    for target in updater.PROTECTED:
        manifest['protected'][target] = digest(Path(target))
    manifest_path = output / 'manifest.json'
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')
    manifest_hash = digest(manifest_path)
    updater.read_bundle(str(output), manifest_hash)
    shutil.copyfile(ROOT / 'scripts/apply_dns_root_update.py', output / 'apply_dns_root_update.py')
    shutil.copyfile(ROOT / 'scripts/apply_dns_reliability.py', output / 'apply_dns_reliability.py')
    shutil.copytree(ROOT / 'assets', output / 'assets')
    # Render the same user Corefile validated by the repository runtime.
    sys.path.insert(0, str(ROOT))
    from nextlevelapex.tasks import dns_stack_runtime as runtime

    settings, _ = runtime.load_dns_settings({})
    (output / 'Corefile-user').write_text(runtime.render_coredns_config(settings))
    home = Path.home()
    user_files = sorted(activation.user_targets(home))
    if settings.coredns_config_path not in user_files:
        raise ValueError('Rendered Corefile target is outside the fixed activation scope')
    plan = {
        'manifest_sha256': manifest_hash,
        'installer_sha256': manifest['installer_sha256'],
        'user_preimages': {str(path): activation.digest(path) for path in user_files},
        'bundle_hashes': {
            str(path.relative_to(output)): digest(path)
            for path in output.rglob('*')
            if path.is_file()
        },
    }
    (output / 'user-plan.json').write_text(json.dumps(plan, indent=2) + '\n')
    plan_hash = digest(output / 'user-plan.json')
    coordinator_hash = digest(output / 'apply_dns_reliability.py')
    launcher = (
        '#!/bin/sh\nset -eu\nexec '
        + shlex.join(
            [
                updater.PYTHON,
                '-I',
                '-S',
                '-c',
                activation.COORDINATOR_LOADER,
                str(output / 'apply_dns_reliability.py'),
                coordinator_hash,
                '--bundle',
                str(output),
                '--plan-sha256',
                plan_hash,
            ]
        )
        + '\n'
    )
    (output / 'Apply DNS Reliability.command').write_text(launcher)
    (output / 'Apply DNS Reliability.command').chmod(0o700)
    print('Prepared bundle: ' + str(output))
    print('Manifest SHA256: ' + manifest_hash)
    print('Plan SHA256: ' + plan_hash)
    print('Coordinator SHA256: ' + coordinator_hash)
    print('Launcher SHA256: ' + digest(output / 'Apply DNS Reliability.command'))
    return plan


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    build(parser.parse_args().output)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

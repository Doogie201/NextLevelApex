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


def build(output: Path) -> dict[str, Any]:
    if os.geteuid() == 0:
        raise ValueError('Build as the owning user, not root')
    subprocess.run(
        [sys.executable, str(ROOT / 'scripts/sync_dns_contracts.py'), '--check'], check=True
    )
    updater = load_updater()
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
    program_hash = manifest['installer_sha256']
    bootstrap = f'''set -eu
PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH
unset ENV BASH_ENV CDPATH PERL5LIB PERL5OPT PYTHONPATH PYTHONHOME
bundle=$1
mode=$2
private=$(/usr/bin/mktemp -d /private/var/run/nla-dns-installer.XXXXXXXX)
trap '/bin/rm -rf "$private"' EXIT HUP INT TERM
/usr/bin/install -o root -g wheel -m 700 "$bundle/apply_dns_root_update.py" "$private/apply.py"
actual=$(/usr/bin/shasum -a 256 "$private/apply.py" | /usr/bin/awk '{{print $1}}')
[ "$actual" = "{program_hash}" ] || {{ echo 'Installer hash mismatch' >&2; exit 73; }}
case "$mode" in
apply) {shlex.quote(updater.PYTHON)} -I -S "$private/apply.py" --bundle "$bundle" --manifest-sha256 {manifest_hash} ;;
rollback) {shlex.quote(updater.PYTHON)} -I -S "$private/apply.py" --rollback-backup "$3" --manifest-sha256 {manifest_hash} ;;
*) exit 64 ;;
esac
'''
    root_argv = [
        '/usr/bin/sudo',
        '/bin/sh',
        '-c',
        bootstrap,
        'nla-dns-root-update',
        str(output),
        'apply',
    ]
    home = Path.home()
    user_bin = home / 'Library/Application Support/NextLevelApex/bin'
    user_files = [
        user_bin / name
        for name in (
            'dns-stack-healthcheck.sh',
            'dns-stack-selfheal.sh',
            'nextlevelapex-dns-cutover-lease.sh',
            'nextlevelapex-dns-process-supervisor.sh',
        )
    ]
    user_files += [
        home / 'Library/LaunchAgents' / (label + '.plist')
        for label in ('com.nextlevelapex.dns-health', 'com.nextlevelapex.dns-selfheal')
    ]
    user_files.append(settings.coredns_config_path)
    plan = {
        'root_argv': root_argv,
        'manifest_sha256': manifest_hash,
        'user_preimages': {str(path): digest(path) for path in user_files},
        'bundle_hashes': {
            str(path.relative_to(output)): digest(path)
            for path in output.rglob('*')
            if path.is_file()
        },
    }
    (output / 'user-plan.json').write_text(json.dumps(plan, indent=2) + '\n')
    launcher = (
        '#!/bin/sh\nset -eu\nexec '
        + shlex.quote(sys.executable)
        + ' '
        + shlex.quote(str(output / 'apply_dns_reliability.py'))
        + ' --bundle '
        + shlex.quote(str(output))
        + '\n'
    )
    (output / 'Apply DNS Reliability.command').write_text(launcher)
    (output / 'Apply DNS Reliability.command').chmod(0o700)
    print('Prepared bundle: ' + str(output))
    print('Manifest SHA256: ' + manifest_hash)
    return plan


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    build(parser.parse_args().output)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

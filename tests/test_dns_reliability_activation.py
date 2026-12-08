from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    'dns_activation', ROOT / 'scripts/apply_dns_reliability.py'
)
assert SPEC and SPEC.loader
activation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(activation)


@pytest.fixture
def staged(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    bundle = tmp_path / 'bundle'
    bundle.mkdir()
    (home / 'Library/Logs/NextLevelApex').mkdir(parents=True)
    core = home / 'Library/Application Support/NextLevelApex/coredns/Corefile'
    core.parent.mkdir(parents=True)
    core.write_text('old-user-corefile\n')
    sentinel = home / 'Library/Application Support/NextLevelApex/.dns-cutover-in-progress'
    sentinel.write_text('test-only lease\n')
    (bundle / 'Corefile-user').write_text('new-user-corefile\n')
    reconciler = bundle / 'assets/bin/dns-watchdog-reconcile.sh'
    reconciler.parent.mkdir(parents=True)
    reconciler.write_text('# fixture\n')
    plan = {
        'root_argv': ['sudo', 'reviewed-private-root-bootstrap', 'apply'],
        'bundle_hashes': {
            str(p.relative_to(bundle)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in bundle.rglob('*')
            if p.is_file()
        },
        'user_preimages': {str(core): hashlib.sha256(core.read_bytes()).hexdigest()},
    }
    (bundle / 'user-plan.json').write_text(json.dumps(plan))
    monkeypatch.setattr(activation.Path, 'home', lambda: home)
    monkeypatch.setattr(activation.os, 'geteuid', lambda: 501)
    monkeypatch.setenv('NEXTLEVELAPEX_DNS_CUTOVER_TOKEN', 'fixture-only')
    calls = []
    monkeypatch.setattr(activation, 'reload_jobs', lambda home: calls.append(['reload-user-jobs']))
    monkeypatch.setattr(
        activation,
        'run',
        lambda argv, **kwargs: calls.append(argv) or subprocess.CompletedProcess(argv, 0, '', ''),
    )
    monkeypatch.setattr(
        activation.subprocess,
        'run',
        lambda argv, **kwargs: calls.append(argv)
        or subprocess.CompletedProcess(
            argv, 0, 'APPLIED backup=/private/var/backups/nla-dns-root-update-test\n', ''
        ),
    )
    return bundle, core, calls


def test_success_installs_user_config_only_after_root_receipt(staged):
    bundle, core, calls = staged
    activation.activate(bundle)
    assert core.read_text() == 'new-user-corefile\n'
    assert calls[0][-1] == 'apply'
    assert any('--install' in command for command in calls)
    assert json.loads((bundle / 'activation-result.json').read_text())['phase'] == 'applied'


def test_user_install_failure_restores_root_then_exact_user_files(staged, monkeypatch):
    bundle, core, calls = staged

    def inject(argv, **kwargs):
        calls.append(argv)
        if '--install' in argv:
            core.write_text('partial-install\n')
            raise RuntimeError('injected user install failure')
        return subprocess.CompletedProcess(argv, 0, '', '')

    monkeypatch.setattr(activation, 'run', inject)
    with pytest.raises(RuntimeError, match='injected'):
        activation.activate(bundle)
    assert core.read_text() == 'old-user-corefile\n'
    rollback_index = next(i for i, command in enumerate(calls) if 'rollback' in command)
    reload_index = calls.index(['reload-user-jobs'])
    assert rollback_index < reload_index
    assert json.loads((bundle / 'activation-result.json').read_text())['rollback_failures'] == []


def test_failed_root_evidence_write_with_success_receipt_still_rolls_back(staged, monkeypatch):
    bundle, core, calls = staged
    monkeypatch.setattr(
        activation.subprocess,
        'run',
        lambda argv, **kwargs: subprocess.CompletedProcess(
            argv,
            1,
            'APPLIED backup=/private/var/backups/nla-dns-root-update-test\n',
            'receipt writer failed',
        ),
    )
    with pytest.raises(RuntimeError, match='returning its receipt'):
        activation.activate(bundle)
    assert any('rollback' in command for command in calls)
    assert core.read_text() == 'old-user-corefile\n'


@pytest.mark.parametrize('tamper_user', [False, True])
def test_changed_bundle_or_user_preimage_never_reaches_root(staged, tamper_user):
    bundle, core, calls = staged
    changed = core if tamper_user else bundle / 'Corefile-user'
    changed.write_text('concurrent edit\n')
    with pytest.raises(RuntimeError, match=r'drift|preimage changed'):
        activation.activate(bundle)
    assert calls == []
    assert changed.read_text() == 'concurrent edit\n'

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
BACKUP = '/private/var/backups/nla-dns-root-update-test'


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def staged(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    bundle = tmp_path / 'bundle'
    bundle.mkdir()
    (home / 'Library/Logs/NextLevelApex').mkdir(parents=True)
    for path in activation.user_targets(home):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('original user asset\n')
        path.chmod(0o600)
    core = home / 'Library/Application Support/NextLevelApex/coredns/Corefile'
    core.write_text('old-user-corefile\n')
    sentinel = core.parent.parent / '.dns-cutover-in-progress'
    sentinel.write_text('test-only lease\n')
    (bundle / 'Corefile-user').write_text('new-user-corefile\n')
    reconciler = bundle / 'assets/bin/dns-watchdog-reconcile.sh'
    reconciler.parent.mkdir(parents=True)
    reconciler.write_text('# fixture\n')
    (bundle / 'manifest.json').write_text('{}\n')
    (bundle / 'apply_dns_root_update.py').write_text('# mocked root program\n')
    plan = {
        'manifest_sha256': sha((bundle / 'manifest.json').read_bytes()),
        'installer_sha256': sha((bundle / 'apply_dns_root_update.py').read_bytes()),
        'bundle_hashes': {
            str(p.relative_to(bundle)): sha(p.read_bytes())
            for p in bundle.rglob('*')
            if p.is_file()
        },
        'user_preimages': {
            str(path): sha(path.read_bytes()) for path in activation.user_targets(home)
        },
    }
    encoded = json.dumps(plan).encode()
    (bundle / 'user-plan.json').write_bytes(encoded)
    monkeypatch.setattr(activation.Path, 'home', lambda: home)
    monkeypatch.setattr(activation.os, 'geteuid', lambda: 501)
    monkeypatch.setenv('NEXTLEVELAPEX_DNS_CUTOVER_TOKEN', 'fixture-only')
    calls = []
    monkeypatch.setattr(activation.time, 'sleep', lambda _: None)

    def user_run(argv, **kwargs):
        calls.append(argv)
        address = '0.0.0.0' if 'doubleclick.net' in argv else '93.184.216.34'
        stdout = f';; status: NOERROR,\nexample.com. 60 IN A {address}\n'
        return subprocess.CompletedProcess(argv, 0, stdout, '')

    monkeypatch.setattr(activation, 'reload_jobs', lambda home: calls.append(['reload-user-jobs']))
    monkeypatch.setattr(activation, 'run', user_run)
    monkeypatch.setattr(
        activation.subprocess,
        'run',
        lambda argv, **kwargs: calls.append(argv)
        or subprocess.CompletedProcess(
            argv, 0, f'PREPARED backup={BACKUP}\nAPPLIED backup={BACKUP}\n', ''
        ),
    )
    return bundle, core, calls, sha(encoded)


def test_success_installs_user_config_only_after_root_receipt(staged):
    bundle, core, calls, plan_hash = staged
    activation.activate(bundle, plan_hash)
    assert core.read_text() == 'new-user-corefile\n'
    assert calls[0][:5] == ['/usr/bin/sudo', '-n', '/bin/sh', '-c', calls[0][4]]
    assert calls[0][-1] == 'apply'
    assert any('--install' in command for command in calls)
    assert json.loads((bundle / 'activation-result.json').read_text())['phase'] == 'applied'
    assert sum(c[0] == '/usr/bin/dig' for c in calls) == 4


def test_check_only_verifies_real_scope_without_authentication_or_mutation(staged, monkeypatch):
    bundle, core, calls, plan_hash = staged
    monkeypatch.setattr(
        activation.sys,
        'argv',
        ['coordinator', '--bundle', str(bundle), '--plan-sha256', plan_hash, '--check-only'],
    )
    assert activation.main() == 0
    assert calls == []
    assert core.read_text() == 'old-user-corefile\n'
    assert not (bundle / 'activation-result.json').exists()


def test_user_install_failure_restores_root_then_exact_user_files(staged, monkeypatch):
    bundle, core, calls, plan_hash = staged

    def inject(argv, **kwargs):
        calls.append(argv)
        if '--install' in argv:
            core.write_text('partial-install\n')
            raise RuntimeError('injected user install failure')
        return subprocess.CompletedProcess(argv, 0, '', '')

    monkeypatch.setattr(activation, 'run', inject)
    with pytest.raises(RuntimeError, match='injected'):
        activation.activate(bundle, plan_hash)
    assert core.read_text() == 'old-user-corefile\n'
    assert next(i for i, c in enumerate(calls) if 'rollback' in c) < calls.index(
        ['reload-user-jobs']
    )
    result = json.loads((bundle / 'activation-result.json').read_text())
    assert result['rollback_failures'] == []
    assert result['root_state'] == 'restored'


def test_failed_final_dns_proof_restores_root_and_user_configuration(staged, monkeypatch):
    bundle, core, calls, plan_hash = staged

    def failure():
        assert core.read_text() == 'new-user-corefile\n'
        raise RuntimeError('final filtering proof failed')

    monkeypatch.setattr(activation, 'verify_dns_behavior', failure)
    with pytest.raises(RuntimeError, match='final filtering proof failed'):
        activation.activate(bundle, plan_hash)
    assert core.read_text() == 'old-user-corefile\n'
    assert any('rollback' in command for command in calls)


def test_final_proof_retries_transient_unfiltered_fallback_then_requires_udp_and_tcp(
    staged, monkeypatch
):
    _, _, calls, _ = staged
    original = activation.run
    failed_block = False

    def transient(argv, **kwargs):
        nonlocal failed_block
        if 'doubleclick.net' in argv and not failed_block:
            failed_block = True
            calls.append(argv)
            return subprocess.CompletedProcess(
                argv, 0, ';; status: NOERROR,\nx. 60 IN A 1.2.3.4\n', ''
            )
        return original(argv, **kwargs)

    monkeypatch.setattr(activation, 'run', transient)
    activation.verify_dns_behavior()
    assert failed_block
    assert len(calls) == 6
    assert sum('+tcp' in c for c in calls) == 2


@pytest.mark.parametrize('receipt', ['PREPARED', 'APPLIED'])
def test_failed_root_with_recovery_receipt_rolls_back(staged, monkeypatch, receipt):
    bundle, core, calls, plan_hash = staged
    monkeypatch.setattr(
        activation.subprocess,
        'run',
        lambda argv, **kwargs: subprocess.CompletedProcess(
            argv,
            1,
            f'{receipt} backup={BACKUP}\n',
            'receipt writer failed',
        ),
    )
    with pytest.raises(RuntimeError, match='Root updater failed'):
        activation.activate(bundle, plan_hash)
    assert any('rollback' in command for command in calls)
    assert not any('--install' in command for command in calls)
    assert core.read_text() == 'old-user-corefile\n'


def test_timeout_uses_partial_prepared_receipt_for_root_rollback(staged, monkeypatch):
    bundle, core, calls, plan_hash = staged

    def timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 600, output=f'PREPARED backup={BACKUP}\n'.encode())

    monkeypatch.setattr(activation.subprocess, 'run', timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        activation.activate(bundle, plan_hash)
    assert any('rollback' in command for command in calls)
    assert json.loads((bundle / 'activation-result.json').read_text())['root_state'] == 'restored'
    assert core.read_text() == 'old-user-corefile\n'


def test_failed_root_command_evidence_reaches_user_receipt(staged, monkeypatch):
    bundle, _, _, plan_hash = staged
    commands = [{'argv': ['/usr/bin/dig', '@127.0.0.2', 'example.com'], 'exit': 9}]
    monkeypatch.setattr(
        activation.subprocess,
        'run',
        lambda argv, **kwargs: subprocess.CompletedProcess(
            argv,
            1,
            f'PREPARED backup={BACKUP}\nROOT_COMMAND_EVIDENCE={json.dumps(commands)}\n',
            'DNS readiness failure',
        ),
    )
    with pytest.raises(RuntimeError, match='DNS readiness failure'):
        activation.activate(bundle, plan_hash)
    result = json.loads((bundle / 'activation-result.json').read_text())
    assert result['root_commands'] == commands
    assert result['root_state'] == 'restored'


def test_root_rollback_failure_records_exact_recovery_path(staged, monkeypatch):
    bundle, _, calls, plan_hash = staged

    def fail(argv, **kwargs):
        calls.append(argv)
        if '--install' in argv or 'rollback' in argv:
            raise RuntimeError('injected failure')
        return subprocess.CompletedProcess(argv, 0, '', '')

    monkeypatch.setattr(activation, 'run', fail)
    with pytest.raises(RuntimeError, match='injected'):
        activation.activate(bundle, plan_hash)
    result = json.loads((bundle / 'activation-result.json').read_text())
    assert result['root_state'] == 'unverified'
    assert result['root_backup'] == BACKUP
    assert result['rollback_failures']


@pytest.mark.parametrize('tamper_user', [False, True])
def test_changed_bundle_or_user_preimage_never_reaches_root(staged, tamper_user):
    bundle, core, calls, plan_hash = staged
    changed = core if tamper_user else bundle / 'Corefile-user'
    changed.write_text('concurrent edit\n')
    with pytest.raises(RuntimeError, match=r'drift|preimage changed'):
        activation.activate(bundle, plan_hash)
    assert calls == []
    assert changed.read_text() == 'concurrent edit\n'


@pytest.mark.parametrize('tamper', ['root_argv', 'rewrite_hashes'])
def test_plan_tampering_cannot_rewrite_privileged_command_or_hashes(staged, tamper):
    bundle, _, calls, plan_hash = staged
    path = bundle / 'user-plan.json'
    plan = json.loads(path.read_text())
    if tamper == 'root_argv':
        plan['root_argv'] = ['/usr/bin/sudo', '/bin/sh', '-c', 'unapproved command']
    else:
        (bundle / 'Corefile-user').write_text('unauthorized replacement\n')
        plan['bundle_hashes']['Corefile-user'] = sha((bundle / 'Corefile-user').read_bytes())
    path.write_text(json.dumps(plan))
    with pytest.raises(RuntimeError, match='plan hash mismatch'):
        activation.activate(bundle, plan_hash)
    assert calls == []


def test_even_explicitly_pinned_plan_cannot_supply_executable_root_arguments(staged):
    bundle, _, calls, _ = staged
    path = bundle / 'user-plan.json'
    plan = json.loads(path.read_text())
    plan['root_argv'] = ['arbitrary executable']
    path.write_text(json.dumps(plan))
    with pytest.raises(RuntimeError, match='root command arguments are not accepted'):
        activation.activate(bundle, sha(path.read_bytes()))
    assert calls == []


def test_plan_symlink_is_refused_before_any_effect(staged):
    bundle, _, calls, plan_hash = staged
    plan = bundle / 'user-plan.json'
    target = bundle / 'relocated-plan.json'
    plan.rename(target)
    plan.symlink_to(target)
    with pytest.raises(OSError):
        activation.activate(bundle, plan_hash)
    assert calls == []


def test_conflicting_root_receipts_record_unverified_state(staged, monkeypatch):
    bundle, _, _, plan_hash = staged
    monkeypatch.setattr(
        activation.subprocess,
        'run',
        lambda argv, **kwargs: subprocess.CompletedProcess(
            argv,
            0,
            f'PREPARED backup={BACKUP}\nAPPLIED backup={BACKUP}-other\n',
            '',
        ),
    )
    with pytest.raises(RuntimeError, match='Conflicting root backup'):
        activation.activate(bundle, plan_hash)
    result = json.loads((bundle / 'activation-result.json').read_text())
    assert result['root_state'] == 'unverified'
    assert result['phase'] == 'failed'


@pytest.mark.parametrize('tamper', [False, True])
def test_coordinator_loader_verifies_captured_bytes_before_execution(tmp_path, tamper):
    script = tmp_path / 'coordinator.py'
    marker = tmp_path / 'executed'
    script.write_text('import pathlib, sys\npathlib.Path(sys.argv[1]).write_text("ok")\n')
    expected = sha(script.read_bytes())
    if tamper:
        script.write_text('import pathlib, sys\npathlib.Path(sys.argv[1]).write_text("tampered")\n')
    result = subprocess.run(
        [
            activation.PYTHON,
            '-I',
            '-S',
            '-c',
            activation.COORDINATOR_LOADER,
            str(script),
            expected,
            str(marker),
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == (1 if tamper else 0), result.stderr
    assert marker.exists() is not tamper
    if not tamper:
        assert marker.read_text() == 'ok'

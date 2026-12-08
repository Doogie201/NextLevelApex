from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    'dns_contract_generation', ROOT / 'scripts/sync_dns_contracts.py'
)
assert SPEC and SPEC.loader
sync = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync)


@pytest.fixture
def tree(tmp_path):
    files = {
        *sync.ROOT_ASSETS.values(),
        *sync.WATCHDOGS,
        *sync.PF_GUARDS,
        sync.DIAGNOSE,
        sync.RECONCILER,
        Path('nextlevelapex/tasks/dns_stack_runtime.py'),
        Path('assets/coredns/Corefile.j2'),
    }
    for relative in files:
        destination = tmp_path / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, destination)
    return tmp_path


def test_canonical_change_requires_regeneration_and_is_idempotent(tree):
    original, expected = sync.generate(tree)
    assert original == expected
    anchor = tree / 'assets/pf/com.nextlevelapex.dns'
    anchor.write_text('# reviewed comment change\n' + anchor.read_text())
    original, changed = sync.generate(tree)
    assert original != changed
    for path, content in changed.items():
        (tree / path).write_text(content)
    current, repeated = sync.generate(tree)
    assert current == repeated
    assert 'reviewed comment change' in anchor.read_text()


def test_unknown_pf_semantics_are_refused_without_consumer_writes(tree):
    before, _ = sync.generate(tree)
    anchor = tree / 'assets/pf/com.nextlevelapex.dns'
    anchor.write_text(anchor.read_text() + '\nrdr on en0 proto udp to port 53 -> 8.8.8.8\n')
    with pytest.raises(ValueError, match='unsupported canonical PF rule'):
        sync.generate(tree)
    assert {path: (tree / path).read_text() for path in before} == before


def test_failed_generation_write_restores_all_consumer_preimages(tree, monkeypatch):
    before, _ = sync.generate(tree)
    anchor = tree / 'assets/pf/com.nextlevelapex.dns'
    anchor.write_text('# reviewed digest change\n' + anchor.read_text())
    original = sync._atomic_write
    writes = 0

    def inject(path, content, mode):
        nonlocal writes
        writes += 1
        if writes == 2:
            raise OSError('injected generation write failure')
        return original(path, content, mode)

    monkeypatch.setattr(sync, 'ROOT', tree)
    monkeypatch.setattr(sync, '_atomic_write', inject)
    monkeypatch.setattr(sys, 'argv', ['sync_dns_contracts.py', '--write'])
    assert sync.main() == 2
    assert {path: (tree / path).read_text() for path in before} == before


def test_symlinked_canonical_input_is_not_followed(tree):
    anchor = tree / 'assets/pf/com.nextlevelapex.dns'
    original = anchor.with_name('original')
    anchor.rename(original)
    anchor.symlink_to(original)
    with pytest.raises(ValueError, match='symlinked input'):
        sync.generate(tree)

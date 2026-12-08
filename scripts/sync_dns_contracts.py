#!/usr/bin/env python3
"""Generate embedded DNS contracts from repository assets; never touch the host.

Canonical inputs are assets/coredns/Corefile-frontdoor, Corefile.j2 and
assets/pf/com.nextlevelapex.dns. Template bindings come from literal runtime
constants. Privileged consumers retain embedded data and never import this
generator, repository code, or user-owned configuration at runtime.

Binary SHA-256 pins remain explicit release pins: their binaries are not shipped
in this repository. Asset pins are calculated after generating the root guards.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WATCHDOGS = (
    Path("assets/bin/dns-stack-healthcheck.sh"),
    Path("assets/bin/dns-stack-selfheal.sh"),
)
PF_GUARDS = (Path("assets/bin/dns-pf-enable.sh"), Path("assets/bin/dns-pf-ensure.sh"))
DIAGNOSE = Path("nextlevelapex/core/dns_diagnose.py")
RECONCILER = Path("assets/bin/dns-watchdog-reconcile.sh")
ROOT_ASSETS = {
    "SOURCE_FRONTDOOR_CONFIG": Path("assets/coredns/Corefile-frontdoor"),
    "SOURCE_FRONTDOOR_PLIST": Path(
        "assets/launch_daemons/com.nextlevelapex.coredns-frontdoor.plist"
    ),
    "SOURCE_ALIAS_PLIST": Path("assets/launch_daemons/com.nextlevelapex.lo0-alias.plist"),
    "SOURCE_PF_ANCHOR": Path("assets/pf/com.nextlevelapex.dns"),
    "SOURCE_PF_GUARD": PF_GUARDS[1],
    "SOURCE_PF_GUARD_PLIST": Path("assets/launch_daemons/com.nextlevelapex.dns-pf.plist"),
    "SOURCE_PF_ENABLE": PF_GUARDS[0],
    "SOURCE_PF_ENABLE_PLIST": Path("assets/launch_daemons/com.nextlevelapex.dns-pf-enable.plist"),
}
WATCHDOG_PINS = {
    "FRONTDOOR_CONFIG_SHA256": "SOURCE_FRONTDOOR_CONFIG",
    "PF_ANCHOR_SHA256": "SOURCE_PF_ANCHOR",
    "PF_GUARD_SCRIPT_SHA256": "SOURCE_PF_GUARD",
    "PF_GUARD_PLIST_SHA256": "SOURCE_PF_GUARD_PLIST",
    "PF_ENABLE_SCRIPT_SHA256": "SOURCE_PF_ENABLE",
    "PF_ENABLE_PLIST_SHA256": "SOURCE_PF_ENABLE_PLIST",
}
DIAGNOSE_PINS = {
    "FRONTDOOR_CONFIG_SHA256": "SOURCE_FRONTDOOR_CONFIG",
    "FRONTDOOR_PLIST_SHA256": "SOURCE_FRONTDOOR_PLIST",
    "FRONTDOOR_ALIAS_PLIST_SHA256": "SOURCE_ALIAS_PLIST",
    "PF_ANCHOR_SHA256": "SOURCE_PF_ANCHOR",
    "PF_GUARD_PROGRAM_SHA256": "SOURCE_PF_GUARD",
    "PF_GUARD_PLIST_SHA256": "SOURCE_PF_GUARD_PLIST",
    "PF_ENABLE_PROGRAM_SHA256": "SOURCE_PF_ENABLE",
    "PF_ENABLE_PLIST_SHA256": "SOURCE_PF_ENABLE_PLIST",
}


def _read(root: Path, relative: Path) -> str:
    path = root / relative
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing, nonregular or symlinked input: {relative}")
    return path.read_text(encoding="utf-8")


def _normalized(text: str, *, squeeze: bool = True) -> str:
    lines = [line.partition("#")[0].strip() for line in text.splitlines()]
    return "\n".join(" ".join(line.split()) if squeeze else line for line in lines if line)


def _literal_constants(source: str) -> dict[str, str | int]:
    values: dict[str, str | int] = {}
    for node in ast.parse(source).body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str | int)
        ):
            values[node.targets[0].id] = node.value.value
    return values


def _render_user_corefile(template: str, constants: dict[str, str | int]) -> str:
    bindings = {
        "LISTEN_PORT": str(constants["COREDNS_PORT"]),
        "LISTEN_ADDRESS": str(constants["COREDNS_ADDRESS"]),
        "PIHOLE_UPSTREAM": f"{constants['EXPECTED_RESOLVER_IP']}:53",
    }
    rendered = re.sub(r"{{\s*([A-Z_]+)\s*}}", lambda match: bindings[match[1]], template)
    if "{{" in rendered or "{%" in rendered:
        raise ValueError("unsupported Corefile template expression")
    return rendered


def _replace_once(source: str, pattern: str, replacement: str, label: str) -> str:
    result, count = re.subn(pattern, lambda _: replacement, source, flags=re.MULTILINE)
    if count != 1:
        raise ValueError(f"expected one {label}, found {count}")
    return result


def _shell_expected(source: str, function: str, value: str, variable: str = "expected") -> str:
    marker = f"{function}() {{"
    if marker not in source:
        marker = f"{function}()\n{{"
    start = source.index(marker)
    following = re.search(
        r"^[A-Za-z_][A-Za-z0-9_]*\(\)(?:[ \t]*\{|\n\{)",
        source[start + len(marker) :],
        flags=re.MULTILINE,
    )
    if following is None:
        raise ValueError(f"missing boundary after {function}")
    end = start + len(marker) + following.start()
    block = source[start:end]
    # Quote literal data safely even if a future configuration contains shell
    # metacharacters. The generator never executes a canonical input.
    pattern = rf"^( +){variable}=([\"'])(?:.|\n)*?\2$"
    assignment = re.search(pattern, block, flags=re.MULTILINE)
    if assignment is None:
        raise ValueError(f"missing {function} embedded contract")
    indent, quote = assignment[1], assignment[2]
    if quote == "'":
        escaped = value.replace("'", "'\"'\"'")
    else:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        escaped = escaped.replace("$", "\\$").replace("`", "\\`")
    block = _replace_once(
        block,
        pattern,
        f"{indent}{variable}={quote}{escaped}{quote}",
        f"{function} embedded contract",
    )
    return source[:start] + block + source[end:]


def _pin(source: str, name: str, digest: str, *, python: bool = False) -> str:
    assignment = f'{name} = "{digest}"' if python else f'{name}="{digest}"'
    return _replace_once(source, rf'^{name}\s*=\s*"[^"\n]*"$', assignment, name)


def _expanded_pf_rules(policy: str) -> list[str]:
    # This intentionally implements only the canonical, stateless no-NAT policy
    # grammar. New PF features need an explicit renderer/security review rather
    # than producing guesses about pfctl's rendering.
    rules: list[str] = []
    for line in policy.splitlines():
        if not re.fullmatch(
            r"(?:pass (?:out )?quick on (?:lo0|bridge100) inet|"
            r"block return out quick on ! lo0 inet6?) proto \{ tcp udp \} "
            r"from any to (?:[0-9.]+|any) port [0-9]+(?: no state)?",
            line,
        ):
            raise ValueError(f"unsupported canonical PF rule: {line}")
        if line.startswith("pass ") and not line.endswith(" no state"):
            raise ValueError("canonical DNS pass rules must remain stateless")
        for protocol in ("tcp", "udp"):
            expanded = line.replace("{ tcp udp }", protocol)
            rules.append(re.sub(r"\bport ([0-9]+)", r"port = \1", expanded))
    if len(rules) != 12 or sum(line.startswith("pass ") for line in rules) != 8:
        raise ValueError("expected eight DNS pass rules and four plaintext block rules")
    if any(not line.startswith("pass ") for line in rules[:8]):
        raise ValueError("DNS exceptions must precede plaintext blocks")
    return rules


def _generated_block(source: str, name: str, content: str, *, before: str) -> str:
    begin = f"# BEGIN GENERATED {name}"
    end = f"# END GENERATED {name}"
    block = f"{begin}\n# Run scripts/sync_dns_contracts.py --write after editing canonical assets.\n{content}\n{end}\n"
    if begin in source or end in source:
        return _replace_once(source, rf"^{begin}\n[\s\S]*?^{end}\n", block, name)
    if source.count(before) != 1:
        raise ValueError(f"expected one insertion marker for {name}")
    return source.replace(before, block + "\n" + before, 1)


def generate(root: Path) -> tuple[dict[Path, str], dict[Path, str]]:
    """Return original and generated consumer bytes without modifying files."""
    outputs = (*PF_GUARDS, *WATCHDOGS, DIAGNOSE, RECONCILER)
    original = {path: _read(root, path) for path in outputs}
    generated = dict(original)
    inputs = {name: _read(root, path) for name, path in ROOT_ASSETS.items()}
    pf_policy = _normalized(inputs["SOURCE_PF_ANCHOR"], squeeze=False)
    pf_rules = _expanded_pf_rules(pf_policy)
    root_corefile = _normalized(inputs["SOURCE_FRONTDOOR_CONFIG"])
    constants = _literal_constants(_read(root, Path("nextlevelapex/tasks/dns_stack_runtime.py")))
    user_corefile = _normalized(
        _render_user_corefile(_read(root, Path("assets/coredns/Corefile.j2")), constants)
    )

    for path, function in zip(
        PF_GUARDS, ("validate_anchor_contract", "validate_policy_contract"), strict=True
    ):
        generated[path] = _shell_expected(generated[path], function, pf_policy, "expected_policy")
    for path in WATCHDOGS:
        for function, value in (
            ("test_frontdoor_config", root_corefile),
            ("test_coredns_config", user_corefile),
            ("test_pf_source_exact", pf_policy),
        ):
            generated[path] = _shell_expected(generated[path], function, value)

    hashes = {
        name: hashlib.sha256(generated.get(path, inputs[name]).encode()).hexdigest()
        for name, path in ROOT_ASSETS.items()
    }
    for path in WATCHDOGS:
        for pin, name in WATCHDOG_PINS.items():
            generated[path] = _pin(generated[path], pin, hashes[name])
    for pin, name in DIAGNOSE_PINS.items():
        generated[DIAGNOSE] = _pin(generated[DIAGNOSE], pin, hashes[name], python=True)
    expected_pf_function = (
        "def _expected_pf_rules() -> list[str]:\n"
        "    # Generated from assets/pf/com.nextlevelapex.dns; do not edit.\n"
        "    return [\n"
        + "".join(f"        {json.dumps(rule)},\n" for rule in pf_rules)
        + "    ]\n\n\n"
    )
    generated[DIAGNOSE] = _replace_once(
        generated[DIAGNOSE],
        r"^def _expected_pf_rules\(\) -> list\[str\]:\n[\s\S]*?(?=^def )",
        expected_pf_function,
        "diagnose PF rules",
    )
    pins = "\n".join(f'readonly {name}_SHA256="{digest}"' for name, digest in hashes.items())
    generated[RECONCILER] = _generated_block(
        generated[RECONCILER], "DNS SOURCE PINS", pins, before='TEMP_DIR="$(mktemp '
    )
    checks = (
        "check_generated_source_hashes()\n{\n"
        + "".join(
            f'    [ "$(sha256 "${name}")" = "${name}_SHA256" ] ||\n'
            f'        fail "generated source hash drift: {name}; run scripts/sync_dns_contracts.py --write"\n'
            for name in ROOT_ASSETS
        )
        + "}\ncheck_generated_source_hashes"
    )
    generated[RECONCILER] = _generated_block(
        generated[RECONCILER], "DNS SOURCE CHECKS", checks, before="test_cutover_lease()\n{"
    )
    return original, generated


def _atomic_write(path: Path, value: str, mode: int) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.sync-", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(value)
        temporary_path.chmod(mode)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--check", action="store_true", help="fail when generated consumers are stale"
    )
    mode.add_argument("--write", action="store_true", help="update generated repository consumers")
    args = parser.parse_args()
    try:
        original, generated = generate(ROOT)
        changed = [path for path in generated if original[path] != generated[path]]
        if args.check:
            if changed:
                print("DNS_CONTRACTS=stale\n" + "\n".join(map(str, changed)), file=sys.stderr)
                return 1
        else:
            modes = {path: stat.S_IMODE((ROOT / path).stat().st_mode) for path in changed}
            # Refuse concurrent edits before the first write. If a write itself
            # fails, restore every file replaced by this invocation.
            if any(_read(ROOT, path) != original[path] for path in changed):
                raise ValueError("consumer changed during generation; retry after reviewing edits")
            committed: list[Path] = []
            try:
                for path in changed:
                    _atomic_write(ROOT / path, generated[path], modes[path])
                    committed.append(path)
            except OSError:
                for path in reversed(committed):
                    _atomic_write(ROOT / path, original[path], modes[path])
                raise
            for path in changed:
                print(f"updated {path}")
        print("DNS_CONTRACTS=ok")
        return 0
    except (OSError, ValueError, KeyError) as error:
        print(f"DNS_CONTRACTS=error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

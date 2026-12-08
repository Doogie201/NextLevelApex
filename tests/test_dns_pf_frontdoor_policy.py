from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "assets" / "pf" / "com.nextlevelapex.dns"
COMPATIBILITY = ROOT / "assets" / "pf" / "com.nextlevelapex.dns-fallback"
GUARD = ROOT / "assets" / "bin" / "dns-pf-ensure.sh"


def _rules(path: Path) -> list[str]:
    return [
        line.strip()
        for line in path.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def test_policy_is_one_fixed_no_rdr_frontdoor_contract() -> None:
    expected = [
        "pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.2 port 53 no state",
        "pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.1 port 15053 no state",
        "pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.1 port 5053 no state",
        "pass out quick on bridge100 inet proto { tcp udp } from any to 192.168.64.2 port 53 no state",
        "block return out quick on ! lo0 inet proto { tcp udp } from any to any port 53",
        "block return out quick on ! lo0 inet6 proto { tcp udp } from any to any port 53",
    ]

    assert _rules(CANONICAL) == expected
    # The retired file is archival data, never a second runtime policy.
    consumers = [
        *(ROOT / "assets/bin").glob("*.sh"),
        ROOT / "nextlevelapex/tasks/dns_stack_runtime.py",
    ]
    assert all("com.nextlevelapex.dns-fallback" not in path.read_text() for path in consumers)
    assert not any(rule.startswith(("rdr ", "nat ", "binat ")) for rule in expected)


def test_guard_has_one_bounded_pf_mutation_and_no_global_reload() -> None:
    guard = GUARD.read_text()

    assert guard.count('/sbin/pfctl -a "$ANCHOR_NAME" -f "$ANCHOR_FILE"') == 1
    assert "/sbin/pfctl -f /etc/pf.conf" not in guard
    assert "/sbin/pfctl -E" not in guard
    assert "/sbin/pfctl -X" not in guard
    assert "live main PF filter attachment is missing or duplicated" in guard
    assert 'fail "repaired DNS child NAT rules are not empty"' in guard


def test_root_guard_does_not_consume_user_owned_executables_or_config() -> None:
    guard = GUARD.read_text()

    forbidden = (
        "/Users/",
        "/opt/homebrew/",
        "NFSHomeDirectory",
        "dscl",
        "launchctl",
        "dnscrypt-proxy",
        "coredns -",
    )
    assert all(value not in guard for value in forbidden)

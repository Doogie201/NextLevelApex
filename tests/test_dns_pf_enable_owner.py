from __future__ import annotations

import plistlib
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENABLE = ROOT / "assets" / "bin" / "dns-pf-enable.sh"
ENABLE_PLIST = ROOT / "assets" / "launch_daemons" / "com.nextlevelapex.dns-pf-enable.plist"
GUARD = ROOT / "assets" / "bin" / "dns-pf-ensure.sh"


def test_enable_owner_launchdaemon_is_exact_and_recurring() -> None:
    parsed = plistlib.loads(ENABLE_PLIST.read_bytes())

    assert parsed["Label"] == "com.nextlevelapex.dns-pf-enable"
    assert parsed["ProgramArguments"] == [
        "/Library/Application Support/NextLevelApex/bin/dns-pf-enable.sh"
    ]
    assert parsed["RunAtLoad"] is True
    assert parsed["StartInterval"] == 300
    assert parsed["WatchPaths"] == [
        "/etc/pf.conf",
        "/etc/pf.anchors/com.nextlevelapex.dns",
    ]
    assert parsed["ProcessType"] == "Background"
    assert parsed["ThrottleInterval"] == 5


def test_enable_owner_is_root_path_only_locked_and_token_atomic() -> None:
    content = ENABLE.read_text()

    assert stat.S_IMODE(ENABLE.stat().st_mode) == 0o755
    assert "/Users/" not in content
    assert "/opt/homebrew/" not in content
    assert 'readonly SELF="/Library/Application Support/NextLevelApex/bin/' in content
    assert 'readonly TOKEN_FILE="/var/run/com.nextlevelapex.dns-pf.token"' in content
    assert 'readonly LOCK_FILE="/var/run/com.nextlevelapex.dns-pf-enable.lock"' in content
    assert '/usr/bin/lockf -s -t 10 -k "$LOCK_FILE" "$SELF" --locked' in content
    assert '/usr/sbin/chown root:wheel "$token_stage"' in content
    assert '/bin/chmod 0600 "$token_stage"' in content
    assert '/bin/mv -f "$token_stage" "$TOKEN_FILE"' in content


def test_enable_owner_proves_disk_main_live_main_and_child_before_enable() -> None:
    content = ENABLE.read_text()
    owner = content.split("own_pf_enable_reference()\n{", 1)[1].split(
        "\n}\n\nprepare_lock_file()",
        1,
    )[0]
    policy = content.split("prove_policy_ready()\n{", 1)[1].split(
        "\n}\n\ntoken_in_references()",
        1,
    )[0]

    assert owner.index("prove_policy_ready") < owner.index("/sbin/pfctl -E")
    assert owner.index("/sbin/pfctl -E") < owner.rindex("prove_policy_ready")
    assert 'validate_root_file "$MAIN_FILE" 644' in policy
    assert "main_config_contract" in policy
    assert "live_main_filter_contract" in policy
    assert 'live_filter="$(/sbin/pfctl -a "$ANCHOR_NAME" -sr' in policy
    assert 'live_nat="$(/sbin/pfctl -a "$ANCHOR_NAME" -sn' in policy
    assert "exact live DNS child filter with empty NAT is required" in policy


def test_enable_owner_never_reloads_global_pf_and_releases_only_failed_new_token() -> None:
    content = ENABLE.read_text()
    cleanup = content.split("release_uncommitted_token()\n{", 1)[1].split(
        "\n}\n\nfail()",
        1,
    )[0]

    assert content.count("/sbin/pfctl -E") == 1
    assert content.count("/sbin/pfctl -X") == 1
    assert "/sbin/pfctl -f" not in content
    assert "/sbin/pfctl -e" not in content
    assert "/sbin/pfctl -d" not in content
    assert "/sbin/pfctl -X" in cleanup
    assert '"$token_committed" = false' in cleanup


def test_child_guard_can_repair_while_disabled_but_cannot_claim_enforcement() -> None:
    content = GUARD.read_text()
    repair = '/sbin/pfctl -a "$ANCHOR_NAME" -f "$ANCHOR_FILE"'
    enabled_check = "separate enable-token owner must restore enforcement"

    assert content.index(repair) < content.index(enabled_check)
    assert "/sbin/pfctl -E" not in content

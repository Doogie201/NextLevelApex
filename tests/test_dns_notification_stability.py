"""Exercise notification state transitions with isolated files and no UI calls."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_degraded_flapping_is_bounded_but_escalation_and_recovery_notify(tmp_path):
    source = (ROOT / "assets/bin/dns-stack-healthcheck.sh").read_text()
    function = (
        "notify_user()" + source.split("notify_user()", 1)[1].split("process_start_epoch()", 1)[0]
    )
    harness = r'''
set -eu
STATE_FILE="$1/state"
ALERT_INTERVAL_SECONDS=3600
notes=()
NOW=10000
date() { print -r -- "$NOW"; }
send_notification() { print -r -- "$1"; }
'''
    calls = r'''
notify_user encrypted_fallback fallback message
notify_user fail_closed failure failed
for iteration in 1 2 3 4 5; do
  notify_user encrypted_fallback fallback changed
  notify_user fail_closed failure failed
done
NOW=13600
notify_user fail_closed reminder failed
notify_user ok recovered healthy
notify_user ok duplicate healthy
notify_user encrypted_fallback new-incident message
'''
    result = subprocess.run(
        ["/bin/zsh", "-c", harness + function + calls, "test", str(tmp_path)],
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "fallback",
        "failure",
        "reminder",
        "recovered",
        "new-incident",
    ]

#!/usr/bin/env bash

set -euo pipefail

cat >&2 <<'EOF'
[RETIRED] The old multi-container DNS test path is intentionally disabled.

It cannot validate the managed single-device path and must not be used for
recovery. Run the canonical dry-run and diagnose commands instead:

  poetry run nlx --dry-run --task "DNS Stack Setup" --no-reports
  poetry run nlx diagnose
EOF

exit 1

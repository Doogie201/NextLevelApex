#!/usr/bin/env bash

set -euo pipefail

cat >&2 <<'EOF'
[RETIRED] tests/stack-sanity.sh no longer represents the managed DNS topology.

Use the canonical task and structured diagnostic instead:

  poetry run nlx --dry-run --task "DNS Stack Setup" --no-reports
  poetry run nlx diagnose
EOF

exit 1

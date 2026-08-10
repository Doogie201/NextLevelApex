#!/usr/bin/env bash

set -euo pipefail

cat >&2 <<'EOF'
[LEGACY] docker/orchestrate.sh is intentionally quarantined.

The canonical single-device DNS stack is no longer orchestrated from this shell
script. Use the Python task instead:

  poetry run nlx --task "DNS Stack Setup" --no-reports

Authoritative path:
  macOS resolver 127.0.0.2:53
  -> root-owned CoreDNS front door
  -> user CoreDNS 127.0.0.1:15053
  -> Pi-hole 127.0.0.1:53053 when available
  -> DNSCrypt Proxy 127.0.0.1:5053 as an encrypted fallback
  -> fixed-IP Cloudflare DNS-over-TLS as the independent root fallback

PF is a static no-rdr enforcement layer; it never redirects DNS or switches
forwarding modes.

The older docker/unbound flow remains in the repository only as legacy reference
material and is not the default or supported local-device path.
EOF

exit 1

# NextLevelApex

NextLevelApex is a security-focused macOS setup orchestrator for running repeatable workstation and DNS-stack tasks with drift detection, health tracking, diagnostics, and report generation.

## Who This Is For

- Developers automating macOS bootstrap and maintenance
- Operators managing local DNSCrypt Proxy/Pi-hole workflows
- Teams that need repeatable CLI + API orchestration with auditability

## High-Level Architecture

- Canonical CLI orchestrator: `nextlevelapex/main2.py` (exposed as `nlx`)
- Compatibility shim for legacy module invocations: `nextlevelapex/main.py`
- Task registry and guarded discovery: `nextlevelapex/core/registry.py`
- State tracking and drift detection: `nextlevelapex/core/state.py`
- Atomic report generation: `nextlevelapex/core/report.py`
- API wrapper: `nextlevelapex/api/main.py` (FastAPI)
- Canonical web GUI (read-only v1): `dashboard/` (Next.js)

## Canonical Single-Device DNS Stack

The authoritative local-device DNS path for this Mac is:

```text
macOS resolver 127.0.0.2:53
  -> root-owned CoreDNS front door
       -> user CoreDNS 127.0.0.1:15053
            -> Pi-hole-only primary: 192.168.64.2:53
                 -> host.docker.internal#5053 -> DNSCrypt Proxy 127.0.0.1:5053
       -> direct DNSCrypt fallback 127.0.0.1:5053
            -> pinned Cloudflare DoH servers
       -> independent root fallback: Cloudflare DNS-over-TLS
            -> tls://1.1.1.1, tls://1.0.0.1 with SNI cloudflare-dns.com

Pi-hole also publishes the optional loopback relay at 127.0.0.1:53053.
```

The canonical orchestrator entrypoint for that stack is the `DNS Stack Setup` task.

```bash
"$HOME/Library/Application Support/NextLevelApex/bin/nextlevelapex-dns-cutover-lease.sh" \
  --seconds 1800 -- /opt/homebrew/bin/poetry run nlx \
  --task "DNS Stack Setup" --no-reports
```

Supporting assumptions encoded in the repo:

- macOS is configured exclusively for `127.0.0.2`; it is never temporarily released to DHCP or external DNS during repair.
- A dedicated `lo0` alias and root-owned, hash-pinned CoreDNS copy serve `127.0.0.2:53`. The privileged daemon never executes a Homebrew binary or user-writable configuration.
- The static root PF guard permits the dedicated front door and its loopback backends, permits `192.168.64.2:53` only on `bridge100`, and blocks routed plaintext DNS. It does not redirect DNS, switch modes, enable PF, or reload the main ruleset. One inert legacy `rdr-anchor` attachment may remain in `/etc/pf.conf` for compatibility, but the child NAT ruleset must be empty, so that attachment cannot redirect traffic.
- Apple peer discovery remains outside the DNS privacy control plane: PF matches unicast DNS ports only (external port 53 and dedicated loopback backend ports 15053/5053), never Bonjour/mDNS UDP 5353 or its IPv4/IPv6 multicast groups, and the watchdogs never mutate `awdl`/`llw`/`p2p` interfaces or signal/restart Apple discovery daemons. macOS `.local` `options: mdns` resolvers remain valid and do not veto repair; a resolver bound to a VPN/tunnel interface still does.
- Pi-hole currently retains its `dns.specialDomains.iCloudPrivateRelay=true` default, so `mask.icloud.com` and `mask-h2.icloud.com` are intentionally NXDOMAIN and iCloud Private Relay is unavailable through the filtered path. This does not block local Bonjour/Continuity, but changing it would allow an Apple encrypted path to bypass Pi-hole and therefore requires explicit user authorization.
- A separate root-owned `com.nextlevelapex.dns-pf-enable` one-shot owner keeps a validated `pfctl -E` reference across Colima loss. It serializes acquisition with a kernel lock, records the active decimal token in root-only `/var/run/com.nextlevelapex.dns-pf.token`, and refuses ownership unless the on-disk main attachment and exact live child policy are already proven. This is required because Apple loads `/etc/pf.conf` at boot without enabling PF.
- User CoreDNS 1.14.6 forwards only to Pi-hole at `192.168.64.2:53` over TCP. The root front door owns fallback selection, with bounded transport attempts, health checks and connection reuse.
- The root front door advances from the high-port CoreDNS backend to direct DNSCrypt, then to fixed-IP Cloudflare DNS-over-TLS, on transport failure, SERVFAIL or rate-limit REFUSED. The final bounded stage is independent of Colima, Pi-hole, user CoreDNS, dnscrypt-proxy, and system DNS discovery; NXDOMAIN and successful block answers remain authoritative at the stage that returns them.
- Neither CoreDNS layer caches responses. Recovery therefore returns immediately to the preferred filtered path without retaining fallback answers.
- `192.168.64.2` is the canonical Pi-hole/Colima bridge IP; Pi-hole additionally publishes DNS over both UDP and TCP on loopback port `53053`.
- Pi-hole runs from a pinned image reference.
- DNSCrypt Proxy runs as the `com.local.doh` host LaunchAgent, not as a container.
- CoreDNS runs as the `com.nextlevelapex.coredns` high-port host LaunchAgent. Root LaunchDaemons `com.nextlevelapex.coredns-frontdoor` and `com.nextlevelapex.lo0-alias` own the stable port-53 endpoint. The task removes the provisional `com.nextlevelapex.dns-front` label before activation to prevent duplicate frontends.
- Pi-hole must use `host.docker.internal#5053` as its sole upstream.
- Local Unbound is not part of the canonical single-device path and should not remain installed on this Mac.
- Backup LaunchAgent artifacts such as `~/Library/LaunchAgents/com.local.doh.plist.bak` are non-authoritative drift and should not remain on disk.
- Legacy Unbound-based files under `docker/unbound/` and `tests/stack-sanity.sh` are quarantined reference-only artifacts, not supported control paths for this Mac.

The [December reliability runbook](docs/dns-reliability-2026-12-08.md) distinguishes deployed changes from prepared updates and the native candidate. After changing canonical PF/CoreDNS assets, run `poetry run python scripts/sync_dns_contracts.py --write`; CI requires `--check` to pass.

For the existing root installation, `scripts/build_dns_reliability_bundle.py`
freezes a reviewed update with exact preimages, external hash pins and rollback.
The hidden `.codex-dns-root-plane-install.sh` is a historical one-time bootstrap
snapshot with deployment-specific pins, retained for audit and regression tests;
it is not the current maintenance entry point. Native replacement tooling under
`scripts/native_dns/` is isolated qualification tooling and has no production
cutover path.

### Fresh-Machine DNSCrypt Proxy Bootstrap

The canonical `DNS Stack Setup` task owns the host DNSCrypt Proxy deliberately:

- It installs DNSCrypt Proxy with Homebrew when `/opt/homebrew/sbin/dnscrypt-proxy` is absent and fails closed on unexpected binary ownership, permissions, or version drift.
- It renders the repository-managed configuration to `~/Library/Application Support/NextLevelApex/dnscrypt-proxy/dnscrypt-proxy.toml`.
- The managed configuration is loopback-only, enables DoH servers only, disables query and NX logging, and uses two repository-pinned static Cloudflare DoH stamps.
- Configuration is checked with `dnscrypt-proxy -check` before activation. Config and LaunchAgent writes are symlink-safe and atomic.
- The task stops conflicting default Homebrew DNS proxy services, preserves the `com.local.doh` label, and verifies the loaded program and config identity in addition to DNS behavior.
- A failed activation restores the previous managed files; the repository does not download, generate, or start Cloudflared.

### CoreDNS Backends and Stable Front Door

The same task installs or reuses exact CoreDNS 1.14.6, renders `~/Library/Application Support/NextLevelApex/coredns/Corefile`, and checks both the rendered configuration and loaded launchd identity. Managed config and LaunchAgent writes are atomic and symlink-safe. The privileged port-53 front door is separately installed from repository assets as root-owned immutable runtime material and is byte/hash checked before a DNS cutover.

The high-port forward policy is deliberately narrow: `127.0.0.1:53053` is primary and `127.0.0.1:5053` is transport fallback. The root front door selects the high-port backend, direct DNSCrypt, then fixed-IP Cloudflare DNS-over-TLS. Because CoreDNS handles transport errors inside one `forward` block while `next SERVFAIL` advances between blocks, each earlier bounded block also lists its later encrypted stages; this is what makes connection refusal reach DoT as well as an actual SERVFAIL response. The DoT endpoints are only `tls://1.1.1.1` and `tls://1.0.0.1` with `tls_servername cloudflare-dns.com`; the root front door never forwards plaintext DNS upstream. Neither CoreDNS layer caches responses.

Recovery guidance:

- If Colima or Pi-hole is down, CoreDNS continues through the already-local encrypted DNSCrypt fallback while the task repairs the primary path. If the entire user-level CoreDNS, Pi-hole, and dnscrypt-proxy plane is unavailable, the root front door preserves AI-capable internet access through its independent DoT stage. Both are privacy-preserving fallback modes, not DNS privacy degradation.
- The task never clears manual macOS DNS to DHCP/defaults. Final validation maps the active IPv4 default-route interface to its enabled macOS network service and requires that exact service to use only `127.0.0.2`; the root front door, CoreDNS backend, and DNSCrypt must answer over UDP and TCP, Pi-hole must answer directly on loopback when available, and both direct system-endpoint and macOS resolver API queries must succeed.
- On a fresh machine, install the repository root front-door/alias assets, static PF guard, and separate PF enable-token owner first. `DNS Stack Setup` refuses to change macOS DNS until the exact root-owned files, loaded daemon identities, validated live PF ownership token, `127.0.0.2` alias, direct UDP/TCP endpoint, encrypted fallback, and fail-closed PF policy are proven; it cannot strand the host on an unproven privileged path.
- Re-run the bounded cutover command shown above after network/package issues are fixed. A real `DNS Stack Setup` run refuses to mutate outside that live, inherited lease.
- If Homebrew cannot install the required DNSCrypt Proxy version, restore package availability first; the task will not substitute another DNS daemon.
- Do not use `docker/orchestrate.sh`, `docker/unbound/`, or `tests/stack-sanity.sh` to recover the canonical single-device stack. Those paths are legacy reference material only.

`DNS Stack Sanity Check` also audits:

- non-canonical host artifacts such as a lingering local Unbound install or backup LaunchAgent file
- explicit local browser DNS-over-HTTPS / TRR override settings in Chrome, Edge, and Firefox stores when those stores exist on this Mac, including Chromium browser-level `Local State`

## Supported Platforms

- Primary runtime target: macOS (Darwin)
- Development and most tests: macOS/Linux
- `install-sudoers` is intentionally macOS-only

## Prerequisites

- Python 3.11+
- Poetry
- Optional for DNS stack tasks: Homebrew, Colima, Docker

## Installation

```bash
git clone https://github.com/Doogie201/NextLevelApex.git
cd NextLevelApex
poetry install
```

## Quickstart

List commands:

```bash
poetry run nlx --help
```

Run orchestrator in dry-run mode without generating reports:

```bash
poetry run nlx --dry-run --no-reports
```

Inspect discovered task states:

```bash
poetry run nlx list-tasks
```

Generate reports from current state:

```bash
poetry run nlx report
```

Run the API server:

```bash
poetry run uvicorn nextlevelapex.api.main:app --reload
```

Run the canonical GUI dashboard:

```bash
npm --prefix dashboard install
npm --prefix dashboard run dev -- --hostname 127.0.0.1 --port 4010
```

GUI v1 is read-only: it supports diagnose + dry-run workflows only and ships no mutation endpoints.

## Security Posture

NextLevelApex is hardened around least privilege and trust-boundary control:

- Task provenance gates block untrusted module execution.
- Remediation shell actions are allowlisted (no arbitrary shell payload execution).
- `install-sudoers` validates interface and username formats, renders deterministic sudoers rules, and validates syntax with `visudo` before install.
- Sudoers verification fails closed if `includedir` cannot be verified non-interactively.
- State and reports use atomic writes to reduce corruption risk.

See also:

- `SECURITY.md`
- `SECURITY_NOTES.md`

## Development and Validation

```bash
poetry run pytest -q
poetry run ruff check .
poetry run black --check .
poetry run isort --check-only .
poetry run mypy .
```

## Git Worktree Setup

Poetry creates a separate virtualenv for each project path. When using `git worktree`, each worktree needs its own `poetry install`:

```bash
git worktree add ../my-worktree main
cd ../my-worktree
bash scripts/dev-setup.sh   # installs Poetry deps + dashboard deps
```

Or manually:

```bash
poetry install               # Python deps + nlx entrypoint
npm --prefix dashboard ci    # dashboard deps
```

Without this, you will see:

- `Warning: 'nlx' is an entry point defined in pyproject.toml, but it's not installed as a script`
- `ModuleNotFoundError: No module named 'typer'` (or other deps)

## Troubleshooting

- `ModuleNotFoundError` for dependencies:
  - Run `poetry install` then use `poetry run ...` or activate Poetry's environment.
  - In a git worktree, you must run `poetry install` in each worktree separately.
- `Warning: 'nlx' is an entry point ... not installed as a script`:
  - Run `poetry install` to register the entrypoint.
- `install-sudoers` cannot verify `includedir`:
  - Run `sudo visudo` and ensure one of these exists:
    - `#includedir /private/etc/sudoers.d`
    - `#includedir /etc/sudoers.d`
- Selective task execution:
  - Use `--task` filters to target specific tasks.

## Contributing

See `CONTRIBUTING.md` for branching, checks, and PR expectations.

## License

This project is licensed under the MIT License. See `LICENSE`.

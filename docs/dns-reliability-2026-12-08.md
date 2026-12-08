# DNS reliability repair, 2026-12-08

The deployed DNS stack had a confirmed startup dependency and a false health
failure that could restart a healthy Pi-hole. This change makes startup
independent of hostname lookup, assigns repairs to the failed component, and
moves fallback ownership to the root front door. It also reconciles changes made
after the August commit with the repository's source and verification contracts.

## Confirmed defects and evidence

- Pi-hole FTL failed at `server=host.docker.internal#5053` during its 08:42 restart
  because the hostname did not resolve at that instant. A later lookup worked.
  The durable container specification now maps that name explicitly to the
  verified Lima Mac-host endpoint, `192.168.5.2`. Docker's `host-gateway` denotes
  a different endpoint and is not substituted.
- The Pi-hole query log contained 2,213 NUL bytes. Its `grep -F` command returned
  success but no stdout, with “binary file matches” on discarded stderr. Thus
  successful system probes were misreported as missing. Both consumers now use
  `grep -aF` and still require the exact A-query and forwarding records.
- The former repair classifier treated missing correlation or a filtering proof
  as a reason to restart a healthy container. Repairs now require an independent
  in-container UDP/TCP DNS-listener failure, rechecked against the same container
  ID immediately before mutation. Executor timeouts and ambiguous evidence do
  not authorize a restart. Existing retry budgets remain.
- Pi-hole's text log records 9,179 rate-limit REFUSED responses between 06:41:59
  and 07:03:15 EST. The earlier query-database aggregate did not include these
  refusals. They are an observed failure mechanism, but do not establish the
  initiating cause of the first failure around 06:40.

The original initiating cause remains unresolved. Cumulative PF `memory` and UDP
socket-buffer counters cannot identify the time or affected flows. The saved
front-door error log contains three DoT timeouts; the prior assertion of zero was
incorrect. Counter monitors now describe observations and concurrent activity,
without promising process attribution.

## Deployment status

The startup and repair changes were applied at approximately 09:34–09:36 EST.
Pi-hole was recreated and restarted successfully with the persistent mapping.
The prior stopped container is retained as
`pihole-nextlevelapex-backup-20261208T143421Z`. It shares the existing persistent
volumes; this is a container-specification rollback, not a data-volume snapshot.
The 09:36:21 real health summary reported `local-private`, `system_dns=ok`,
`pihole_filtering=proven` and `pf=enabled-exact`, without the false correlation note.

The root/user forwarding update was applied at 11:29 EST (16:29 UTC) using the
hash-verified revision-3 installer. All four root hashes, ownership/modes, user
asset contracts, normal/blocked UDP and TCP answers, and a fresh `local-private`
health cycle passed independent verification. The installer receipt records the
root-private and user preimage backups. The native replacement remains isolated
and is not the production resolver.

A later 16:40 UTC health cycle reported fail-closed during severe host pressure.
Paced checks at 16:41–16:42 found root/user proxy failures while Pi-hole and
DNSCrypt remained responsive. Root/user probes recovered without auditor changes
at 16:44, and real health returned `local-private` at 16:45. One-minute load peaked
at 88.71 with FileProvider/iCloud processes dominating CPU, then fell to 6.17.
Temporary dependency environments were moved outside Documents to reduce the
investigation's indexing footprint. The correlation does not prove the failure's
initiator or explain the root fallback stall. This deployment has not earned
the sustained-availability promotion gate or “boring” status.

## Forwarding design

The user CoreDNS service forwards only to Pi-hole. The root front door owns
DNSCrypt and direct authenticated fixed-IP DoT recovery. It preserves `0.0.0.0`
filtering and NXDOMAIN, and advances SERVFAIL/REFUSED. TCP avoids the DNSCrypt
2.1.16 Darwin listener's hard-coded 4 KiB UDP receive queue. Connection reuse and
health checks replace immediate expiration and unconditional dead-upstream
eligibility.

Three root forward blocks remain intentionally. In the installed CoreDNS 1.14.6,
`next` handles response codes while transport errors advance within a block.
The alternative `failover` response-code loop can cycle until its deadline, and
`max_connect_attempts` counts transport errors only. Replacing this with one
apparently simpler block would weaken bounded behavior.

Isolated tests use local stubs and at most one client query per second. They
proved legitimate blocking/NXDOMAIN preservation, REFUSED/SERVFAIL recovery,
absent/silent local services, all-upstream response failures and connection reuse.
Two silent local endpoints reached a working final stub in about 2.005 seconds;
that excludes external network and TLS latency. No production outage or flood
was injected.

## Reproducible contracts and installation

CI uses the pinned macOS 26 runner so the macOS process, lease and rollback
protocols execute rather than being skipped on Linux. Python 3.11/3.12 checks
remain. CI and publishing use isolated Poetry 2.5.3 tooling compatible with the
2.1 lock format; tool bootstrap pins are separate from the project environment
and receive dependency-update checks.

Canonical PF and CoreDNS assets generate embedded shell contracts and SHA-256
pins via `scripts/sync_dns_contracts.py --write`. CI runs its `--check`. Root
scripts retain self-contained embedded data and never import user repository
code. Binary pins remain explicit release decisions.

The narrow root updater accepts exactly four targets, verifies preimages and a
reviewed manifest digest, copies input as data, uses root-private backups and
atomic replacements, and restores preimages on failed postconditions. It
preserves `/etc/pf.conf`, sudoers, launchd definitions, the PF token and kernel
reference. A non-root coordinator installs matching user files under the
existing cutover lease. It can request an authenticated stored root rollback
before restoring user files if activation fails.

The updater runs from a hash-verified root-owned private copy using the existing
root-owned CLT Python 3.9 interpreter with `-I -S`. No Xcode-license change,
global Python installation or Homebrew installation is required.

The revised launcher pins both the coordinator bytes and the plan digest. The
coordinator executes captured, verified bytes in both lease phases and constructs
the fixed root bootstrap itself; a plan cannot supply executable arguments.
The machine owner receives an external launcher digest for the Terminal command.
Password entry finishes before the lease, and transaction commands use `sudo -n`.
A flushed recovery receipt names the durable root backup before any live write;
partial timeout output still permits rollback. The root transaction and rollback
have separate deadlines. Active PF verification requires the DNS hook before
filter rules and exactly eight passes before four blocks, while allowing
optimizer reordering within each group.

The cutover supervisor also rechecks authenticated completion after group exit.
A deterministic regression proves a command that publishes status during the
liveness check preserves its exit status and still drains descendants.

The first live root-update attempt restored all four exact preimages after its
initial post-restart UDP probe timed out. Its rollback immediately repeated that
probe and also reported failure, even though later independent DNS/PF checks
passed. A separate high-port run with the pinned root binary and real upstreams
reproduced the lost initial startup query followed by successful UDP/TCP answers.
The updater now requests launchd's replacement PID and waits up to 25 seconds for
that process and a positive DNS response before running final behavior checks.
Rollback uses the same readiness gate. Command evidence now includes timestamps
and elapsed time and is returned to the user receipt for failure diagnosis.

## Dependency security maintenance

The dashboard audit originally reported 24 advisories, including four critical.
Next.js and Vitest were upgraded, compatible transitive patches were resolved,
and a clean install now reports zero known npm advisories. Existing lint policy
versions remain explicit pins; the dashboard README records that scope.
All 207 dashboard tests, lint, TypeScript and the production build passed.

The exact Python lock inventory was checked against version-specific official
PyPI advisories. Nine flagged packages were updated, including the required
FastAPI compatibility change for patched Starlette. All 73 resulting locked
packages had zero active advisory records at verification time. Tool versions
and commit hooks remain aligned. These are dated database results, not proof
that every application path is free of defects.

## Native resolver qualification

`scripts/native_dns/` provides isolated candidate authoring and qualification;
it does not install a service or change system DNS. Raw gravity snapshots,
credentials and generated policy stay outside Git.

The AdGuard Home v1.0.2 candidate was downloaded from the official release,
checked against pinned archive/checksum/key digests, and verified against the
pinned AdGuard primary signing key. A modified executable failed verification.
An isolated, hash-pinned PGPy environment was used because GnuPG was unavailable.
PGPy does not automatically implement all key self-signature, revocation and
key-flag validation; the exact pinned primary-key body/fingerprint and attached
revocations were checked. This limitation is recorded with the evidence.

The effective live policy had one enabled group, no explicit clients or exact/
regex exceptions, one enabled source list and 81,684 gravity domains. The exporter
refuses unsupported policy or group ambiguity. Candidate rules preserve exact
hostname scope. Cloudflare and independently operated DNS.SB are configured
through fixed-IP authenticated DoT stamps, without plaintext/system bootstrap.
DNS.SB's documented policy and actual TLS-name and DNSSEC behavior were checked.

Candidate UDP/TCP, sampled blocking and subdomain parity, DNSSEC failures,
independent provider operation, wrong-certificate fallback, and filtering while
all upstream certificates fail passed. Twenty low-rate cached UDP samples gave
p50 1.205 ms and p95 1.568 ms. This is a small latency sample, not a throughput
or sustained-availability claim.

Pi-hole also has enabled Mozilla-canary, iCloud Private Relay and designated-
resolver special-domain policies. Their semantics, and private/local DNS behavior,
require explicit migration parity; a gravity export alone is not the whole policy.

Promotion still requires packet-level egress proof, production administrator
authentication, root-owned service/rollback verification and a controlled
cutover after the preceding stabilization stage. Seven days of normal operation
with actual reboot and sleep/wake cycles are required before calling the system
“boring.” Source, signatures and a green instant probe cannot substitute for that
observation period.

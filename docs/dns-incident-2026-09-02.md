# DNS incident after macOS update — 2026-09-02

Status: internet recovered; reboot-safe remediation and watchdog deployment are
not complete. All times below are America/New_York (EDT).

## Observed timeline

- 14:16:24: installed watchdog reported local-private DNS, exact PF, blocked
  plaintext DNS, system resolution and AI HTTPS reachability all working.
- 14:18:24: Software Update history records macOS Tahoe 26.6.2 installation.
- 14:24:22: `/etc/pf.conf` and `/etc/services` share a change timestamp, with
  identical August 12 package birth/modified timestamps. `/etc/pf.conf` now has
  only Apple's stock statements. Together these strongly support replacement
  of the customized file during the OS update, rather than a new DNS-agent edit.
- 14:27:55 and 14:33:01: health summaries reported the front door and user
  CoreDNS unavailable, Pi-hole absent, dnscrypt working, and AI reachability
  unproven. These health classifications include composite checks, not just
  daemon process existence.
- 14:38:07: local DNS, Pi-hole filtering, system resolution and AI HTTPS were
  working again; PF policy remained degraded.
- 14:41: initial incident checks already resolved through `127.0.0.2` over UDP
  and reached Apple, OpenAI and Anthropic over HTTPS. Wi-Fi temporarily listed
  both `127.0.0.2` and `8.8.8.8`; direct `8.8.8.8:53` answered.
- By 14:53: Wi-Fi again listed only `127.0.0.2`. Subsequent direct UDP/TCP,
  macOS resolver and credential-free AI HTTPS checks continued succeeding.
  The assistant made no resolver or firewall change during this incident.
- 15:02:18: Wi-Fi still used only `127.0.0.2`; OpenAI returned the expected
  unauthenticated 401 in 0.124 seconds and Anthropic returned 404 in 0.069
  seconds. The latest installed health summary still reported working DNS and
  AI access with degraded PF policy. `awdl0` remained active and multicast-capable.

## Confirmed defects

### Missing persisted and live PF attachment

The live main filter contains Apple's wildcard and dynamic Internet Sharing
attachments, but no `com.nextlevelapex.dns` attachment. Its child ruleset is
absent. Both NextLevelApex privileged PF jobs are loaded and retry every ten
seconds, but exit 1 because their expected main attachment is missing. PF is
enabled by Apple components; the NextLevelApex ownership token is absent.

This is a privacy-enforcement failure, not evidence that PF caused the
loopback DNS outage. Ordinary routed plaintext DNS is currently not blocked
by the NextLevelApex policy.

The child-only guard intentionally cannot restore a missing main attachment.
A blind `pfctl -f /etc/pf.conf` is not a safe repair: the live Apple Internet
Sharing attachments are not all represented in that file. A filter-only reload
also replaces the main filter and cannot eliminate races with independent
Apple/VPN writers. A durable repair design remains to be selected and verified
before any privileged policy write.

### Watchdog timeout shorter than its fallback path

The watchdog used a two-second DNS timeout at the root front door. An isolated
copy of the exact pinned CoreDNS binary and canonical configuration reproduced
a timeout at 2.248 seconds when the two local stages were silent even though
the encrypted DoT fallback was working. The five-second outage test succeeded.

Source health/self-heal probes now allow five seconds only for the exact root
endpoint. Other endpoints retain two seconds. Tests exercise the actual
watchdog call paths, including uncached queries, DNSSEC and AI DNS evidence.
Twenty simultaneous queries past a silent first hop to the actual healthy
dnscrypt backend all succeeded, taking 1.057–2.120 seconds.

This proves a false-negative health-check defect. It does not establish the
entire cause of the user's application-level connection loss during boot.

## Limits of the evidence

The root daemon, binary hash, Corefile hash and loopback alias are currently
correct. The root error log contains local upstream timeouts and was last
modified at 14:32:35, but its individual errors lack timestamps. Unified logs
also show the root daemon reaching TLS certificate verification during this
boot, so the claim that it never attempted encrypted fallback is unsupported.

No live Colima, Pi-hole, dnscrypt or CoreDNS outage drill was performed in this
incident response. Successful high-port isolation tests are not proof of every
cold-boot, network, TLS or operating-system failure case. No TLS trust-policy or
forwarding-topology change was made on speculation.

## Deployment safety gate

The edited watchdog sources, lease, supervisor, two-job launchd integration and
transactional reconciler have not been installed or activated. The installed
health job still directly runs the older health script. Do not equate a green
source test suite with reconciled installed state.

Source-only verification completed during this response:

- Watchdog assets, root fallback contracts, reconciler rollback and probe
  timeout tests: 69 passed, 3 optional live tests skipped in that combined run.
- Runtime, sanity, PF policy/enable-owner and control-plane contracts: 104 passed.
- Lease and pre-final supervisor functional gate: 24 passed; no surviving
  payloads. After closing the supervisor's unbounded `ps`/`lsof` capture gap,
  its expanded suite passed 17 tests and an 11-test timing-sensitive repeat.
- Isolated real encrypted fallback and bounded concurrency checks also passed;
  these used alternate high ports and did not stop any live service.
- No test process or supervisor scope was left running. Deliberately retained
  corrupt-lease test evidence was verified holder-free.

Before restoring blocking or activating the pending watchdog set:

1. Confirm the user's failing app is working, not merely the diagnostic probes.
2. Prove effective DNS is exactly `127.0.0.2` and that its encrypted recovery
   path works; never turn an emergency external resolver into a black hole.
3. Select and test a narrowly scoped PF persistence repair that preserves Apple,
   Internet Sharing and VPN policy. Administrative authorization is required.
4. Finish the combined source gate, install and activate under one verified
   lease with exact rollback, then prove installed bytes, loaded job identities,
   normal DNS, encrypted fallback, PF, AI HTTPS and Apple peer discovery.

Apple documents PF as an advanced administrative facility, not a stable product
API, and calls for testing Internet Sharing, AirDrop and other Continuity
features when using it: [Apple TN3165](https://developer.apple.com/documentation/technotes/tn3165-packet-filter-is-not-api).

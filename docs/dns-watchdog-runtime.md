# DNS watchdog runtime

The watchdog source of truth is:

- `assets/bin/dns-stack-healthcheck.sh`
- `assets/bin/dns-stack-selfheal.sh`
- `assets/bin/nextlevelapex-dns-cutover-lease.sh`
- `assets/bin/nextlevelapex-dns-process-supervisor.sh`
- `assets/launch_agents/com.nextlevelapex.dns-health.plist.j2`
- `assets/launch_agents/com.nextlevelapex.dns-selfheal.plist.j2`
- `assets/coredns/Corefile-frontdoor`
- `assets/launch_daemons/com.nextlevelapex.coredns-frontdoor.plist`
- `assets/launch_daemons/com.nextlevelapex.lo0-alias.plist`
- `assets/bin/dns-pf-enable.sh`
- `assets/launch_daemons/com.nextlevelapex.dns-pf-enable.plist`

The installed paths are:

- `~/Library/Application Support/NextLevelApex/bin/dns-stack-healthcheck.sh`
- `~/Library/Application Support/NextLevelApex/bin/dns-stack-selfheal.sh`
- `~/Library/Application Support/NextLevelApex/bin/nextlevelapex-dns-cutover-lease.sh`
- `~/Library/Application Support/NextLevelApex/bin/nextlevelapex-dns-process-supervisor.sh`
- `~/Library/LaunchAgents/com.nextlevelapex.dns-health.plist`
- `~/Library/LaunchAgents/com.nextlevelapex.dns-selfheal.plist`
- `/Library/Application Support/NextLevelApex/coredns-frontdoor/{coredns,Corefile}`
- `/Library/LaunchDaemons/com.nextlevelapex.coredns-frontdoor.plist`
- `/Library/LaunchDaemons/com.nextlevelapex.lo0-alias.plist`
- `/Library/Application Support/NextLevelApex/bin/dns-pf-enable.sh`
- `/Library/LaunchDaemons/com.nextlevelapex.dns-pf-enable.plist`
- `/var/run/com.nextlevelapex.dns-pf.token`

`assets/bin/dns-watchdog-reconcile.sh --check` performs a read-only byte/hash
comparison for all four scripts and both rendered LaunchAgents. It verifies
the loaded jobs' exact paths, arguments, working directories, log paths and
environment, the health interval and running-or-last-successful state, and all
four privileged root jobs. The self-heal job is demand-started and may be idle.
`--install` first proves the independent root recovery assets and loaded jobs,
then writes validated preimages (including absence markers) under
`~/Library/Application Support/NextLevelApex/backups/`. It stages all six user
artifacts before renaming any target, installs dependencies before the health
script, and restores the exact preimages on a failed commit or final check.
It refuses to install unless the canonical bounded cutover lease is live and
rechecks that lease immediately before every rename. These checks also require
the reconciler to have inherited the exact
owner PID and token of that lease; observing another command's valid sentinel
does not authorize installation. It deliberately does not reload launchd.
Activation and its rollback must remain inside the same lease; installation
alone is not deployment completion. An uncatchable process/host failure still
requires checking the retained preimages before retrying.

Never create `.dns-cutover-in-progress` by hand. Run the bounded wrapper around
the cutover command:

```sh
"$HOME/Library/Application Support/NextLevelApex/bin/nextlevelapex-dns-cutover-lease.sh" \
  --seconds 1800 -- /absolute/path/to/cutover-command
```

The wrapper creates an exact six-line, mode-600 lease containing version,
holder PID, holder process start epoch, a per-run token, creation epoch, and
expiration epoch. The holder command line must contain both
`nextlevelapex-dns-cutover` and that token. Both watchdogs verify the live PID,
its exact start time, file ownership/mode/mtime, and a maximum two-hour lifetime.
The cutover command must remain beneath the wrapper. Supervision is bidirectional:
the wrapper checks the holder and exact lease before command start and throughout
execution, while the holder records and monitors the command PID and exact
process start time. Lease expiry, sentinel loss, holder loss, or wrapper death
terminates the recorded command scope before the wrapper fails. A private,
identity-checked inherited file descriptor tracks trusted descendants across
`setsid` and double-fork; cleanup requires both the original group and observed
scope holders to disappear, including a bounded post-KILL drain. This is
trusted-process containment, not a sandbox for programs that deliberately close
the inherited descriptor. The wrapper removes only its own matching lease
after successful containment cleanup. Missing, malformed, expired, PID-reused,
or hand-created sentinels never suppress enforcement.
The wrapper also exports its exact owner PID and unguessable lease token only to
the foreground command. `DNS Stack Setup` verifies those inherited values
against the six-line sentinel, live holder PID/start time, command identity,
mtime, and time bounds before making its first mutation.
A pre-existing dead-owner sentinel is preserved in `dns-cutover-quarantine`
with hash/identity evidence and replaced atomically by an unresolved blocking
record. That acquisition and every subsequent acquisition fail; no new cutover
is permitted merely because the holder died. An operator must prove the old
command scope empty before removing the exact blocking record. Malformed or
ambiguous sentinels are left untouched and also require operator review.

The cutover command must complete only after all of these are true:

1. The enabled macOS network service mapped to the active IPv4 default-route
   interface contains only `127.0.0.2` as DNS.
2. The canonical `com.nextlevelapex.coredns` agent runs CoreDNS 1.14.6 at
   `127.0.0.1:15053`.
3. The root-owned `com.nextlevelapex.coredns-frontdoor` daemon answers UDP and
   TCP at `127.0.0.2:53`, its binary matches the pinned CoreDNS SHA256, its
   configuration and plist byte-match the repository assets, and
   `com.nextlevelapex.lo0-alias` maintains the dedicated loopback address.
4. The exact static PF anchor and child guard are loaded, PF is enabled, and
   `com.nextlevelapex.dns-pf-enable` owns a live kernel reference whose decimal
   token exactly matches the root-only token file.
5. Pi-hole exposes TCP and UDP DNS at both `127.0.0.1:53053` and
   `192.168.64.2:53`, with upstream exactly
   `host.docker.internal#5053`.
6. dnscrypt-proxy answers TCP and UDP at `127.0.0.1:5053` through its DoH-only
   configuration.

The PF proof covers both DNS transports and both routed address families. IPv4
and, when an IPv6 default route exists, IPv6 UDP/TCP port 53 must return no DNS
response within a one-second client timeout. That bounded behavioral check is
accepted only alongside exact enabled/live main and child PF rules.
The sole off-loopback exception is Pi-hole at `192.168.64.2:53`, and only while
the kernel route to that address is `bridge100`.

## Apple device coexistence

The DNS privacy control plane owns unicast DNS only. Its PF child policy matches
external TCP/UDP destination port 53 plus the dedicated loopback-only backend
ports 15053 and 5053. It does not match Bonjour/mDNS UDP 5353, the IPv4
`224.0.0.251` or IPv6 `ff02::fb` multicast groups, or Apple peer interfaces such
as `awdl`, `llw`, and `p2p`. It never disables or reconfigures those interfaces
and never signals or restarts `mDNSResponder`, `sharingd`, `rapportd`, Sidecar,
AirPlay, or Bluetooth daemons. The only interface mutation is maintenance of the
dedicated `127.0.0.2` alias on `lo0`.

macOS therefore continues to resolve `.local` and link-local reverse zones with
its scoped `options: mdns` resolvers while ordinary unicast DNS uses
`127.0.0.2`. Resolver repair flushes the Directory Service cache after an exact
`networksetup` transaction, but deliberately does not send `SIGHUP` to
`mDNSResponder`; a unicast DNS repair must not purge the shared Bonjour peer
cache. Tunnel-bound DNS still vetoes resolver mutation. A normal `.local` mDNS
resolver block, including one whose reachability field is `Not Reachable`, is
not itself a tunnel and is accepted by that guard.

This preserves the host side of same-link Bonjour, AirDrop, Handoff/Continuity,
AirPlay, Sidecar, and Universal Control. End-to-end availability still depends
on the peer device being awake and eligible, Wi-Fi and Bluetooth settings,
Apple Account/contact policy, and the LAN allowing multicast and peer traffic.
Bonjour multicast normally does not cross subnets; segmented networks need a
Bonjour gateway or equivalent network support. A VPN that blocks local-network
access can still interfere with Continuity, and the watchdog intentionally does
not override that VPN policy. On captive networks, the fail-closed port-53 rule
and fixed-IP encrypted fallback may be unable to complete portal bootstrap when
the network blocks encrypted DNS; weakening that policy requires an explicit,
separately authorized design rather than automatic self-healing.

The current Pi-hole deployment also inherits Pi-hole's
`dns.specialDomains.iCloudPrivateRelay=true` default. It returns NXDOMAIN for
`mask.icloud.com` and `mask-h2.icloud.com` so Apple devices cannot bypass
Pi-hole filtering through iCloud Private Relay. This does not block local
Bonjour or Continuity discovery, but it does make Private Relay unavailable on
this DNS path and can produce Apple's network-compatibility notice. Allowing
Private Relay requires an explicit policy decision because setting
`FTLCONF_dns_specialDomains_iCloudPrivateRelay=false` permits that encrypted
Apple path to bypass Pi-hole filtering; the watchdog must not silently change
that tradeoff.

The root PF guard maintains one static child filter anchor. It permits the
dedicated `127.0.0.2:53` front door and the loopback-only CoreDNS/DNSCrypt
backends, blocks off-loopback IPv4 and IPv6 plaintext DNS, and permits Pi-hole at
`192.168.64.2:53` only through `bridge100` with interface-bound state. It neither
redirects port 53 nor switches forwarding modes. Availability failover belongs
to the root-owned CoreDNS front door. A previously installed NextLevelApex
`rdr-anchor` attachment may remain in `/etc/pf.conf` only as inert compatibility
syntax: the child NAT ruleset must be empty, and any live NAT rule fails proof.
Its presence therefore does not authorize translation or mode switching.
The front door's bounded stages are the user CoreDNS
backend at `127.0.0.1:15053`, direct dnscrypt-proxy at `127.0.0.1:5053`, and an
independent fixed-IP Cloudflare DNS-over-TLS fallback at `tls://1.1.1.1` and
`tls://1.0.0.1` with `tls_servername cloudflare-dns.com`. Only transport failure
or SERVFAIL advances to the next stage. CoreDNS retries transport errors within
the active `forward` block, so each earlier block also contains its later
encrypted endpoints; `next SERVFAIL` handles actual SERVFAIL responses between
blocks. This cumulative layout is bounded and ensures connection refusal still
reaches DoT. The public upstream is never contacted over plaintext port 53.
Watchdog probes of the exact root endpoint allow five seconds, matching the
isolated two-silent-local-stage outage proof. Backend probes retain two seconds.
This prevents a working fallback from being declared down before its own
forwarding stages have completed; it is not a guarantee against all network or
TLS-handshake delays.

PF enablement is intentionally a separate privilege. Apple's boot daemon loads
`/etc/pf.conf` but does not enable PF, and Colima/Internet Sharing cannot be the
owner of a privacy guarantee that must survive their absence.
`com.nextlevelapex.dns-pf-enable` runs at boot, when either PF policy file
changes, and every five minutes as a bounded fallback from the
root-owned `dns-pf-enable.sh`. Under a persistent macOS `lockf` kernel lock it
requires the exact root-owned on-disk main/child files, the exact ordered live
main attachment, the exact live child filter, and an empty child NAT ruleset
before it acquires or reuses a `pfctl -E` reference. A newly acquired decimal
token is re-proved in `pfctl -s References` and atomically published as a
root:wheel mode-600 file. Routine runs never release the reference and never
reload `/etc/pf.conf`; only failed, not-yet-committed acquisition releases its
new token. Explicit uninstall owns any eventual `pfctl -X` operation.

An OS update can replace `/etc/pf.conf` with Apple's stock file. The current
child-only guard intentionally cannot recreate a missing main attachment or
override a foreign main ruleset; it reports degradation and exits unsuccessfully.
Do not assume that loaded root jobs mean enforcement survived an update. Prove
the persisted attachment, live attachment, exact child and enable token again.
Do not blindly reload `/etc/pf.conf`: active Apple/Internet Sharing main
attachments may exist only in the live ruleset. Reintroducing DNS blocking also
requires proving that the effective resolver and encrypted recovery path work,
so an emergency external resolver is not turned into a black hole.

Because the PF guard runs as root, it never inspects or executes either
Homebrew binary. The user health and self-heal watchdogs validate the canonical
Homebrew symlink, its exact non-symlink Cellar target, safe owner/mode metadata,
and the target SHA256 before executing or certifying either binary:

- dnscrypt-proxy 2.1.16:
  `7450bd312c579070c50c6a4e599b9d6fbda8121865f8bfd2376ca1cb2c895cd4`
- CoreDNS 1.14.6:
  `b7ac3ea69f86bb837d3892ec9574aae47b0766cc139042a66d0a84dde4565d7e`

The canonical pins mirror `DNSCRYPT_PROXY_REQUIRED_SHA256` and
`COREDNS_REQUIRED_SHA256` in `nextlevelapex/tasks/dns_stack_runtime.py`; asset
tests require both watchdogs to match them. A binary/version update must update
and verify both pins before watchdog installation.
The watchdogs also pin the complete root Corefile SHA256 and its normalized
three-stage forwarding contract. This binds the runtime privacy claim to the
fixed DoT endpoints, SNI, failover RCODES, and bounded attempt/time settings.

Within the lease, load the exact self-heal LaunchAgent before reloading the
health LaunchAgent, retain a rollback for both loaded jobs and all six files,
and run the reconciler's final `--check`. After the lease exits, request a health
run to verify the normal transition. The health process proves the independent root
front door first, then repairs dnscrypt-proxy and user CoreDNS. Failure of those
user services is availability-degraded but does not invalidate a behaviorally
working, hash-pinned root DoT fallback when each noncanonical local upstream is
also proven nonanswering. An answering noncanonical `15053` or `5053` listener
cannot be relabeled as DoT. Colima/Pi-hole mutation is not started until both
user services recover. Every Docker read or mutation explicitly uses the
`colima` context. A stopped or unhealthy
Pi-hole is started/restarted only when its pinned image digest and ID, managed
label, exact v6 environment, secret-file wiring, data mounts, port publications,
restart policy, network mode, empty capability additions, default namespace and
device isolation, no container DNS/link/sysctl override, the sole persistent
`host.docker.internal:192.168.5.2` host mapping, the image-default
entrypoint/command, and unprivileged state all match. Specification drift is
manual-review-only; the watchdog never deletes or recreates a container. A restart
also requires a proven in-container UDP/TCP DNS listener failure, rechecked against
the exact container ID before mutation. Bridge, correlation, filtering, and
unproven executor failures cannot authorize restarting a healthy service.
Correlation reads the query log as text (`grep -aF`) so NUL bytes do not suppress
otherwise-valid query and forwarding evidence.

Health and self-heal run as separate launchd jobs under a process supervisor,
with 270-second and 300-second outer deadlines respectively. Health requests
self-heal through `launchctl kickstart` only after validating the installed and
loaded job contract; it does not fork an unsupervised repair child. Self-heal
creates one 240-second absolute deadline at entry and passes it unchanged through
lock recursion and the synchronous coordinator-to-worker handoff. The worker
therefore receives the remaining time, not a fresh budget. A successful job
request is reported as requested, not as proven running.

Health, self-heal coordination, and the synchronous repair worker use separate
per-user macOS `lockf` kernel locks. Their persistent `-k` lock files are never
unlinked; a crash releases the kernel lock immediately, and concurrent
contenders cannot remove or replace one another's ownership. PID/start files
are retained only as observational metadata and never override the kernel lock.
The coordinator does not write shared result state while a worker owns it.
Read-only preflight does not consume a repair attempt. After exact target
revalidation, the first mutation repeats the encrypted recovery/deadline/cutover
proofs and atomically records one attempt immediately before command execution;
follow-up commands repeat those proofs without consuming another attempt.

The health watchdog never writes macOS DNS settings. The self-healer may restore
only `127.0.0.2` on the same twice-resolved active physical `enN` service after
rejecting VPN, tunnel, and captive-portal-like services and re-proving the exact
root Corefile and daemon identity, direct frontdoor DNS behavior, DNSSEC
SERVFAIL behavior, PF, plaintext blocking, and credential-free
OpenAI-or-Anthropic reachability immediately before mutation. It never releases
DNS to DHCP or an external resolver. `encrypted-fallback` is a safe availability
mode even when dnscrypt-proxy and user CoreDNS are both unavailable;
`fail-closed` is emitted only when the root encrypted fallback is unavailable
and PF blocking is proven.
Behavioral probes alone never promote PF to proven: both watchdogs must also
read the exact live anchor through the narrowly scoped, read-only `sudo` policy.
Missing authorization or a missing/mismatched static policy
remains policy degradation and prevents disruptive self-heal actions.
The live main filter rules must contain exactly one NextLevelApex attachment
before the Apple wildcard attachment; source-file order alone is not accepted
as live proof.
Network checks never assume the service is named Wi-Fi: each run resolves the
default-route interface through `networksetup -listnetworkserviceorder`, reads
that exact service, and requires its resolver to be solely `127.0.0.2` before
combining direct UDP/TCP endpoint probes with the macOS resolver API result.

### Missing PF attachment recovery (2026-10-09)

The existing `dns-pf-enable.sh` now repairs the known missing-attachment case
under its existing kernel lock. No new service or public DNS fallback is added.
It accepts an intact canonical child and either the exact stock Apple main file
or an already valid on-disk attachment. Missing live attachment recovery accepts
only the observed Apple/Internet Sharing main-anchor forms. Partial, duplicated,
late, conflicting, or unfamiliar live rules require operator review.

Before mutation it snapshots disk configuration, main filter/NAT, and child
filter/NAT into one root-private fixed slot:
`/var/backups/com.nextlevelapex.dns-pf-attachment`. It syntax-checks candidates
and rechecks the snapshots before applying. It loads only its child and a
filter-only main snapshot with its attachment inserted ahead of Apple's filter
anchor. It never loads main NAT/options, flushes states, or disables PF.

Postconditions require the exact child, valid disk/live attachment, identical
main NAT, and the exact expected main filter. A failed transaction attempts
disk/main-filter rollback, refuses to overwrite concurrent unfamiliar changes,
and latches `status` as failed/preparing so subsequent scheduled runs do not
retry mutations. An unattached canonical child may remain after rollback; this
does not attach it to the main policy. The fixed slot is reused only after a
completed repair, and healthy repeated runs do not rewrite it. An operator must
inspect a failed slot and the live state before archiving/resetting the latch.
SIGKILL or power loss cannot run rollback; the persisted incomplete status
requires manual review. This is deliberately not unrestricted PF reconciliation.

The health check now distinguishes a missing guard, configuration mismatch,
and a loaded-but-failing guard. A running process alone no longer counts as a
successful guard execution. The enable-script hash is pinned consistently in
the health check, self-healer, and Python diagnostics.

Verification: simulated transaction and diagnostic tests exercise successful
repair, no-op repeats, disk-only/live-only loss, unsafe inputs, load failures,
NAT interference, rollback, failure latching, and notification classification.
Live deployment restored the attachment with identical pre/post NAT and both
existing PF jobs exiting zero. Reboot persistence must be tested separately;
LaunchDaemon reload tests are not evidence of a full reboot test.

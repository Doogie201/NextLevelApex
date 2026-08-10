# DNS watchdog runtime

The watchdog source of truth is:

- `assets/bin/dns-stack-healthcheck.sh`
- `assets/bin/dns-stack-selfheal.sh`
- `assets/bin/nextlevelapex-dns-cutover-lease.sh`
- `assets/launch_agents/com.nextlevelapex.dns-health.plist.j2`
- `assets/coredns/Corefile-frontdoor`
- `assets/launch_daemons/com.nextlevelapex.coredns-frontdoor.plist`
- `assets/launch_daemons/com.nextlevelapex.lo0-alias.plist`
- `assets/bin/dns-pf-enable.sh`
- `assets/launch_daemons/com.nextlevelapex.dns-pf-enable.plist`

The installed paths are:

- `~/Library/Application Support/NextLevelApex/bin/dns-stack-healthcheck.sh`
- `~/Library/Application Support/NextLevelApex/bin/dns-stack-selfheal.sh`
- `~/Library/Application Support/NextLevelApex/bin/nextlevelapex-dns-cutover-lease.sh`
- `~/Library/LaunchAgents/com.nextlevelapex.dns-health.plist`
- `/Library/Application Support/NextLevelApex/coredns-frontdoor/{coredns,Corefile}`
- `/Library/LaunchDaemons/com.nextlevelapex.coredns-frontdoor.plist`
- `/Library/LaunchDaemons/com.nextlevelapex.lo0-alias.plist`
- `/Library/Application Support/NextLevelApex/bin/dns-pf-enable.sh`
- `/Library/LaunchDaemons/com.nextlevelapex.dns-pf-enable.plist`
- `/var/run/com.nextlevelapex.dns-pf.token`

`assets/bin/dns-watchdog-reconcile.sh --check` performs a read-only byte/hash
comparison for all three scripts, renders and byte-compares the LaunchAgent, validates
its label and exact program arguments, and confirms that the loaded launchd job
has the exact plist path, program, arguments, working directory, log paths,
environment, interval, and a running or last-successful state.
`--install` first writes validated backups under
`~/Library/Application Support/NextLevelApex/backups/`, then atomically installs
the managed files. It refuses to install unless the canonical bounded cutover
lease is live and rechecks that lease immediately before installed-file
mutation. It deliberately does not reload launchd.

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
The holder also exits if its supervising wrapper dies, so the cutover command
must remain in the foreground beneath the wrapper. Supervision is bidirectional:
the wrapper checks the holder and exact lease before command start and throughout
execution, while the holder records and monitors the command PID and exact
process start time. Lease expiry, sentinel loss, holder loss, or wrapper death
terminates the recorded command before the wrapper fails. The wrapper removes
only its own matching lease on exit. Missing, malformed, expired, PID-reused, or
hand-created sentinels never suppress enforcement. The wrapper never removes a
pre-existing sentinel, including one left by a holder killed with `SIGKILL`.
The cutover command must not daemonize or detach repair children; its foreground
PID is the bounded process the lease can supervise and terminate.
The wrapper also exports its exact owner PID and unguessable lease token only to
the foreground command. `DNS Stack Setup` verifies those inherited values
against the six-line sentinel, live holder PID/start time, command identity,
mtime, and time bounds before making its first mutation.
After independently verifying that such a lease is invalid, an operator must
remove that exact file before starting another cutover. This deliberate manual
step prevents stale-recovery races from unlinking a concurrently acquired live
lease.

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

PF enablement is intentionally a separate privilege. Apple's boot daemon loads
`/etc/pf.conf` but does not enable PF, and Colima/Internet Sharing cannot be the
owner of a privacy guarantee that must survive their absence.
`com.nextlevelapex.dns-pf-enable` runs at boot and every ten seconds from the
root-owned `dns-pf-enable.sh`. Under a persistent macOS `lockf` kernel lock it
requires the exact root-owned on-disk main/child files, the exact ordered live
main attachment, the exact live child filter, and an empty child NAT ruleset
before it acquires or reuses a `pfctl -E` reference. A newly acquired decimal
token is re-proved in `pfctl -s References` and atomically published as a
root:wheel mode-600 file. Routine runs never release the reference and never
reload `/etc/pf.conf`; only failed, not-yet-committed acquisition releases its
new token. Explicit uninstall owns any eventual `pfctl -X` operation.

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

After the wrapper exits, reload `com.nextlevelapex.dns-health` only when a
transition check is desired. The health process proves the independent root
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
device isolation, no container DNS/host/link/sysctl override, the image-default
entrypoint/command, and unprivileged state all match. Specification drift is
manual-review-only; the watchdog never deletes or recreates a container.

Health, self-heal coordination, and the asynchronous repair worker use separate
per-user macOS `lockf` kernel locks. Their persistent `-k` lock files are never
unlinked; a crash releases the kernel lock immediately, and concurrent
contenders cannot remove or replace one another's ownership. PID/start files
are retained only as observational metadata and never override the kernel lock.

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

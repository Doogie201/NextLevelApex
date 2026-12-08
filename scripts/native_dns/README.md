# Native DNS candidate toolkit

`candidate.py` authors an **unqualified, offline candidate**. It does not install a
service, change DNS, load PF, stop existing services, or start a listener. Generated
files contain local policy and belong outside Git, in a private working directory.
Do not run it with sudo. The existing `127.0.0.2` recovery path stays in place.

The separate, explicitly invoked `qualify.py` starts and cleans up temporary
loopback listeners on test ports. It checks sampled live-policy parity, encrypted
provider/certificate failures and low-rate latency. Its output always retains
`qualified_for_production: false`; it cannot satisfy the remaining promotion gates.

The reviewed candidate is AdGuard Home **v1.0.2**, released on 2026-12-07. A recent
stable release is not automatically qualified for this machine. The fetch command
requires GnuPG or an isolated PGPy verifier; it verifies HTTPS downloads, a pinned archive digest and checksum
manifest, then the detached executable signature against the exact documented
AdGuard primary signing-key fingerprint. It never executes the downloaded binary.
The signing-key body is pinned as well; key updates require review.
If GnuPG is unavailable, pass `--verifier-python /absolute/private/tool-venv/bin/python`
with PGPy and its dependencies installed from reviewed, hash-pinned artifacts. The
tool has no dependency installer and never modifies the project or global Python
environment. Retain the exact dependency versions and artifact hashes with test
evidence. `verify_release.py` also supports negative tests on modified copies.

```sh
python scripts/native_dns/candidate.py fetch --output-dir /absolute/private/work/release
python scripts/native_dns/candidate.py export \
  --gravity-snapshot /absolute/private/work/gravity.backup.db \
  --group 0 --output /absolute/private/work/policy.json
python scripts/native_dns/candidate.py author \
  --policy /absolute/private/work/policy.json \
  --output /absolute/private/work/AdGuardHome.yaml
```

`--group` must name the **verified effective groups of this Mac's Pi-hole client**;
zero above is only an example. Use a consistent SQLite backup, not a copy of a live
database with pending WAL data. The exporter uses read-only immutable SQLite and
never contacts the Pi-hole API or reads its password. It imports active gravity,
exact allow/deny rules and supported allow adlists for the supplied groups. It
refuses unsupported schema, regex/ABP rules and group ambiguity. It does not migrate
Pi-hole local DNS records, CNAMEs, per-client behavior or special-domain handling;
these must be separately inventoried and qualified before any cutover.

Generated JSON is valid YAML. Default DNS and web ports are `127.0.0.1:16053` and
`127.0.0.1:18080`. The web API is deliberately unauthenticated **only for isolated
candidate testing on loopback**; this config must never be copied into production.
Production ports and the existing DNS ports are refused. No remote filter lists,
OS-hosts imports, private PTR resolvers, client rDNS/WHOIS, Safe Browsing, parental
lookups or automatic update checks should be enabled during qualification. If a
reviewer explicitly starts the binary, include `--no-check-update`.

Upstream and fallback use authenticated DoT stamps containing fixed Cloudflare
(1.1.1.1, cloudflare-dns.com) and DNS.SB (185.222.222.222, dot.sb) addresses. Empty certificate hashes retain
normal PKI verification. Stamps supply a static IP resolver, avoiding system/plain
DNS bootstrap. The operators are independent. DNS.SB documents no query logging, no ECS,
unfiltered answers and DNSSEC validation (https://dns.sb/faq/). Qualification must
verify each endpoint independently. Filtering precedes both upstream paths, and allowed literal names use
exact hostname anchors rather than allowing every subdomain. The 4 MiB cache
respects upstream TTLs; optimistic/stale serving is disabled.

Before deployment, require: executable signature verification; binary configuration
validation; fixed-IP/SNI certificate validation including a deliberate wrong-name
negative test on isolated ports; no plaintext-bootstrap egress; exact allow/block
and CNAME parity against live Pi-hole; filtering with each encrypted upstream alone;
bounded latency/error measurements; real sleep/wake qualification; a root-owned,
hash-pinned fixed `127.0.0.2` endpoint; and proven independent encrypted recovery
with Colima, DNSCrypt and user agents absent. This toolkit provides no cutover path.

Primary sources:

- [Official release and assets](https://github.com/AdguardTeam/AdGuardHome/releases/tag/v1.0.2)
- [Release verification and signing fingerprint](https://adguard-dns.io/kb/adguard-home/running-securely/#verify-releases)
- [Configuration documentation](https://adguard-dns.io/kb/adguard-home/configuration/)
- [Tagged dependency and schema defaults](https://github.com/AdguardTeam/AdGuardHome/blob/v1.0.2/internal/home/config.go)
- [Fixed-address stamp handling](https://github.com/AdguardTeam/dnsproxy/blob/v0.87.0/upstream/upstream.go#L292-L325)
- [DoT server-name and certificate validation](https://github.com/AdguardTeam/dnsproxy/blob/v0.87.0/upstream/dot.go#L57-L77)
- [DNS stamp wire format](https://dnscrypt.info/stamps-specifications/#dns-over-tls-stamps)
- [Exact-domain and hostname-anchor filtering semantics](https://adguard-dns.io/kb/general/dns-filtering-syntax/)

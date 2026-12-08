import { classifyDiagnose, parseDiagnoseLine } from "../diagnose";

describe("diagnose parser and classifier", () => {
  it("parses canonical one-line diagnose output", () => {
    const raw =
      'DNS_MODE=local-private RESOLVER=127.0.0.2 PIHOLE=reachable PIHOLE_UPSTREAM=host.docker.internal#5053 COREDNS=ok DNSCRYPT_PROXY=ok ROOT_DOT=standby PLAINTEXT_DNS=no NOTES="ok"';

    const parsed = parseDiagnoseLine(raw);

    expect(parsed.dnsMode).toBe("local-private");
    expect(parsed.resolver).toBe("127.0.0.2");
    expect(parsed.pihole).toBe("reachable");
    expect(parsed.coredns).toBe("ok");
    expect(parsed.dnscryptProxy).toBe("ok");
    expect(parsed.rootDot).toBe("standby");
    expect(parsed.plaintextDns).toBe("no");
    expect(classifyDiagnose(parsed)).toBe("OK");
  });

  it("returns DEGRADED when filtering is unavailable but encrypted fallback is healthy", () => {
    const raw =
      'DNS_MODE=encrypted-fallback RESOLVER=127.0.0.2 PIHOLE=missing PIHOLE_UPSTREAM=unknown COREDNS=ok DNSCRYPT_PROXY=ok ROOT_DOT=standby PLAINTEXT_DNS=no NOTES="encrypted-fallback-active"';

    const parsed = parseDiagnoseLine(raw);
    expect(classifyDiagnose(parsed)).toBe("DEGRADED");
  });

  it("returns DEGRADED when DNSCrypt is down but the independent root DoT plane is proven", () => {
    const raw =
      'DNS_MODE=encrypted-fallback RESOLVER=127.0.0.2 PIHOLE=unavailable PIHOLE_UPSTREAM=host.docker.internal#5053 COREDNS=down DNSCRYPT_PROXY=down ROOT_DOT=ok PLAINTEXT_DNS=no NOTES="dnscrypt-proxy-down;root-dot-fallback-active"';

    const parsed = parseDiagnoseLine(raw);
    expect(classifyDiagnose(parsed)).toBe("DEGRADED");
  });

  it("returns BROKEN when DNSCrypt is down and root DoT is not proven", () => {
    const raw =
      'DNS_MODE=encrypted-fallback RESOLVER=127.0.0.2 PIHOLE=unavailable PIHOLE_UPSTREAM=unknown COREDNS=down DNSCRYPT_PROXY=down ROOT_DOT=down PLAINTEXT_DNS=no NOTES="root-dot-fallback-unproven"';

    const parsed = parseDiagnoseLine(raw);
    expect(classifyDiagnose(parsed)).toBe("BROKEN");
  });

  it("does not let root DoT weaken local-private component requirements", () => {
    const raw =
      'DNS_MODE=local-private RESOLVER=127.0.0.2 PIHOLE=reachable PIHOLE_UPSTREAM=host.docker.internal#5053 COREDNS=ok DNSCRYPT_PROXY=down ROOT_DOT=ok PLAINTEXT_DNS=no NOTES="inconsistent-local-private"';

    const parsed = parseDiagnoseLine(raw);
    expect(classifyDiagnose(parsed)).toBe("BROKEN");
  });

  it("requires a pinned root front door even when the user plane is healthy", () => {
    const raw =
      'DNS_MODE=local-private RESOLVER=127.0.0.2 PIHOLE=reachable PIHOLE_UPSTREAM=host.docker.internal#5053 COREDNS=ok DNSCRYPT_PROXY=ok PLAINTEXT_DNS=no NOTES="legacy-modern-record"';

    const parsed = parseDiagnoseLine(raw);
    expect(parsed.rootDot).toBe("legacy-unproven");
    expect(classifyDiagnose(parsed)).toBe("BROKEN");
  });

  it("returns BROKEN when fail-closed PF evidence is unproven", () => {
    const raw =
      'DNS_MODE=encrypted-fallback RESOLVER=127.0.0.2 PIHOLE=missing PIHOLE_UPSTREAM=unknown COREDNS=down DNSCRYPT_PROXY=down ROOT_DOT=ok PLAINTEXT_DNS=unproven NOTES="pf-enforcement-unproven"';

    const parsed = parseDiagnoseLine(raw);
    expect(classifyDiagnose(parsed)).toBe("BROKEN");
  });

  it("returns BROKEN when the Pi-hole upstream is plaintext", () => {
    const raw =
      'DNS_MODE=encrypted-fallback RESOLVER=127.0.0.2 PIHOLE=reachable PIHOLE_UPSTREAM=8.8.8.8 COREDNS=ok DNSCRYPT_PROXY=ok ROOT_DOT=standby PLAINTEXT_DNS=no NOTES="plaintext-upstream"';

    const parsed = parseDiagnoseLine(raw);
    expect(classifyDiagnose(parsed)).toBe("BROKEN");
  });

  it("parses retired output only for read-only history compatibility", () => {
    const raw =
      'DNS_MODE=local-private RESOLVER=192.168.64.2 PIHOLE=running PIHOLE_UPSTREAM=host.docker.internal#5053 CLOUDFLARED=ok PLAINTEXT_DNS=no NOTES="legacy-record"';

    const parsed = parseDiagnoseLine(raw);

    expect(parsed.coredns).toBe("legacy-unknown");
    expect(parsed.dnscryptProxy).toBe("ok");
    expect(parsed.rootDot).toBe("legacy-unproven");
    expect(classifyDiagnose(parsed)).toBe("BROKEN");
  });

  it("throws when required fields are missing", () => {
    expect(() => parseDiagnoseLine("DNS_MODE=local-private RESOLVER=127.0.0.2")).toThrow(
      /Missing diagnose field/,
    );
  });
});

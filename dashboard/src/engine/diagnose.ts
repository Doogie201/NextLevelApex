export interface DiagnoseSummary {
  dnsMode: string;
  resolver: string;
  pihole: string;
  piholeUpstream: string;
  coredns: string;
  dnscryptProxy: string;
  rootDot: string;
  plaintextDns: string;
  notes: string;
}

export type HealthBadge = "OK" | "DEGRADED" | "BROKEN";

const REQUIRED_KEYS = [
  "DNS_MODE",
  "RESOLVER",
  "PIHOLE",
  "PIHOLE_UPSTREAM",
  "PLAINTEXT_DNS",
  "NOTES",
] as const;

function parsePairs(line: string): Record<string, string> {
  const regex = /([A-Z_]+)=("(?:[^"\\]|\\.)*"|\S+)/g;
  const tokens: Record<string, string> = {};

  for (const match of line.matchAll(regex)) {
    const key = match[1];
    if (!key) {
      continue;
    }
    const rawValue = match[2] ?? "";
    tokens[key] = rawValue.startsWith('"') && rawValue.endsWith('"')
      ? rawValue.slice(1, -1)
      : rawValue;
  }

  return tokens;
}

export function parseDiagnoseLine(line: string): DiagnoseSummary {
  const trimmed = line.trim();
  if (!trimmed) {
    throw new Error("Diagnose output is empty.");
  }

  const parsed = parsePairs(trimmed);
  for (const key of REQUIRED_KEYS) {
    if (parsed[key] === undefined) {
      throw new Error(`Missing diagnose field: ${key}`);
    }
  }

  const dnscryptProxy = parsed.DNSCRYPT_PROXY ?? parsed.CLOUDFLARED;
  if (dnscryptProxy === undefined) {
    throw new Error("Missing diagnose field: DNSCRYPT_PROXY");
  }

  const legacyCloudflaredRecord =
    parsed.DNSCRYPT_PROXY === undefined && parsed.CLOUDFLARED !== undefined;
  if (!legacyCloudflaredRecord && parsed.COREDNS === undefined) {
    throw new Error("Missing diagnose field: COREDNS");
  }

  return {
    dnsMode: parsed.DNS_MODE!,
    resolver: parsed.RESOLVER!,
    pihole: parsed.PIHOLE!,
    piholeUpstream: parsed.PIHOLE_UPSTREAM!,
    coredns: legacyCloudflaredRecord ? "legacy-unknown" : parsed.COREDNS!,
    dnscryptProxy,
    rootDot: parsed.ROOT_DOT ?? "legacy-unproven",
    plaintextDns: parsed.PLAINTEXT_DNS!,
    notes: parsed.NOTES!,
  };
}

export function classifyDiagnose(summary: DiagnoseSummary): HealthBadge {
  const notes = new Set(summary.notes.split(";").filter(Boolean));
  const localPrivateMode = summary.dnsMode === "local-private";
  const encryptedFallbackMode = summary.dnsMode === "encrypted-fallback";
  const vpnMode = summary.dnsMode === "vpn-authoritative";
  const resolverIsExpected = localPrivateMode || encryptedFallbackMode
    ? summary.resolver === "127.0.0.2"
    : vpnMode && summary.resolver !== "unknown";

  if (notes.has("plaintext-upstream")) {
    return "BROKEN";
  }

  if (
    localPrivateMode &&
    resolverIsExpected &&
    summary.coredns === "ok" &&
    summary.dnscryptProxy === "ok" &&
    (summary.rootDot === "standby" || summary.rootDot === "ok") &&
    summary.pihole === "reachable" &&
    summary.plaintextDns === "no"
  ) {
    return "OK";
  }

  if (vpnMode && resolverIsExpected && summary.plaintextDns !== "yes") {
    return "DEGRADED";
  }

  if (!encryptedFallbackMode || !resolverIsExpected || summary.plaintextDns !== "no") {
    return "BROKEN";
  }

  if (
    (summary.dnscryptProxy === "ok" && summary.rootDot === "standby") ||
    summary.rootDot === "ok"
  ) {
    return "DEGRADED";
  }

  return "BROKEN";
}

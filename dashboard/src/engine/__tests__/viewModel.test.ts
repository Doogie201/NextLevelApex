import {
  classifyCommandOutcome,
  groupTaskResults,
  healthBadgeFromDiagnose,
  isStale,
  summarizeCommandResult,
  type CommandResponse,
} from "../viewModel";

function baseResponse(overrides: Partial<CommandResponse>): CommandResponse {
  return {
    ok: true,
    commandId: "diagnose",
    exitCode: 0,
    timedOut: false,
    errorType: "none",
    stdout: "",
    stderr: "",
    httpStatus: 200,
    diagnose: {
      summary: {
        dnsMode: "local-private",
        resolver: "127.0.0.2",
        pihole: "reachable",
        piholeUpstream: "host.docker.internal#5053",
        coredns: "ok",
        dnscryptProxy: "ok",
        rootDot: "standby",
        plaintextDns: "no",
        notes: "ok",
      },
      badge: "OK",
    },
    ...overrides,
  };
}

describe("view model helpers", () => {
  it("maps healthy diagnose output to PASS and OK", () => {
    const result = baseResponse({});
    expect(classifyCommandOutcome(result)).toBe("PASS");
    expect(healthBadgeFromDiagnose(result)).toBe("OK");
  });

  it("maps command failures to degraded and clear messages", () => {
    const result = baseResponse({
      ok: false,
      errorType: "missing_nlx",
      error: "command not found",
    });

    expect(classifyCommandOutcome(result)).toBe("FAIL");
    expect(healthBadgeFromDiagnose(result)).toBe("DEGRADED");
    expect(summarizeCommandResult(result)).toMatch(/nlx not found/i);
  });

  it("handles deterministic reason codes without optional payload fields", () => {
    const result = baseResponse({
      ok: false,
      commandId: "dryRunAll",
      badge: "DEGRADED",
      reasonCode: "SINGLE_FLIGHT",
      diagnose: undefined,
      taskResults: undefined,
      events: undefined,
    });

    expect(() => classifyCommandOutcome(result)).not.toThrow();
    expect(healthBadgeFromDiagnose(result)).toBe("DEGRADED");
    expect(summarizeCommandResult(result)).toMatch(/already running/i);
  });

  it("tolerates empty event arrays for timeline rendering paths", () => {
    const result = baseResponse({
      commandId: "dryRunAll",
      diagnose: undefined,
      events: [],
      taskResults: [],
    });

    expect(() => summarizeCommandResult(result)).not.toThrow();
    expect(classifyCommandOutcome(result)).toBe("PASS");
  });

  it("detects stale timestamps", () => {
    const now = Date.parse("2026-02-21T20:00:00.000Z");
    expect(isStale("2026-02-21T19:40:00.000Z", now, 10 * 60 * 1000)).toBe(true);
    expect(isStale("2026-02-21T19:59:00.000Z", now, 10 * 60 * 1000)).toBe(false);
  });

  it("groups mixed task lines by severity and task deterministically", () => {
    const grouped = groupTaskResults([
      { taskName: "Mise", status: "PASS", reason: "ok" },
      { taskName: "DNSCrypt Proxy", status: "FAIL", reason: "timeout" },
      { taskName: "DNSCrypt Proxy", status: "WARN", reason: "slow" },
      { taskName: "DNS Stack Sanity Check", status: "WARN", reason: "degraded" },
    ]);

    expect(grouped.bySeverity.map((entry) => entry.severity)).toEqual(["FAIL", "WARN", "PASS"]);
    expect(grouped.byTask.map((entry) => entry.taskName)).toEqual([
      "DNS Stack Sanity Check",
      "DNSCrypt Proxy",
      "Mise",
    ]);
    expect(grouped.byTask[1]?.items.map((item) => item.status)).toEqual(["FAIL", "WARN"]);
  });
});

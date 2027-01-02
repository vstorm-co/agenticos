import { expect, it } from "vitest";

import { datasetResults } from "@/lib/dataset-results";
import { arm, evalRun, SUMMARY } from "@/test-utils/eval-runs";

const scored = (id: string, rate: number | null, rest = {}) =>
  evalRun({ id, arms: [arm({ summary: { ...SUMMARY, pass_rate: rate } })], ...rest });

it("keeps the newest finished result and the same agent's trend, oldest first", () => {
  const results = datasetResults([
    scored("running", 0.1, { status: "running" }),
    scored("newest", 0.9, { ended_at: null, created_at: "2026-10-15T10:00:00Z" }),
    scored("other-agent", 0.2, { agent_id: "agent-2" }),
    scored("older", 0.5),
    scored("unscored", null),
  ]);
  expect(results.get("ds-1")).toEqual({
    agentId: "agent-1",
    rate: 0.9,
    trend: [0.5, 0.9],
    worse: false,
    at: "2026-10-15T10:00:00Z",
  });
});

it("stops the trend at five results", () => {
  const runs = [0.9, 0.8, 0.7, 0.6, 0.5, 0.4].map((rate) => scored(`run-${rate}`, rate));
  expect(datasetResults(runs).get("ds-1")?.trend).toEqual([0.5, 0.6, 0.7, 0.8, 0.9]);
});

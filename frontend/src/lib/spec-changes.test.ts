import { describe, expect, it } from "vitest";

import { specChanges } from "./spec-changes";
import type { AgentSpec, CapabilityBindingSpec } from "@/types/agents";

const spec = (over: Partial<AgentSpec> = {}): AgentSpec => ({
  name: "Support",
  instructions: "Be helpful.",
  model_settings: {},
  capabilities: [],
  collection_ids: [],
  skill_ids: [],
  context_ids: [],
  mcp_servers: [],
  ...over,
});
const bound = (over: Partial<CapabilityBindingSpec> = {}): CapabilityBindingSpec => ({
  id: "gmail",
  config: {},
  approval: "default",
  tool_approval: {},
  tool_overrides: {},
  secret_id: null,
  enabled: true,
  ...over,
});
const between = (a: Partial<AgentSpec>, b: Partial<AgentSpec>) => specChanges(spec(a), spec(b));

describe("specChanges", () => {
  it("finds nothing in key order, an absent field or a new format number", () => {
    expect(
      between(
        { model_settings: { temperature: 1, max_tokens: 5 }, budget: null, spec_version: 1 },
        { model_settings: { max_tokens: 5, temperature: 1 }, spec_version: 2 },
      ),
    ).toEqual([]);
  });

  it.each([
    [[], [bound()], "added"],
    [[bound()], [], "removed"],
    [[bound()], [bound({ enabled: false })], "removed"],
    [[bound()], [bound({ approval: "required" })], "asks"],
    [[bound({ tool_approval: { send: "required" } })], [bound()], "acts"],
    [[bound()], [bound({ config: { a: 1 } })], "settings"],
  ] as const)("names what happened to a capability", (before, after, change) => {
    expect(between({ capabilities: [...before] }, { capabilities: [...after] })).toEqual([
      { kind: "capability", id: "gmail", change },
    ]);
  });

  it("says nothing of a capability that stayed as it was", () => {
    const charts = bound({ id: "charts" });
    expect(between({ capabilities: [bound()] }, { capabilities: [bound(), charts] })).toEqual([
      { kind: "capability", id: "charts", change: "added" },
    ]);
  });

  it("counts an edit to a capability that is off, which no sentence covers", () => {
    expect(
      between(
        { capabilities: [bound({ enabled: false })] },
        { capabilities: [bound({ enabled: false, config: { a: 1 } })] },
      ),
    ).toEqual([{ kind: "other", count: 1 }]);
  });

  it("keeps the lines of the instructions that moved", () => {
    expect(between({ instructions: "One\n\nTwo" }, { instructions: "One\nThree" })).toEqual([
      { kind: "instructions", added: ["Three"], removed: ["Two"] },
    ]);
  });

  it("names the model, the limit and what is linked, and counts the rest", () => {
    expect(
      between(
        { model_profile_id: "m-1", budget: { monthly_usd: 5 }, skill_ids: ["a"] },
        {
          model_profile_id: null,
          budget: { monthly_usd: 20 },
          skill_ids: ["b", "c"],
          name: "Sales",
          max_steps: 4,
        },
      ),
    ).toEqual([
      { kind: "model", after: null },
      { kind: "budget", before: 5, after: 20 },
      { kind: "linked", field: "skill_ids", added: 2, removed: 1 },
      { kind: "other", count: 2 },
    ]);
  });

  it("counts a budget edit that leaves the limit alone", () => {
    expect(
      between(
        { budget: { monthly_usd: 5, hourly_percent: 10 } },
        { budget: { monthly_usd: 5, hourly_percent: 20 } },
      ),
    ).toEqual([{ kind: "other", count: 1 }]);
  });
});

import { describe, expect, it } from "vitest";

import type { CostByAgent } from "@/types/runs";
import { agentSpend } from "./agent-spend";

function row(overrides: Partial<CostByAgent> = {}): CostByAgent {
  return {
    agent_id: "agent-1",
    agent_name: "Billing clerk",
    agent_slug: "billing-clerk",
    model_label: null,
    cost_usd: "1.25",
    run_count: 7,
    partial_run_count: 3,
    month_to_date_usd: "4.00",
    monthly_cap_usd: null,
    ...overrides,
  };
}

describe("agentSpend", () => {
  it("takes platform work out of each figure, and names it beside them", () => {
    const [line] = agentSpend([
      row({ background_usd: "0.25", background_run_count: 2, background_partial_run_count: 1 }),
    ]);

    expect(line).toMatchObject({
      ownCost: "1",
      ownRuns: 5,
      ownUnpriced: 2,
      platformCost: "0.25",
      platformUnpriced: 1,
    });
  });

  it("keeps the whole figures, and the month its budget counts", () => {
    const [line] = agentSpend([row({ background_usd: "0.25", background_run_count: 2 })]);

    expect(line).toMatchObject({ cost_usd: "1.25", run_count: 7, month_to_date_usd: "4.00" });
  });

  it("subtracts decimals, so the two parts add up to the bill", () => {
    const [line] = agentSpend([row({ cost_usd: "0.3", background_usd: "0.1" })]);

    expect(line?.ownCost).toBe("0.2");
  });

  it("leaves a row whole, and platform work without a figure, where it does not say", () => {
    const [line] = agentSpend([row()]);

    expect(line).toMatchObject({
      ownCost: "1.25",
      ownRuns: 7,
      ownUnpriced: 3,
      platformCost: null,
      platformUnpriced: 0,
    });
  });

  it("puts the agent whose own runs cost the most first, and leaves its input alone", () => {
    const rows = [
      row({ agent_id: "starter", cost_usd: "9", background_usd: "9" }),
      row({ agent_id: "small", cost_usd: "2" }),
      row({ agent_id: "large", cost_usd: "10", background_usd: "1" }),
    ];

    expect(agentSpend(rows).map((line) => line.agent_id)).toEqual(["large", "small", "starter"]);
    expect(rows.map((line) => line.agent_id)).toEqual(["starter", "small", "large"]);
  });

  it("has no cost of its own for an amount it cannot read", () => {
    expect(agentSpend([row({ cost_usd: "invalid" })])[0]?.ownCost).toBeNull();
  });
});

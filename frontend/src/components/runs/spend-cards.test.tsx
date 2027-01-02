import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import type { Period } from "@/lib/dashboard/period";
import { agentSpend } from "@/lib/runs/agent-spend";
import type { CostByAgent, ToolApproval } from "@/types/runs";
import { AgentSpendCards } from "./agent-spend-cards";
import { CapMeter } from "./cap-meter";
import { quoteOf, RequestQuote } from "./request-quote";

vi.mock("@/components/agents/agent-avatar", () => ({ AgentAvatar: () => null }));

const PERIOD: Period = { preset: "30d", from: "2026-12-01", to: "2026-12-30" };

const row = (id: string, cost: string, extra: Partial<CostByAgent> = {}) =>
  ({
    agent_id: id,
    agent_slug: id,
    agent_name: `Agent ${id}`,
    cost_usd: cost,
    run_count: 2,
    partial_run_count: 0,
    month_to_date_usd: "4",
    monthly_cap_usd: null,
    ...extra,
  }) as CostByAgent;

it("puts the dearest agent first and keeps the money of a deleted one", () => {
  render(
    <AgentSpendCards
      rows={agentSpend([
        row("a", "1", { monthly_cap_usd: "10", partial_run_count: 1 }),
        row("b", "5"),
        row("gone", "3", { agent_name: null }),
      ])}
      period={PERIOD}
    />,
  );
  const cards = screen.getAllByRole("listitem");
  expect(cards.map((card) => /Agent b|Agent a/.exec(card.textContent)?.[0])).toEqual([
    "Agent b",
    undefined,
    "Agent a",
  ]);
  expect(screen.getByRole("link", { name: "Deleted agent" })).toBeVisible();
  expect(cards[2]).toHaveTextContent("$10.00");
  expect(cards[2]).toHaveTextContent("+");
});

it("says what the platform did under an agent's name apart from its own runs", () => {
  render(
    <AgentSpendCards
      rows={agentSpend([
        row("a", "1.25", {
          run_count: 41,
          background_usd: "0.25",
          background_run_count: 40,
          background_partial_run_count: 0,
        }),
        row("b", "0.10", {
          run_count: 3,
          background_usd: "0.10",
          background_run_count: 3,
          background_partial_run_count: 1,
          partial_run_count: 1,
        }),
        row("c", "0", { run_count: 0 }),
      ])}
      period={PERIOD}
      groupId="g-1"
    />,
  );
  const [own, platform, month] = screen.getAllByRole("listitem");
  expect(own).toHaveTextContent("1 run");
  expect(own).toHaveTextContent("$1.00");
  expect(own).toHaveTextContent("$0.25");
  expect(screen.getByRole("link", { name: "Agent a" })).toHaveAttribute(
    "href",
    "/runs?group=g-1&agent=a&delegated=hide&period=30d",
  );
  expect(platform).toHaveTextContent("+");
  expect(screen.getByRole("link", { name: "Agent b" })).toHaveAttribute(
    "href",
    expect.stringMatching(/^\/runs\?group=g-1&source=platform_work&agent=b&period=30d$/),
  );
  expect(month?.querySelector("a")).toBeNull();
});

it("draws no cards without spend", () => {
  render(<AgentSpendCards rows={[]} period={PERIOD} />);
  expect(screen.queryByRole("listitem")).toBeNull();
});

it.each([
  [1, 10, "bg-success"],
  [9, 10, "bg-warning"],
  [10, 10, "bg-destructive"],
  [0, 0, "bg-destructive"],
])("colours %d of %d by how near the cap is", (spent, cap, fill) => {
  const { container } = render(<CapMeter spent={spent} cap={cap} label="Spent" />);
  expect(container.querySelector(`.${fill}`)).not.toBeNull();
});

it("quotes a message on one line, opens it whole, and never one the reader may not see", async () => {
  const open = vi.fn();
  render(<RequestQuote text={"Hello,\n\n  Anna"} onOpen={open} />);
  await userEvent.click(screen.getByRole("button", { name: "Hello, Anna" }));
  expect(open).toHaveBeenCalledOnce();
  const approval = {
    tool_args: { to: "a@example.com", body: "Hello" },
    content_hidden: true,
  } as unknown as ToolApproval;
  expect(quoteOf(approval)).toBeNull();
  expect(quoteOf({ ...approval, content_hidden: false })).toBe("Hello");
});

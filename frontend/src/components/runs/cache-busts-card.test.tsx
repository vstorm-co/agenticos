import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { CacheByAgentModel } from "@/types/runs";
import { CacheBustsCard } from "./cache-busts-card";

vi.mock("@/components/agents/agent-avatar", () => ({ AgentAvatar: () => <span /> }));

const row = (overrides: Partial<CacheByAgentModel>): CacheByAgentModel => ({
  agent_id: "a-1",
  agent_slug: "clerk",
  agent_name: "Billing clerk",
  model_label: "claude-sonnet-4-5",
  busts: 4,
  expiries: 0,
  missed_tokens: 18000,
  run_count: 2,
  ...overrides,
});

describe("the prompt cache card", () => {
  it("lists each agent on each model with its busts, expiries and re-sent tokens", () => {
    render(
      <CacheBustsCard
        rows={[row({}), row({ model_label: null, busts: 0, expiries: 1, missed_tokens: 500 })]}
      />,
    );

    expect(screen.getByText("Prompt cache")).toBeInTheDocument();
    const [, first, second] = screen.getAllByRole("row");
    expect(within(first!).getByText("claude-sonnet-4-5")).toBeInTheDocument();
    expect(first).toHaveTextContent("Billing clerk");
    expect(first).toHaveTextContent("18,000");
    expect(within(second!).getByText("model not recorded")).toBeInTheDocument();
  });

  it.each([
    ["Busts", "Total5"],
    ["Expiries", "Total2"],
    ["Cached tokens missed", "Total18,500"],
  ])("sums the %s column from its menu", async (header, total) => {
    const user = userEvent.setup();
    render(
      <CacheBustsCard
        rows={[
          row({}),
          row({ agent_id: "a-2", agent_name: "Scout", busts: 1, expiries: 2, missed_tokens: 500 }),
        ]}
      />,
    );

    await user.click(screen.getByRole("button", { name: header }));

    expect(screen.getByRole("menu")).toHaveTextContent(total);
  });

  it("is not drawn while every cache held", () => {
    const { container } = render(<CacheBustsCard rows={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

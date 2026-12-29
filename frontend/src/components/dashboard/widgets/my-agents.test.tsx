import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import type { Period } from "@/lib/dashboard/period";
import { MyAgentsWidget } from "./my-agents";

const agents = [
  { id: "a-1", slug: "architect", name: "Architect", owner_user_id: "me", has_avatar: false },
  { id: "a-2", slug: "support", name: "Support", owner_user_id: "me", has_avatar: false },
];
const stats = vi.hoisted(() => ({ usage: null as unknown }));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: () => true }),
  useAgents: () => ({ agents, isLoading: false, error: null, refetch: vi.fn() }),
  useUsageStats: () => ({ usage: stats.usage, isLoading: false, error: null }),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true }),
}));
vi.mock("@/stores", () => ({
  useAuthStore: (pick: (state: { user: { id: string } }) => unknown) =>
    pick({ user: { id: "me" } }),
}));

const PERIOD: Period = { preset: "30d", from: "2026-09-14", to: "2026-10-13" };

function renderWidget() {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TooltipProvider>
        <MyAgentsWidget title="Your agents" period={PERIOD} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
}

describe("MyAgentsWidget", () => {
  it("opens a new chat with the agent on the row, not the last open chat", () => {
    render(
      <NextIntlClientProvider locale="en" messages={messages}>
        <TooltipProvider>
          <MyAgentsWidget title="Your agents" period={PERIOD} />
        </TooltipProvider>
      </NextIntlClientProvider>,
    );
    const links = screen.getAllByRole("link", { name: /chat with/i });
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/chat?with=a-1",
      "/chat?with=a-2",
    ]);
  });

  it("lists the most used first and tags only what was shared", () => {
    stats.usage = { by_agent: [{ agent_id: "a-2", runs: 9 }] };
    agents.push({
      id: "a-3",
      slug: "legal",
      name: "Legal",
      owner_user_id: "someone",
      has_avatar: false,
    });
    renderWidget();

    const names = screen
      .getAllByRole("link")
      .filter((link) => link.getAttribute("href")?.startsWith("/agents/"))
      .map((link) => link.textContent);
    expect(names).toEqual(["Support", "Architect", "Legal"]);
    expect(screen.queryByText("yours")).toBeNull();
    expect(screen.getAllByText(/shared/i)).toHaveLength(1);
    agents.pop();
    stats.usage = null;
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import type { Period } from "@/lib/dashboard/period";

import { VersionCompareWidget } from "./version-compare";

vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn() },
}));

const BUSY: Period = { preset: "7d", from: "2026-12-23", to: "2026-12-29" };
const QUIET: Period = { preset: "custom", from: "2025-01-01", to: "2025-01-07" };

const version = (number: number) => ({
  agent_version_id: `v-${number}`,
  version: number,
  runs: 2,
  completed_runs: 2,
  p95_ms: 900,
  avg_cost_usd: "0.01",
  like_count: 0,
  rating_count: 0,
});

it("is not marked as old once a period without runs has answered", async () => {
  vi.mocked(apiClient.get).mockImplementation(async (_path, options) => {
    const asked = new URLSearchParams(options?.params);
    if (asked.get("group_by") === "version") return { by_version: [version(1), version(2)] };
    return {
      by_agent: asked.get("from") === BUSY.from ? [{ agent_id: "a-1", name: "Refund desk" }] : [],
    };
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const card = (period: Period) => (
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <VersionCompareWidget title="Versions" period={period} />
      </TooltipProvider>
    </QueryClientProvider>
  );
  const { container, rerender } = render(card(BUSY));
  await screen.findByText("v2");

  rerender(card(QUIET));
  expect(container.querySelector("[aria-busy='true']")).not.toBeNull();

  expect(
    await screen.findByText(messages.dashboard.widgets["version-compare"].empty.title),
  ).toBeVisible();
  expect(container.querySelector("[aria-busy='true']")).toBeNull();
});

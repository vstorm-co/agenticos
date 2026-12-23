import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import type { Period } from "@/lib/dashboard/period";
import type { GitHubAttention, SkillGitHubStatus } from "@/types/skill-github";
import { GitHubSkillsWidget } from "./github-skills";

vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn() },
}));

const PERIOD: Period = { preset: "30d", from: "2026-11-24", to: "2026-12-23" };

function widget() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <GitHubSkillsWidget title="Skills from GitHub" hint="" period={PERIOD} seeAll="/skills" />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

function skill(name: string, status: Partial<SkillGitHubStatus>): GitHubAttention["items"][number] {
  return {
    id: name,
    name,
    github: {
      repository: "octo/skills",
      update_available: false,
      problem: null,
      auto_publish_paused: false,
      ...status,
    },
  };
}

function answer(items: GitHubAttention["items"], total = items.length) {
  vi.mocked(apiClient.get).mockResolvedValue({ items, total });
}

beforeEach(() => vi.clearAllMocks());

describe("GitHubSkillsWidget", () => {
  it("lists each skill with everything it waits for, and leads to it", async () => {
    answer([
      skill("gone", { problem: "skill_missing" }),
      skill("held", { auto_publish_paused: true, update_available: true }),
      skill("review", { update_available: true }),
    ]);
    widget();

    const rows = within(await screen.findByRole("list")).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([
      "goneGitHub check failed",
      "heldAutomatic publishing paused · Update to review",
      "reviewUpdate to review",
    ]);
    expect(screen.getByRole("link", { name: "review" })).toHaveAttribute("href", "/skills/review");
    expect(screen.getByRole("link", { name: "See all" })).toHaveAttribute("href", "/skills");
    // One light read, whatever is waiting: no skill is opened for this card.
    expect(vi.mocked(apiClient.get).mock.calls).toEqual([["/skills/github/attention"]]);
    expect(screen.queryByText(/more/)).not.toBeInTheDocument();
  });

  it("says how many more there are than it lists", async () => {
    answer([skill("review", { update_available: true })], 4);
    widget();

    expect(await screen.findByText("And 3 more, marked on the Skills page.")).toBeInTheDocument();
  });

  it("waits, and says when nothing needs a person", async () => {
    answer([]);
    widget();

    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(await screen.findByText("Nothing needs attention")).toBeInTheDocument();
  });

  it("says that it could not be read, and reads it again", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("boom"));
    widget();
    const retry = await screen.findByRole("button", { name: "Retry" });
    expect(screen.queryByText("Nothing needs attention")).not.toBeInTheDocument();
    answer([skill("review", { update_available: true })]);

    await userEvent.click(retry);

    expect(await screen.findByRole("link", { name: "review" })).toBeInTheDocument();
  });
});

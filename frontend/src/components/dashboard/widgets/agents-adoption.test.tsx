import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import { AgentsAdoptionWidget } from "./agents-adoption";
import type { Period } from "@/lib/dashboard/period";

/**
 * Which agents carry the traffic, and whether you can tell them apart.
 *
 * The face is the point of the row: the label column is 144px wide, so
 * "E2E Journey msq2wtqe" truncates and the avatar is what distinguishes two
 * rows whose visible text is identical. It was drawn in a 16px circle with its
 * initials set at 8px, which is a smudge - and two-initial names are exactly
 * the ones the truncation hits.
 */

const useUsageStatsMock = vi.fn();
const useAgentsMock = vi.fn();
vi.mock("@/hooks", () => ({
  useUsageStats: (...args: unknown[]) => useUsageStatsMock(...args),
  useAgents: (...args: unknown[]) => useAgentsMock(...args),
}));

const summary = {
  read: true,
  items: [] as { resource_type: string; count: number }[],
};
vi.mock("@/hooks/use-housekeeping-findings", () => ({
  useHousekeepingSummary: () => ({ data: summary.read ? summary : undefined }),
}));

const PERIOD: Period = { preset: "30d", from: "2026-07-19", to: "2026-08-18" };

function renderWidget(dense = false) {
  useUsageStatsMock.mockReturnValue({
    usage: {
      total_runs: 141,
      by_agent: [
        { agent_id: "a-1", name: "jarvis", runs: 139 },
        { agent_id: "a-2", name: "E2E Journey msq2wtqe", runs: 2 },
      ],
    },
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  });
  useAgentsMock.mockReturnValue({
    agents: [
      { id: "a-1", slug: "jarvis", name: "jarvis", status: "published", has_avatar: false },
      {
        id: "a-2",
        slug: "e2e-journey-msq2wtqe",
        name: "E2E Journey msq2wtqe",
        status: "published",
        has_avatar: false,
      },
    ],
  });
  if (dense) {
    const ranked = ["AgenticOS", "Haiku", "Sonnet", "Glossary radar", "Opus"];
    useUsageStatsMock.mockReturnValue({
      usage: {
        total_runs: 331,
        by_agent: ranked.map((name, index) => ({
          agent_id: `a-${index}`,
          name,
          runs: 104 - index * 15,
        })),
      },
      isLoading: false,
      error: null,
    });
    useAgentsMock.mockReturnValue({
      agents: ranked.map((name, index) => ({
        id: `a-${index}`,
        slug: name,
        name,
        status: "published",
        has_avatar: false,
      })),
    });
  }
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TooltipProvider>
        <AgentsAdoptionWidget title="Agents: adopted and forgotten" hint="" period={PERIOD} />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  useUsageStatsMock.mockReset();
  useAgentsMock.mockReset();
  summary.read = true;
  summary.items = [];
});

describe("the agent adoption widget", () => {
  it("keeps all five ranked agents in the card", () => {
    renderWidget(true);
    for (const name of ["AgenticOS", "Haiku", "Sonnet", "Glossary radar", "Opus"]) {
      expect(screen.getByRole("link", { name })).toBeInTheDocument();
    }
  });

  it("links the agents housekeeping found forgotten to their review on the agents page", () => {
    summary.items = [
      { resource_type: "agent", count: 2 },
      { resource_type: "routine", count: 5 },
    ];
    renderWidget();

    expect(screen.getByRole("link", { name: "2 agents to review" })).toHaveAttribute(
      "href",
      "/agents?show=review",
    );
  });

  it("says nothing about review while no agent waits for one, or before that is known", () => {
    summary.items = [{ resource_type: "routine", count: 5 }];
    const { unmount } = renderWidget();
    expect(screen.queryByRole("link", { name: /to review/ })).toBeNull();
    unmount();

    summary.read = false;
    renderWidget();
    expect(screen.queryByRole("link", { name: /to review/ })).toBeNull();
  });

  it("draws each agent's face at the size the run table draws it", () => {
    // jsdom loads no image, so Radix stays in its fallback state - the generated
    // face, which is what an organization that uploaded nothing actually sees.
    // 20px box, set on the avatar root two levels above the picture itself.
    const { container } = renderWidget();
    const face = container.querySelector("svg.h-full")!;

    expect(face.parentElement?.parentElement).toHaveClass("h-5", "w-5", "text-[11px]");
  });

  it("gives two agents two faces, where their labels both truncate", () => {
    const { container } = renderWidget();

    const faces = [...container.querySelectorAll("g.mo-root")].map((face) => face.innerHTML);

    expect(faces).toHaveLength(2);
    expect(faces[0]).not.toBe(faces[1]);
  });
});

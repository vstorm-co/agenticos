import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { TooltipProvider } from "@/components/ui";
import { AgentsAdoptionWidget } from "./agents-adoption";
import type { Period } from "@/lib/dashboard/period";
import type { UsageStats } from "@/types/stats";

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

const PERIOD: Period = { preset: "30d", from: "2026-07-19", to: "2026-08-18" };

function renderWidget(
  dense = false,
  counted: Partial<UsageStats> = {},
  options?: { groupId: string },
) {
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
        avatar_color: 4,
      },
    ],
  });
  if (dense) {
    const ranked = ["AgenticOS", "Haiku", "Sonnet", "Glossary radar", "Opus"];
    const idle = [
      "Antoni Ghostwriter",
      "Client analysis",
      "Buying journey verifier",
      "vincent_v2",
      "oss-dashboard",
    ];
    useUsageStatsMock.mockReturnValue({
      usage: {
        total_runs: 331,
        by_agent: ranked.map((name, index) => ({
          agent_id: `a-${index}`,
          name,
          runs: 104 - index * 15,
        })),
        ...counted,
      },
      isLoading: false,
      error: null,
    });
    useAgentsMock.mockReturnValue({
      agents: [...ranked, ...idle].map((name, index) => ({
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
        <AgentsAdoptionWidget
          title="Agents: adopted and forgotten"
          hint=""
          period={PERIOD}
          options={options}
        />
      </TooltipProvider>
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  useUsageStatsMock.mockReset();
  useAgentsMock.mockReset();
});

describe("the agent adoption widget", () => {
  it("says on a group's card that the idle agents are idle in that group", () => {
    const { unmount } = renderWidget(true, {}, { groupId: "group-1" });
    expect(screen.getByText(/^Published but idle in this group this period:/)).toBeVisible();

    unmount();
    renderWidget(true);
    expect(screen.getByText(/^Published but idle this period:/)).toBeVisible();
  });

  it("keeps all five ranked agents and all five idle agents in the card", () => {
    renderWidget(true);
    for (const name of ["AgenticOS", "Haiku", "Sonnet", "Glossary radar", "Opus"]) {
      expect(screen.getByRole("link", { name })).toBeInTheDocument();
    }
    for (const name of [
      "Antoni Ghostwriter",
      "Client analysis",
      "Buying journey verifier",
      "vincent_v2",
      "oss-dashboard",
    ]) {
      expect(screen.getByText(name, { exact: true })).toBeInTheDocument();
    }
    expect(screen.getByText(/Published but idle this period:/)).toBeInTheDocument();
  });

  it("calls no agent idle that is on duty for somebody's watch", () => {
    renderWidget(true, { agents_on_duty: ["a-5", "a-0"] });

    expect(screen.queryByText("Antoni Ghostwriter")).toBeNull();
    expect(screen.getByText("Client analysis")).toBeInTheDocument();
  });

  it("draws each agent's face at the size the run table draws it", () => {
    // jsdom loads no image, so Radix stays in its fallback state - the generated
    // face, which is what an organization that uploaded nothing actually sees.
    // 20px box, set on the avatar root two levels above the picture itself.
    const { container } = renderWidget();
    const face = container.querySelector("svg.h-full")!;

    expect(face.parentElement?.parentElement).toHaveClass("h-5", "w-5", "text-[11px]");
  });

  it("draws an agent in the colour chosen for it", () => {
    const { container } = renderWidget();

    expect(container.querySelector('[data-agent-avatar="a-2"] g.mo-root path')).toHaveStyle({
      fill: "var(--avatar-4)",
    });
  });

  it("gives two agents two faces, where their labels both truncate", () => {
    const { container } = renderWidget();

    const faces = [...container.querySelectorAll("g.mo-root")].map((face) => face.innerHTML);

    expect(faces).toHaveLength(2);
    expect(faces[0]).not.toBe(faces[1]);
  });
});

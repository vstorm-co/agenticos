import { fireEvent, render, renderHook, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AgentReview, useAgentFinding } from "./agent-review";
import type { FindingAction } from "@/components/housekeeping";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";

const housekeeping = vi.hoisted(() => ({
  findings: [] as HousekeepingFinding[],
  asked: [] as (readonly string[])[],
}));

vi.mock("@/hooks/use-housekeeping-findings", () => ({
  useHousekeepingFindings: (types: readonly string[]) => {
    housekeeping.asked.push(types);
    return { findings: types.length ? housekeeping.findings : [] };
  },
}));

vi.mock("@/components/housekeeping", () => ({
  UsageCard: ({ review }: { review: { actions: FindingAction[] } }) => (
    <ul>
      {review.actions.map((action) => (
        <li key={action.key}>
          <button type="button" onClick={action.onSelect}>
            {action.label}
          </button>
        </li>
      ))}
    </ul>
  ),
}));

const AGENT = {
  id: "a-1",
  status: "published" as const,
  current_version_id: "v-1",
  owner_user_id: "u-1",
};

function finding(overrides: Partial<HousekeepingFinding> = {}): HousekeepingFinding {
  return {
    id: "f-1",
    resource_type: "agent",
    resource_id: "a-1",
    resource_name: "Support",
    rule: "agent_unused",
    reason_key: "no_real_run",
    params: {},
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-01T00:00:00Z",
    snoozed_until: null,
    ...overrides,
  };
}

beforeEach(() => {
  housekeeping.findings = [];
  housekeeping.asked = [];
  useAuthStore.setState({ user: { id: "u-1" } as User });
});

describe("useAgentFinding", () => {
  it("finds the agent's own suggestion", () => {
    const unused = finding();
    housekeeping.findings = [finding({ id: "f-0", resource_id: "a-2" }), unused];

    const { result } = renderHook(() => useAgentFinding(AGENT, true));

    expect(result.current).toBe(unused);
  });

  it("leaves a cheaper model to its own notice", () => {
    housekeeping.findings = [finding({ rule: "agent_expensive_model" })];

    expect(renderHook(() => useAgentFinding(AGENT, true)).result.current).toBeUndefined();
  });

  it("drops a suggestion the agent no longer fits", () => {
    housekeeping.findings = [finding({ rule: "agent_unpublished", reason_key: "never_published" })];

    expect(renderHook(() => useAgentFinding(AGENT, true)).result.current).toBeUndefined();
  });

  it("asks for nothing for a reader who may not edit the agent", () => {
    housekeeping.findings = [finding()];

    expect(renderHook(() => useAgentFinding(AGENT, false)).result.current).toBeUndefined();
    expect(housekeeping.asked.every((types) => types.length === 0)).toBe(true);
  });

  it("answers nothing before the agent has loaded", () => {
    housekeeping.findings = [finding()];

    expect(renderHook(() => useAgentFinding(undefined, true)).result.current).toBeUndefined();
  });
});

describe("AgentReview", () => {
  function mount(review: HousekeepingFinding, onRemove = vi.fn()) {
    render(
      <AgentReview
        agent={{ ...AGENT, current_version_id: null }}
        finding={review}
        onArchive={vi.fn()}
        onDelete={vi.fn()}
        onRemove={onRemove}
      />,
    );
  }

  it("offers to archive an agent nobody uses", () => {
    mount(finding());

    expect(screen.getByRole("listitem")).toHaveTextContent("Archive");
  });

  it("offers its owner to delete a draft never published", () => {
    mount(finding({ rule: "agent_unpublished", reason_key: "never_published" }));

    expect(screen.getByRole("listitem")).toHaveTextContent("Delete…");
  });

  it("offers somebody else only to archive a draft never published", () => {
    useAuthStore.setState({ user: { id: "u-2" } as User });
    mount(finding({ rule: "agent_unpublished", reason_key: "never_published" }));

    expect(screen.getByRole("listitem")).toHaveTextContent("Archive");
  });

  it("offers to delete an agent archived for long", () => {
    mount(finding({ rule: "archived_long", reason_key: "archived_long" }));

    expect(screen.getByRole("listitem")).toHaveTextContent("Delete…");
  });

  it("offers to take each archived item out of an agent that uses them", () => {
    const onRemove = vi.fn();
    mount(
      finding({
        rule: "agent_archived_bindings",
        reason_key: "archived_bindings",
        params: {
          bindings: [
            { type: "skill", id: "s-1", name: "Refunds" },
            { type: "mcp_connection", id: "c-1", name: "Linear" },
          ],
        },
      }),
      onRemove,
    );

    expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      "Remove Refunds from the agent",
      "Remove Linear from the agent",
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Remove Linear from the agent" }));
    expect(onRemove).toHaveBeenCalledWith({ type: "mcp_connection", id: "c-1", name: "Linear" });
  });
});

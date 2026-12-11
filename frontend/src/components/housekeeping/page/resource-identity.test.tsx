import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { HousekeepingFinding, HousekeepingIdentity } from "@/lib/housekeeping-api";
import { useResourceIdentity, type MarkSize } from "./resource-identity";

const state = vi.hoisted(() => ({
  agents: [] as { id: string; slug: string; has_avatar?: boolean; avatar_color?: number }[],
  mayList: true,
  enabled: [] as boolean[],
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => state.mayList }),
}));
vi.mock("@/hooks/use-agents", () => ({
  useAgents: ({ enabled }: { enabled: boolean }) => {
    state.enabled.push(enabled);
    return { agents: enabled ? state.agents : [] };
  },
}));

function finding(
  resourceType: HousekeepingFinding["resource_type"],
  identity: HousekeepingIdentity | null,
): HousekeepingFinding {
  return {
    id: "f",
    resource_type: resourceType,
    resource_id: "r1",
    resource_name: "Name",
    rule: "rule",
    reason_key: "reason",
    params: {},
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-12T00:00:00Z",
    snoozed_until: null,
    identity,
  };
}

function Probe({ of, size }: { of: HousekeepingFinding; size?: MarkSize }) {
  const { mark, tag } = useResourceIdentity(of, size && { size });
  return (
    <div>
      {mark}
      <output>{tag}</output>
    </div>
  );
}

function identify(of: HousekeepingFinding) {
  const { container } = render(<Probe of={of} />);
  return {
    tag: container.querySelector("output")!.textContent,
    ownMark: container.querySelector("[data-type-mark]") === null,
  };
}

describe("how a resource looks on the Housekeeping page", () => {
  it("stacks each of a knowledge base's connectors once, three at most", () => {
    const { container } = render(
      <Probe
        of={finding("knowledge_base", {
          source_types: ["gdrive", "web", "gdrive", "s3", "notion"],
        })}
      />,
    );
    expect(container.querySelectorAll(".ring-card")).toHaveLength(3);
  });

  it.each([
    ["watch", { cadence_minutes: 60, active: true }, "Every hour"],
    ["watch", { cadence_minutes: 1440, active: false }, "Paused"],
    ["watch", {}, ""],
    ["routine", { schedule_kind: "cron", cron_expression: "0 8 * * *" }, "Daily at 08:00 (UTC)"],
    [
      "routine",
      { schedule_kind: "cron", cron_expression: "0 8 * * *", time_zone: "Europe/Warsaw" },
      "Daily at 08:00 (Europe/Warsaw)",
    ],
    ["routine", {}, ""],
    ["api_key", { prefix: "sk-abc" }, "sk-abc"],
    ["api_key", null, ""],
  ] as const)("tags a %s by what it does", (type, identity, tag) => {
    expect(identify(finding(type, identity as HousekeepingIdentity | null)).tag).toBe(tag);
  });

  it.each([
    ["agent", { slug: "writer", has_avatar: true, avatar_color: 3 }],
    ["agent", { slug: "plain" }],
    ["channel_bot", { platform: "slack" }],
    ["model_profile", { provider: "anthropic" }],
    ["mcp_connection", { server_url: "https://mcp.example.com", icon: null }],
    ["mcp_connection", null],
    ["knowledge_base", { source_types: ["gdrive", "web", "gdrive", "s3", "notion"] }],
    ["workflow", { icon: "compass" }],
  ] as const)("draws a %s in its own mark", (type, identity) => {
    expect(identify(finding(type, identity as HousekeepingIdentity | null)).ownMark).toBe(true);
  });

  it.each([
    ["agent", {}],
    ["channel_bot", {}],
    ["model_profile", null],
    ["knowledge_base", { source_types: [] }],
    ["workflow", null],
    ["knowledge_base", {}],
    ["workflow", { icon: "not-an-icon" }],
    ["eval_suite", {}],
  ] as const)("draws a %s without its own picture in its type's icon", (type, identity) => {
    expect(identify(finding(type, identity as HousekeepingIdentity | null)).ownMark).toBe(false);
  });

  it.each([
    ["sm", "size-[22px]"],
    ["md", "size-6"],
    ["lg", "size-10"],
  ] as const)("draws a type's tile at %s", (size, box) => {
    const { container } = render(<Probe of={finding("eval_suite", {})} size={size} />);
    expect(container.querySelector("[data-type-mark]")).toHaveClass(box);
  });

  it.each([
    ["routine", "teal"],
    ["watch", "teal"],
    ["workflow", "indigo"],
    ["skill_fork", "violet"],
    ["api_key", "amber"],
    ["model_profile", "rose"],
  ] as const)("tints a %s's tile heading a card", (type, tone) => {
    const { container } = render(<Probe of={finding(type, null)} size="lg" />);
    expect(container.querySelector("[aria-hidden][data-tone]")).toHaveAttribute("data-tone", tone);
  });

  it("tints a workflow's own icon heading a card", () => {
    const { container } = render(<Probe of={finding("workflow", { icon: "compass" })} size="lg" />);
    expect(container.querySelector("[data-tone]")).toHaveAttribute("data-tone", "indigo");
  });

  it("derives the corner face's colour when the agent chose none", () => {
    state.agents = [{ id: "agent-2", slug: "plain" }];
    const { container } = render(
      <Probe of={{ ...finding("routine", {}), parent_id: "agent-2" }} size="lg" />,
    );
    expect(container.querySelector('[data-agent-avatar="agent-2"]')).not.toBeNull();
  });

  it("keeps the vault and a row's tiles neutral", () => {
    const vault = render(<Probe of={finding("secret", null)} size="lg" />);
    expect(vault.container.querySelector("[data-tone]")).toBeNull();
    const row = render(<Probe of={finding("routine", null)} />);
    expect(row.container.querySelector("[data-tone]")).toBeNull();
  });

  it("wears the face of the agent a routine runs as, heading a card", () => {
    state.agents = [{ id: "agent-1", slug: "support", avatar_color: 2 }];
    const routine = { ...finding("routine", {}), parent_id: "agent-1" };
    const card = render(<Probe of={routine} size="lg" />);
    expect(card.container.querySelector('[data-agent-avatar="agent-1"]')).not.toBeNull();
    const row = render(<Probe of={routine} />);
    expect(row.container.querySelector("[data-agent-avatar]")).toBeNull();
  });

  it("wears the face of the agent a watch runs as, and none for a watch without one", () => {
    state.agents = [{ id: "agent-1", slug: "support" }];
    const watch = render(
      <Probe of={{ ...finding("watch", {}), parent_id: "agent-1" }} size="lg" />,
    );
    expect(watch.container.querySelector('[data-agent-avatar="agent-1"]')).not.toBeNull();
    const alone = render(<Probe of={{ ...finding("watch", {}), parent_id: null }} size="lg" />);
    expect(alone.container.querySelector("[data-agent-avatar]")).toBeNull();
  });

  it("draws the tile alone when the agent is not in the list or may not be listed", () => {
    state.agents = [{ id: "agent-1", slug: "support" }];
    const gone = render(<Probe of={{ ...finding("routine", {}), parent_id: "other" }} size="lg" />);
    expect(gone.container.querySelector("[data-agent-avatar]")).toBeNull();
    state.mayList = false;
    state.enabled = [];
    const hidden = render(
      <Probe of={{ ...finding("routine", {}), parent_id: "agent-1" }} size="lg" />,
    );
    expect(hidden.container.querySelector("[data-agent-avatar]")).toBeNull();
    expect(state.enabled).toEqual([false]);
    state.mayList = true;
  });

  it("stacks a knowledge base's connectors as card tiles", () => {
    const { container } = render(
      <Probe of={finding("knowledge_base", { source_types: ["web"] })} size="lg" />,
    );
    expect(container.querySelector(".ring-card")).toHaveClass("size-10");
  });
});

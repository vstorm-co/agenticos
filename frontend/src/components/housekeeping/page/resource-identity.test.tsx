import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { HousekeepingFinding, HousekeepingIdentity } from "@/lib/housekeeping-api";
import { useResourceIdentity } from "./resource-identity";

function finding(
  resourceType: HousekeepingFinding["resource_type"],
  identity: HousekeepingIdentity,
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

function Probe({ of }: { of: HousekeepingFinding }) {
  const { mark, tag } = useResourceIdentity(of);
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
  it.each([
    ["watch", { cadence_minutes: 60, paused: false }, "Every hour"],
    ["watch", { cadence_minutes: 1440, paused: true }, "Paused"],
    ["watch", {}, ""],
    ["routine", { schedule_kind: "cron", cron_expression: "0 8 * * *" }, "Daily at 08:00 (UTC)"],
    [
      "routine",
      { schedule_kind: "cron", cron_expression: "0 8 * * *", time_zone: "Europe/Warsaw" },
      "Daily at 08:00 (Europe/Warsaw)",
    ],
    ["routine", {}, ""],
    ["api_key", { key_prefix: "sk-abc" }, "sk-abc"],
    ["api_key", {}, ""],
  ] as const)("tags a %s by what it does", (type, identity, tag) => {
    expect(identify(finding(type, identity as HousekeepingIdentity)).tag).toBe(tag);
  });

  it.each([
    ["agent", { agent_slug: "writer", has_avatar: true, color_slot: 3 }],
    ["channel_bot", { platform: "slack" }],
    ["model_profile", { provider: "anthropic" }],
    ["mcp_connection", { mcp_url: "https://mcp.example.com", mcp_icon: null }],
    ["mcp_connection", { mcp_icon: "github", mcp_category: "developer" }],
    ["mcp_connection", {}],
    ["knowledge_base", { source_type: "gdrive" }],
  ] as const)("draws a %s in its own mark", (type, identity) => {
    expect(identify(finding(type, identity as HousekeepingIdentity)).ownMark).toBe(true);
  });

  it.each([
    ["agent", {}],
    ["channel_bot", {}],
    ["model_profile", {}],
    ["knowledge_base", { source_type: null }],
    ["workflow", {}],
    ["eval_suite", {}],
  ] as const)("draws a %s without its own picture in its type's icon", (type, identity) => {
    expect(identify(finding(type, identity as HousekeepingIdentity)).ownMark).toBe(false);
  });
});

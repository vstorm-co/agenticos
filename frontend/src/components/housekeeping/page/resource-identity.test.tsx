import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { HousekeepingFinding, HousekeepingIdentity } from "@/lib/housekeeping-api";
import { useResourceIdentity } from "./resource-identity";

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
});

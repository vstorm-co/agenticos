import { describe, expect, it } from "vitest";

import type { HousekeepingFinding, HousekeepingResourceType } from "@/lib/housekeeping-api";
import { TYPES, resourceHref, typeHref } from "./housekeeping-links";

function finding(
  resource_type: HousekeepingResourceType,
  params: HousekeepingFinding["params"] = {},
): HousekeepingFinding {
  return {
    id: "f",
    resource_type,
    resource_id: "r1",
    resource_name: "Resource",
    rule: "rule",
    reason_key: "unused",
    params,
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-01T00:00:00Z",
    snoozed_until: null,
  };
}

/** A path's page: `/agents/r1?focus=model` is on `/agents`. */
function page(href: string): string {
  return `/${new URL(href, "https://console.test").pathname.split("/")[1]}`;
}

describe("where a Review all row leads", () => {
  it.each(TYPES)("opens a %s on the page whose To review lists it", (type) => {
    const href = resourceHref(
      finding(type, { skill_id: "s1", server_key: "wiki", agent_id: "a1" }),
      "org1",
    );

    // A suite is reviewed on its agent's Evals tab, which lists the agent's suites, and a
    // member is listed for review on Housekeeping but opens on the Members tab.
    const expected = { eval_suite: "/agents", member: "/orgs" }[type as string];
    expect(page(href)).toBe(expected ?? page(typeHref(type, "org1")));
    expect(href).not.toContain("undefined");
  });

  it.each(["mcp_connection", "eval_suite"] as const)(
    "falls back to the To review list when a %s row names no resource page",
    (type) => {
      expect(resourceHref(finding(type), "org1")).toBe(typeHref(type, "org1"));
    },
  );

  it("leads a model to its organization's AI & services tab", () => {
    expect(resourceHref(finding("model_profile"), "org1")).toBe("/orgs/org1/members?tab=assistant");
    expect(typeHref("model_profile", "org1")).toBe("/orgs/org1/members?tab=assistant");
  });

  it("lists members for review on Housekeeping and opens one on the Members tab", () => {
    expect(typeHref("member", "org1")).toBe("/housekeeping?type=member");
    expect(resourceHref(finding("member"), "org1")).toBe("/orgs/org1/members");
    expect(resourceHref(finding("member"), null)).toBe("/orgs");
  });

  it("leads a model to the organizations list before one is chosen", () => {
    expect(typeHref("model_profile", null)).toBe("/orgs");
  });
});

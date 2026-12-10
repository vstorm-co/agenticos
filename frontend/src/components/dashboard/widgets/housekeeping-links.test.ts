import { describe, expect, it } from "vitest";

import type { HousekeepingFinding, HousekeepingResourceType } from "@/lib/housekeeping-api";
import { TYPES, TYPE_HREF, resourceHref } from "./housekeeping-links";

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
    );

    // A suite is reviewed on its agent's Evals tab, which lists the agent's suites.
    expect(page(href)).toBe(type === "eval_suite" ? "/agents" : page(TYPE_HREF[type]));
    expect(href).not.toContain("undefined");
  });

  it.each(["mcp_connection", "eval_suite"] as const)(
    "falls back to the To review list when a %s row names no resource page",
    (type) => {
      expect(resourceHref(finding(type))).toBe(TYPE_HREF[type]);
    },
  );
});

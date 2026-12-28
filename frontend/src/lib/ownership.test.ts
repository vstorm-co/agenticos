import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { ROLE_CATALOG } from "@/test-utils/role-catalog";
import type { OrganizationMember } from "@/types";
import type { RoleCatalog } from "@/types/permissions";
import { isShareableOwnedKind, keepsPreviousOwner, recipients, transferOwner } from "./ownership";

vi.mock("@/lib/api-client", () => ({ apiClient: { put: vi.fn() } }));

function member(userId: string, role: string): OrganizationMember {
  return { user_id: userId, role, email: `${userId}@example.com` } as OrganizationMember;
}

const CATALOG: RoleCatalog = {
  ...ROLE_CATALOG,
  roles: [
    {
      name: "admin",
      permissions: [
        { permission: "agents:edit", scope: "all" },
        { permission: "agents:run", scope: "all" },
      ],
    },
    {
      name: "member",
      permissions: [
        { permission: "agents:edit", scope: "own" },
        { permission: "agents:run", scope: "shared" },
      ],
    },
    { name: "operator", permissions: [{ permission: "agents:run", scope: "all" }] },
    { name: "viewer", permissions: [{ permission: "agents:view", scope: "shared" }] },
  ],
};

beforeEach(() => vi.clearAllMocks());

describe("transferOwner", () => {
  it("sends a shareable kind to its own owner route, with the keep choice", async () => {
    await transferOwner({ kind: "collection", id: "kb1" }, "u2", false);
    expect(apiClient.put).toHaveBeenCalledWith("/kb/kb1/owner", {
      user_id: "u2",
      keep_previous_owner: false,
    });
  });

  it("sends a routine and a suite under their agent, with no keep choice", async () => {
    await transferOwner({ kind: "routine", agentId: "a1", id: "t1" }, "u2", true);
    await transferOwner({ kind: "eval_suite", agentId: "a1", id: "s1" }, "u2", true);
    expect(apiClient.put).toHaveBeenNthCalledWith(1, "/agents/a1/triggers/t1/owner", {
      user_id: "u2",
    });
    expect(apiClient.put).toHaveBeenNthCalledWith(2, "/agents/a1/eval-suites/s1/owner", {
      user_id: "u2",
    });
  });
});

describe("recipients", () => {
  const members = [
    member("owner", "member"),
    member("admin", "admin"),
    member("member", "member"),
    member("operator", "operator"),
    member("viewer", "viewer"),
    member("custom", "auditor"),
  ];
  const ids = (list: OrganizationMember[]) => list.map((entry) => entry.user_id);

  it("offers only roles that can hold the kind, never its owner or an excluded member", () => {
    expect(
      ids(recipients(members, "agent", { ownerId: "owner", catalog: CATALOG, exclude: ["admin"] })),
    ).toEqual(["member", "custom"]);
  });

  it("lets a routine go to anyone whose role can run its agent", () => {
    expect(ids(recipients(members, "routine", { ownerId: "owner", catalog: CATALOG }))).toEqual([
      "admin",
      "member",
      "operator",
      "custom",
    ]);
  });

  it("offers every member but the owner until the catalog is in", () => {
    expect(ids(recipients(members, "skill", { ownerId: null, catalog: undefined }))).toHaveLength(
      6,
    );
  });
});

it("names the kinds the sharing routes hand over, and those that keep a previous owner", () => {
  expect(isShareableOwnedKind("dataset")).toBe(true);
  expect(isShareableOwnedKind("secret")).toBe(false);
  expect(keepsPreviousOwner("workflow")).toBe(true);
  expect(keepsPreviousOwner("routine")).toBe(false);
  expect(keepsPreviousOwner("eval_suite")).toBe(false);
});

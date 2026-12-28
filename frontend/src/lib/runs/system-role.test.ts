import { describe, expect, it } from "vitest";

import { systemRoleKey } from "./system-role";

describe("systemRoleKey", () => {
  it("names each role the platform takes under an ordinary agent", () => {
    expect(systemRoleKey("channel_decision")).toBe("systemRoleChannelDecision");
    expect(systemRoleKey("daily_briefing")).toBe("systemRoleBriefing");
    expect(systemRoleKey("memory_maintenance")).toBe("systemRoleMaintenance");
  });

  it("has nothing to call a run with no role, or with one it does not know", () => {
    expect(systemRoleKey(null)).toBeNull();
    expect(systemRoleKey(undefined)).toBeNull();
    expect(systemRoleKey("a_role_from_a_newer_server")).toBeNull();
  });
});

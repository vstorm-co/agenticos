import { describe, expect, it } from "vitest";

import type { ToolCall } from "@/types";
import { sharedResources } from "./shared-resources";

const AGENT = "10000000-0000-4000-8000-000000000001";

function call(name: string, args: Record<string, unknown>, more: Partial<ToolCall> = {}): ToolCall {
  return { id: name, name, args, status: "completed", result: "{}", ...more };
}

describe("resources a turn shared", () => {
  it("gathers everyone one resource was shared with", () => {
    expect(
      sharedResources([
        call("agenticos_share_resource", { kind: "agents", resource_id: AGENT, user_id: "u1" }),
        call("agenticos_share_resource", { kind: "agents", resource_id: AGENT, group_id: "g1" }),
        call("agenticos_share_resource", { kind: "agents", resource_id: AGENT, user_id: "u1" }),
      ]),
    ).toEqual([{ type: "agent", id: AGENT, subjects: ["u1", "g1"] }]);
  });

  it("names no newcomer when access was taken away or widened", () => {
    expect(
      sharedResources([
        call("agenticos_unshare_resource", { kind: "kb", resource_id: AGENT, user_id: "u1" }),
        call("agenticos_set_resource_visibility", { kind: "apps", resource_id: AGENT }),
      ]),
    ).toEqual([
      { type: "collection", id: AGENT, subjects: [] },
      { type: "artifact", id: AGENT, subjects: [] },
    ]);
  });

  it("ignores refusals, unfinished calls, unknown kinds and other servers", () => {
    const args = { kind: "agents", resource_id: AGENT, user_id: "u1" };
    expect(
      sharedResources([
        call("agenticos_share_resource", args, { result: '{"error": {"code": "FORBIDDEN"}}' }),
        call("agenticos_share_resource", args, { result: { error: { code: "FORBIDDEN" } } }),
        call("agenticos_share_resource", args, { status: "running" }),
        call("agenticos_share_resource", { ...args, kind: "secrets" }),
        call("agenticos_share_resource", { kind: "agents" }),
        call("drive_share_resource", args),
      ]),
    ).toEqual([]);
  });
});

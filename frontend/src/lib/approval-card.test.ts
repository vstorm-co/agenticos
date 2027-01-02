import { describe, expect, it } from "vitest";

import type { ActionRequest } from "@/types";

import { approvalKind, isSmallApproval } from "./approval-card";

function call(tool: string, over: Partial<ActionRequest> = {}): ActionRequest {
  return { id: tool, tool_call_id: tool, tool_name: tool, args: {}, platform_call: true, ...over };
}
const invite = (email: string, over: Partial<ActionRequest> = {}) =>
  call("agenticos_invite_member", { args: { email }, ...over });

describe("approvalKind", () => {
  it("is the one kind every waiting call shares", () => {
    expect(approvalKind([invite("a@x.test"), invite("b@x.test")])).toBe("invite");
    expect(
      approvalKind([
        invite("a@x.test"),
        call("agenticos_publish_agent", { args: { agent_id: "a" } }),
      ]),
    ).toBeNull();
    expect(approvalKind([])).toBeNull();
  });

  it("never lends the platform's words to a tool that only took its name", () => {
    expect(approvalKind([invite("a@x.test", { platform_call: false })])).toBeNull();
    expect(approvalKind([invite("a@x.test", { platform_call: undefined })])).toBeNull();
  });

  it("keeps the general card for a call whose content is withheld", () => {
    expect(approvalKind([call("agenticos_invite_member", { content_hidden: true })])).toBeNull();
  });

  it("promises nothing about an app, whose owner may first have to agree", () => {
    const share = (kind: string) =>
      call("agenticos_share_resource", { args: { kind, resource_id: "r" } });
    expect(approvalKind([share("tables")])).toBe("share");
    expect(approvalKind([share("apps")])).toBeNull();
  });
});

describe("isSmallApproval", () => {
  const update = (over: Partial<ActionRequest> = {}) =>
    call("agenticos_update_virtual_table_record", over);

  it("is one platform write a person can take back", () => {
    expect(isSmallApproval([update()])).toBe(true);
    expect(isSmallApproval([update(), update()])).toBe(false);
    expect(isSmallApproval([call("agenticos_delete_virtual_table_record")])).toBe(false);
    expect(isSmallApproval([call("gmail_send")])).toBe(false);
  });

  it("keeps the whole card for a write that always asks, or asks for a delegate", () => {
    // A task write that may start an agent's work is marked `always_asks`.
    expect(isSmallApproval([call("agenticos_create_task", { always_asks: true })])).toBe(false);
    expect(isSmallApproval([update({ subagent_name: "Scout" })])).toBe(false);
    expect(isSmallApproval([update({ platform_call: false })])).toBe(false);
  });
});

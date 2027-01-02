import { describe, expect, it } from "vitest";

import { stackNews } from "./notification-stacks";
import type { Notification } from "./notifications-api";

function news(id: string, event_type: string, agent?: string): Notification {
  return {
    id,
    event_type,
    summary: id,
    context_url: null,
    read_at: null,
    created_at: "2026-12-30T10:00:00Z",
    agent: agent ? { id: agent, name: agent } : null,
  } as Notification;
}

describe("stackNews", () => {
  it("stacks neighbours of one kind about one agent under the newest", () => {
    const [stack, ...rest] = stackNews([
      news("3", "run_completed", "a"),
      news("2", "run_completed", "a"),
    ]);
    expect(rest).toEqual([]);
    expect(stack?.item.id).toBe("3");
    expect(stack?.all.map((item) => item.id)).toEqual(["3", "2"]);
  });

  it("keeps another agent, another kind and a later return apart", () => {
    const stacks = stackNews([
      news("4", "run_completed", "a"),
      news("3", "run_completed", "b"),
      news("2", "mentioned"),
      news("1", "run_completed", "b"),
    ]);
    expect(stacks.map((each) => each.all.length)).toEqual([1, 1, 1, 1]);
  });
});

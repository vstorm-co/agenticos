import { describe, expect, it } from "vitest";

import {
  LEGACY_EMAIL_EVENTS,
  PREFERENCE_EVENTS,
  offersChannel,
} from "./notification-event-catalog";

describe("notification event catalog", () => {
  it.each([
    "eval_run_finished",
    "case_generation_finished",
    "improvement_finished",
    "eval_suite_reevaluated",
    "eval_suite_failed",
    "promotion_overridden",
    "shared_change_applied",
  ])("offers a push switch for %s", (eventType) => {
    expect(offersChannel(eventType, "push")).toBe(true);
    expect(offersChannel(eventType, "email")).toBe(true);
  });

  it.each(["budget_exceeded", "approval_requested", "usage_report", "agent_usage_report"])(
    "offers no e-mail switch for %s, whose e-mail is a legacy column",
    (eventType) => {
      expect(LEGACY_EMAIL_EVENTS.has(eventType)).toBe(true);
      expect(offersChannel(eventType, "email")).toBe(false);
      expect(offersChannel(eventType, "in_app")).toBe(true);
      expect(offersChannel(eventType, "push")).toBe(true);
    },
  );

  it("offers the picked chat platform for every event", () => {
    for (const event of PREFERENCE_EVENTS) {
      expect(offersChannel(event.eventType, "slack")).toBe(true);
    }
  });

  it("offers in-app, e-mail and push for an ordinary event", () => {
    for (const channel of ["in_app", "email", "push"] as const) {
      expect(offersChannel("run_completed", channel)).toBe(true);
    }
  });
});

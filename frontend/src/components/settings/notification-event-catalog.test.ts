import { describe, expect, it } from "vitest";

import {
  IMPORTANT_EVENTS,
  IN_APP_ONLY_EVENTS,
  LEGACY_EMAIL_EVENTS,
  PREFERENCE_EVENTS,
  matchingPreset,
  offersChannel,
  presetPairs,
} from "./notification-event-catalog";

describe("notification presets", () => {
  it("names only events the catalog offers", () => {
    const offered = new Set(PREFERENCE_EVENTS.map((event) => event.eventType));
    for (const event of IMPORTANT_EVENTS) expect(offered).toContain(event);
  });

  it("writes only the channels each event offers", () => {
    for (const pair of presetPairs("all")) {
      expect(offersChannel(pair.event_type, pair.channel)).toBe(true);
    }
  });

  it("keeps the inbox on and mutes email and push for routine events under important", () => {
    const pairs = presetPairs("important");
    expect(pairs.filter((pair) => pair.channel === "in_app").every((pair) => pair.enabled)).toBe(
      true,
    );
    expect(
      pairs.find((p) => p.event_type === "run_completed" && p.channel === "email")?.enabled,
    ).toBe(false);
    expect(pairs.find((p) => p.event_type === "run_failed" && p.channel === "push")?.enabled).toBe(
      true,
    );
  });

  it("recognises a preset from the stored switches, and hand-set ones as none", () => {
    const from = (preset: "all" | "important") => {
      const pairs = presetPairs(preset);
      return (eventType: string, channel: string) =>
        pairs.find((pair) => pair.event_type === eventType && pair.channel === channel)?.enabled ??
        true;
    };
    expect(matchingPreset(() => true)).toBe("all");
    expect(matchingPreset(from("important"))).toBe("important");
    const important = from("important");
    expect(
      matchingPreset((eventType, channel) =>
        eventType === "run_completed" && channel === "email" ? true : important(eventType, channel),
      ),
    ).toBeNull();
  });
});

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

  it("offers the picked chat platform for every event but an inbox-only one", () => {
    for (const event of PREFERENCE_EVENTS) {
      expect(offersChannel(event.eventType, "slack")).toBe(
        !IN_APP_ONLY_EVENTS.has(event.eventType),
      );
    }
  });

  it("offers an inbox-only event in the inbox alone", () => {
    expect(offersChannel("memory_deadline_change", "in_app")).toBe(true);
    for (const channel of ["email", "push", "slack"] as const) {
      expect(offersChannel("memory_deadline_change", channel)).toBe(false);
    }
  });

  it("offers in-app, e-mail and push for an ordinary event", () => {
    for (const channel of ["in_app", "email", "push"] as const) {
      expect(offersChannel("run_completed", channel)).toBe(true);
    }
  });
});

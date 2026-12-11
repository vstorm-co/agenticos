import { describe, expect, it } from "vitest";

import {
  IMPORTANT_EVENTS,
  PREFERENCE_EVENTS,
  matchingPreset,
  presetPairs,
} from "./notification-event-catalog";

describe("notification presets", () => {
  it("names only events the catalog offers", () => {
    const offered = new Set(PREFERENCE_EVENTS.map((event) => event.eventType));
    for (const event of IMPORTANT_EVENTS) expect(offered).toContain(event);
  });

  it("writes only the channels each event offers", () => {
    for (const pair of presetPairs("all")) {
      const event = PREFERENCE_EVENTS.find((item) => item.eventType === pair.event_type);
      expect(event?.channels).toContain(pair.channel);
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

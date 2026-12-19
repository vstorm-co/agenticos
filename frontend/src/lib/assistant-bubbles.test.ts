import { afterEach, describe, expect, it, vi } from "vitest";

import {
  bubbleFor,
  pageOf,
  isProactive,
  markRunSeen,
  readPreferences,
  resetSilenced,
  setBubblesOff,
  setDocked,
  silencePage,
} from "./assistant-bubbles";

const QUIET = {
  stuck: false,
  pendingApprovals: 0,
  failedRun: false,
  noAgents: false,
  builds: true,
};

afterEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
});

describe("bubbleFor", () => {
  it("puts what is waiting before everything else, a stuck form first", () => {
    const all = { stuck: true, pendingApprovals: 2, failedRun: true, noAgents: true, builds: true };
    expect(bubbleFor("/agents", all, 1)).toBe("stuck");
    expect(bubbleFor("/dashboard", { ...all, stuck: false }, 1)).toBe("approvals");
    expect(bubbleFor("/runs", { ...all, stuck: false, pendingApprovals: 0 }, 1)).toBe("failedRun");
    // Raised where runs and approvals are shown, not on every page passed through.
    expect(bubbleFor("/agents", { ...all, stuck: false, noAgents: false }, 1)).toBe("agents");
    expect(bubbleFor("/agents", { ...QUIET, noAgents: true }, 1)).toBe("firstSteps");
  });

  it("offers to build an agent only to somebody who could publish it", () => {
    const member = { ...QUIET, builds: false };
    expect(bubbleFor("/agents", { ...member, noAgents: true }, 1)).toBeNull();
    expect(bubbleFor("/agents", member, 1)).toBeNull();
    expect(bubbleFor("/agents", member, 0)).toBe("tipMcp");
    expect(bubbleFor("/agents/abc", member, 1)).toBe("agent");
    expect(bubbleFor("/dashboard", { ...member, pendingApprovals: 1 }, 1)).toBe("approvals");
  });

  it("tells a phone only what is waiting", () => {
    expect(
      ["stuck", "approvals", "failedRun", "firstSteps"].every((key) => isProactive(key as never)),
    ).toBe(true);
    expect(isProactive("agents")).toBe(false);
  });

  it("speaks to the page the reader is on, with or without a locale", () => {
    expect(bubbleFor("/pl/agents", QUIET, 1)).toBe("agents");
    expect(bubbleFor("/agents/abc", QUIET, 1)).toBe("agent");
    expect(bubbleFor("/kb/1", QUIET, 1)).toBe("knowledge");
    expect(bubbleFor("/rag", QUIET, 1)).toBe("knowledge");
    expect(bubbleFor("/runs", QUIET, 1)).toBe("runs");
    expect(bubbleFor("/skills", QUIET, 1)).toBe("skills");
    expect(bubbleFor("/settings/api-keys", QUIET, 1)).toBe("settings");
  });

  it("offers a tip on one page view in four, cycling through them", () => {
    expect(bubbleFor("/chat", QUIET, 1)).toBeNull();
    expect(bubbleFor("/chat", QUIET, 0)).toBe("tipMcp");
    expect(bubbleFor("/chat", QUIET, 4)).toBe("tipVariables");
    expect(bubbleFor("/chat", QUIET, 12)).toBe("tipQuestions");
    expect(bubbleFor("/chat", QUIET, 16)).toBe("tipMcp");
  });

  it("knows a page by its path without the locale", () => {
    expect(pageOf("/de")).toBe("/");
    expect(pageOf("/de/kb")).toBe("/kb");
    expect(pageOf("/kb")).toBe("/kb");
  });
});

describe("preferences", () => {
  it("remembers a silenced page once, and the switch", () => {
    silencePage("/pl/agents");
    silencePage("/agents");
    setBubblesOff(true);

    expect(readPreferences()).toEqual({
      silenced: ["/agents"],
      off: true,
      seenRun: null,
      docked: false,
    });
  });

  it("lets every silenced page speak again without touching the switch", () => {
    silencePage("/agents");
    setBubblesOff(true);

    resetSilenced();

    expect(readPreferences()).toEqual({ silenced: [], off: true, seenRun: null, docked: false });
  });

  it("remembers the failed run the reader has heard about", () => {
    markRunSeen("run-1");
    expect(readPreferences().seenRun).toBe("run-1");
  });

  it("reads anything unreadable as the default", () => {
    localStorage.setItem("assistant-bubbles", "not json");
    expect(readPreferences()).toEqual({ silenced: [], off: false, seenRun: null, docked: false });

    localStorage.setItem("assistant-bubbles", JSON.stringify({ silenced: [1, "/kb"], off: "yes" }));
    expect(readPreferences()).toEqual({
      silenced: ["/kb"],
      off: false,
      seenRun: null,
      docked: false,
    });

    localStorage.setItem("assistant-bubbles", JSON.stringify({ off: true }));
    expect(readPreferences()).toEqual({ silenced: [], off: true, seenRun: null, docked: false });

    localStorage.setItem("assistant-bubbles", "42");
    expect(readPreferences()).toEqual({ silenced: [], off: false, seenRun: null, docked: false });
  });

  it("remembers the button tucked into the edge, and pulled back out", () => {
    setDocked(true);
    expect(readPreferences().docked).toBe(true);

    setDocked(false);
    expect(readPreferences().docked).toBe(false);
  });

  it("survives storage that refuses to be written", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });

    expect(() => setBubblesOff(true)).not.toThrow();
  });
});

import { describe, expect, it } from "vitest";

import {
  activeFilterCount,
  cardRunsHref,
  chosenGroup,
  DEFAULT_RUN_FILTERS,
  isNarrowed,
  offersPlatformWork,
  isProblem,
  parseRunFilters,
  parseRunsTab,
  parseSpendFacet,
  platformWorkParam,
  runFilterParams,
  runsHref,
  runStatusQuery,
  showsPlatformWork,
  type RunFilters,
} from "./filter-params";

/**
 * The round-trip is the feature: a narrowing that cannot be written into a link
 * is a dashboard card that cannot hand over to its own runs (#768). So what is
 * held shut here is that every filter survives the trip in both directions,
 * that an unset one leaves no trace, and that a link built for a slice carries
 * the window it was counted over.
 */

const narrowed: RunFilters = {
  type: "runs",
  status: "failed",
  surface: "mattermost",
  source: "platform_work",
  work: "watch_check",
  rated: "down",
  userId: "user-1",
  groupId: "group-1",
  versionId: "ver-2",
  model: "gpt-4o-mini",
  modality: "voice",
  test: "only",
};

describe("run filters in the URL", () => {
  it("survives the round-trip whole", () => {
    const params = new URLSearchParams(runFilterParams(narrowed));

    expect(parseRunFilters(params)).toEqual(narrowed);
  });

  it("reads the old evals-included surface and an unknown source as no filter", () => {
    const filters = parseRunFilters(new URLSearchParams("surface=every&source=judges"));

    expect(filters).toMatchObject({ surface: "all", source: "all" });
  });

  it("keeps a kind of model call apart from the filters that describe a run", () => {
    const filters = parseRunFilters(new URLSearchParams("type=vision&status=failed&person=u-1"));

    expect(filters).toEqual({ ...DEFAULT_RUN_FILTERS, type: "vision" });
    expect(parseRunFilters(new URLSearchParams("type=poems")).type).toBe("all");
  });

  it("reads a kind of platform work with its source, and one it does not have as none", () => {
    const read = (query: string) => parseRunFilters(new URLSearchParams(query));

    expect(read("work=other&source=person")).toMatchObject({
      source: "platform_work",
      work: "other",
    });
    expect(read("work=toString")).toEqual(DEFAULT_RUN_FILTERS);
  });

  it("writes nothing for a filter that is not set", () => {
    // `all` is the absence of a filter, so an unnarrowed page has a clean URL
    // and a link carries only what it actually narrows.
    expect(runFilterParams(DEFAULT_RUN_FILTERS)).toEqual({});
    expect(isNarrowed(DEFAULT_RUN_FILTERS)).toBe(false);
    expect(isNarrowed({ ...DEFAULT_RUN_FILTERS, surface: "slack" })).toBe(true);
  });

  it("reads a person by the name a pasted link uses", () => {
    expect(parseRunFilters(new URLSearchParams("person=user-9")).userId).toBe("user-9");
    expect(runFilterParams({ userId: "user-9" })).toEqual({ person: "user-9" });
  });

  it("reads a group by the name a card's link uses, and says when none is chosen", () => {
    const filters = parseRunFilters(new URLSearchParams("group=group-1"));

    expect(filters.groupId).toBe("group-1");
    expect(runFilterParams({ groupId: "group-1" })).toEqual({ group: "group-1" });
    expect(chosenGroup(filters)).toBe("group-1");
    expect(chosenGroup(DEFAULT_RUN_FILTERS)).toBeUndefined();
  });

  it("falls back to unnarrowed rather than erroring on nonsense", () => {
    // A pasted link with a rating this build does not have should still open
    // the page, narrowed by whatever else it carried.
    const filters = parseRunFilters(new URLSearchParams("rated=sideways&surface=slack"));

    expect(filters.rated).toBe("all");
    expect(filters.surface).toBe("slack");
  });

  it("reads an empty parameter as no filter at all", () => {
    expect(parseRunFilters(new URLSearchParams("surface=&status=  ")).surface).toBe("all");
  });
});

describe("a link to a slice", () => {
  const period = { preset: "90d", from: "2026-05-18", to: "2026-08-15" } as const;

  it("carries the window as its preset, not as the dates it resolved to", () => {
    // `period=90d` means "the last 90 days on the day it is clicked". Freezing
    // the dates would make a link that ages into somebody else's window.
    const href = runsHref({ period, filters: { surface: "mattermost" } });

    expect(href).toContain("surface=mattermost");
    expect(href).toContain("period=90d");
    expect(href).not.toContain("2026-05-18");
  });

  it("names the tab where a card hands over to the queue rather than the history", () => {
    // What the approvals card links to, and what the parked-run alert needs an
    // address for (#935).
    expect(runsHref({ tab: "approvals" })).toBe("/runs?tab=approvals");
  });

  it("leaves the default tab out, like every other unset narrowing", () => {
    expect(runsHref({ tab: "runs" })).toBe("/runs");
  });

  it("names the slice of the bill a card counts, and leaves the default one out", () => {
    expect(runsHref({ tab: "spend", by: "person" })).toBe("/runs?tab=spend&by=person");
    expect(runsHref({ tab: "spend", by: "agent" })).toBe("/runs?tab=spend");
  });

  it("carries an agent and a sort where a card hands those over", () => {
    const href = runsHref({ period, agentId: "agent-1", sort: "duration" });

    expect(href).toContain("agent=agent-1");
    expect(href).toContain("sort=duration");
    // The figure measured runs, so the calls listed beside them stay out.
    expect(href).toContain("type=runs");
  });

  it("says when the list leaves out what the agent did for another one", () => {
    expect(runsHref({ agentId: "agent-1", delegated: "hide" })).toBe(
      "/runs?agent=agent-1&delegated=hide",
    );
  });

  it("is the plain runs page when nothing narrows it", () => {
    expect(runsHref({})).toBe("/runs");
  });
});

describe("a link from a dashboard card", () => {
  const period = { preset: "7d", from: "2026-12-24", to: "2026-12-30" } as const;
  const card = { userId: "user-1", agentId: "agent-1" };

  it("opens the agents' work, which is what a card counts", () => {
    expect(cardRunsHref({ period, card: undefined })).toBe("/runs?source=conversation&period=7d");
    expect(cardRunsHref({ period, card: { agentId: "agent-1" } })).toBe(
      "/runs?source=conversation&agent=agent-1&period=7d",
    );
  });

  it("opens what a person started themselves, where the card counts only that", () => {
    expect(cardRunsHref({ period, card, filters: { status: "failed" } })).toBe(
      "/runs?status=failed&person=user-1&source=person&agent=agent-1&period=7d",
    );
  });

  it("opens another kind of work for the card that counts it", () => {
    expect(cardRunsHref({ period, card: undefined, filters: { source: "all" } })).toBe(
      "/runs?period=7d",
    );
  });

  it("opens the agent a row names, whatever the card is narrowed to", () => {
    expect(cardRunsHref({ period, card, agentId: "agent-2" })).toContain("agent=agent-2");
  });

  it("stays in the group the card is about", () => {
    const href = cardRunsHref({ period, card: { groupId: "group-1" }, sort: "duration" });

    expect(href).toBe("/runs?source=conversation&group=group-1&sort=duration&type=runs&period=7d");
  });

  it("opens Spend for the group alone, on the slice with a row for a card's person", () => {
    const spend = (about: Parameters<typeof cardRunsHref>[0]["card"]) =>
      cardRunsHref({ period, card: about, tab: "spend" });

    expect(spend({ groupId: "group-1" })).toBe("/runs?group=group-1&tab=spend&period=7d");
    expect(spend(card)).toBe("/runs?tab=spend&by=person&period=7d");
    expect(spend({ agentId: "agent-1" })).toBe("/runs?tab=spend&period=7d");
  });
});

describe("which tab a link opens", () => {
  it("reads back the tab it names", () => {
    expect(parseRunsTab("approvals", true)).toBe("approvals");
    expect(parseRunsTab("spend", true)).toBe("spend");
  });

  it("opens the run history when nothing names a tab", () => {
    expect(parseRunsTab(null, true)).toBe("runs");
    expect(parseRunsTab("  ", true)).toBe("runs");
  });

  it("opens the run history for a tab this build does not have", () => {
    expect(parseRunsTab("budgets", true)).toBe("runs");
  });

  it("opens the run history for a reader who may not decide", () => {
    // The alternative is a strip whose selected value has no trigger and no
    // content: a blank page under a live set of tabs.
    expect(parseRunsTab("approvals", false)).toBe("runs");
    // And only that tab is gated - spend is not.
    expect(parseRunsTab("spend", false)).toBe("spend");
  });
});

describe("which slice of the bill a link opens", () => {
  it("reads back the slice it names", () => {
    expect(parseSpendFacet("person")).toBe("person");
    expect(parseSpendFacet(" key ")).toBe("key");
  });

  it("opens on the agents when nothing names one, or this build does not have it", () => {
    expect(parseSpendFacet(null)).toBe("agent");
    expect(parseSpendFacet("team")).toBe("agent");
  });
});

describe("the voice filter", () => {
  it("round-trips the voice filter through the URL", () => {
    const filters = parseRunFilters(new URLSearchParams("modality=voice"));
    expect(filters.modality).toBe("voice");
    expect(runFilterParams(filters).modality).toBe("voice");
    expect(parseRunFilters(new URLSearchParams("modality=video")).modality).toBe("all");
    expect(parseRunFilters(new URLSearchParams("modality=text")).modality).toBe("text");
  });
});

describe("activeFilterCount", () => {
  it("counts each filter set away from its default", () => {
    expect(activeFilterCount(DEFAULT_RUN_FILTERS)).toBe(0);
    expect(activeFilterCount({ ...DEFAULT_RUN_FILTERS, status: "failed", test: "hide" })).toBe(2);
  });

  it("counts a kind of platform work with its source", () => {
    const filters = parseRunFilters(new URLSearchParams("work=follow_ups"));

    expect(activeFilterCount(filters)).toBe(1);
  });
});

describe("isProblem", () => {
  it.each(["failed", "budget_exceeded", "guardrail_blocked", "loop_stopped"])(
    "counts a run that ended %s",
    (status) => expect(isProblem(status)).toBe(true),
  );

  it.each(["completed", "cancelled", "running", "awaiting_approval", null, undefined])(
    "leaves %s out",
    (status) => expect(isProblem(status)).toBe(false),
  );
});

describe("runStatusQuery", () => {
  it("asks for no status and no switch when nothing is narrowed", () => {
    expect(runStatusQuery("all")).toEqual({});
  });

  it("asks for one status as it is, and for the problems as every way a run did not do its job", () => {
    expect(runStatusQuery("failed")).toEqual({ statuses: ["failed"] });
    expect(runStatusQuery("problems")).toEqual({
      statuses: ["failed", "budget_exceeded", "guardrail_blocked", "loop_stopped"],
    });
  });

  it("asks for the partial answers alone, and for the completions without them", () => {
    expect(runStatusQuery("partial")).toEqual({ partial: true });
    expect(runStatusQuery("whole")).toEqual({ statuses: ["completed"], partial: false });
  });

  it("round-trips the two through a link", () => {
    for (const status of ["partial", "whole"] as const) {
      const href = runsHref({ filters: { status } });
      expect(parseRunFilters(new URLSearchParams(href.split("?")[1])).status).toBe(status);
    }
  });
});

describe("platform work in the list", () => {
  it.each([
    [null, "all", false],
    ["show", "all", true],
    ["hide", "all", false],
    ["sideways", "all", false],
    [null, "slack", false],
    ["show", "slack", true],
    [null, "proactive", true],
    ["show", "proactive", true],
    ["hide", "proactive", false],
    ["sideways", "proactive", true],
    [null, "watch_check", true],
    ["hide", "watch_check", false],
    [null, "channel_reply", false],
    [null, "follow_ups", true],
    ["hide", "follow_ups", true],
  ])("reads background=%s on the surface %s as shown: %s", (background, surface, shown) => {
    expect(showsPlatformWork(background, { surface, source: "all" })).toBe(shown);
  });

  it.each([
    ["platform_work", null, true],
    // Hidden there, it would leave an empty list.
    ["platform_work", "hide", true],
    ["conversation", null, false],
  ] as const)(
    "reads the source %s with background=%s as shown: %s",
    (source, background, shown) => {
      expect(showsPlatformWork(background, { surface: "all", source })).toBe(shown);
    },
  );

  it.each([
    [true, "all", "show"],
    [false, "all", null],
    [true, "proactive", "show"],
    [false, "proactive", "hide"],
    [true, "watch_check", "show"],
    [false, "watch_check", "hide"],
  ])("writes shown=%s on the surface %s as %s", (shown, surface, written) => {
    const filters = { surface, source: "all" } as const;
    expect(platformWorkParam(shown, filters)).toBe(written);
    expect(showsPlatformWork(written, filters)).toBe(shown);
    // The choice outlives the surface it was made on.
    expect(showsPlatformWork(written, DEFAULT_RUN_FILTERS)).toBe(shown);
  });

  it.each([
    [{}, true],
    [{ surface: "proactive" }, true],
    // An agent that failed, or one person's runs, may still sit beside platform work.
    [{ status: "failed", userId: "user-1", rated: "down" }, true],
    [{ surface: "follow_ups" }, false],
    [{ surface: "slack" }, false],
    [{ surface: "watch_check" }, true],
    [{ surface: "channel_reply" }, false],
    [{ source: "platform_work" }, false],
    [{ source: "conversation" }, false],
    [{ source: "evaluation", surface: "proactive" }, false],
    [{ source: "system" }, false],
  ] satisfies [Partial<RunFilters>, boolean][])(
    "offers a choice under %j: %s",
    (filters, offered) => {
      expect(offersPlatformWork({ ...DEFAULT_RUN_FILTERS, ...filters })).toBe(offered);
    },
  );
});

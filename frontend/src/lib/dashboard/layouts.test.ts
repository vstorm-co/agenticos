import { describe, expect, it } from "vitest";

import {
  DASHBOARD_VIEWS,
  DEFAULT_LAYOUTS,
  drawnWidth,
  GROUP_WIDGETS,
  isDivider,
  isWidget,
  nearestSpan,
  PHONE_FIRST,
  SPAN_CLASS,
  spanCols,
  visibleSections,
  type DashboardView,
} from "./layouts";
import { WIDGETS } from "./registry";
import { Perm, type Permission } from "@/types/permissions";

const placed = (view: DashboardView) =>
  DEFAULT_LAYOUTS[view].flatMap((section) => section.entries.map((entry) => entry.widget));

describe("the shipped layouts", () => {
  it.each(DASHBOARD_VIEWS)(
    "%s fills whole rows with cards the registry has, none twice",
    (view) => {
      let column = 0;
      for (const { widget, span } of DEFAULT_LAYOUTS[view].flatMap((section) => section.entries)) {
        expect(WIDGETS[widget], widget).toBeTruthy();
        expect(SPAN_CLASS[span], widget).toBeTruthy();
        column += spanCols(span);
        expect(column, `${widget} runs past the row`).toBeLessThanOrEqual(12);
        if (column === 12) column = 0;
      }
      expect(column).toBe(0);
      expect(new Set(placed(view)).size).toBe(placed(view).length);
    },
  );

  it("opens my page on what waits for me", () => {
    expect(placed("me").slice(0, 2)).toEqual(["my-waiting", "my-day"]);
  });

  it("holds only cards that narrow to a group on the group's page", () => {
    // Any other would print the whole organization's numbers under its name.
    expect(placed("group").every((widget) => GROUP_WIDGETS.has(widget))).toBe(true);
  });

  it("keeps the person's and the host's cards off the organization's page", () => {
    const org = new Set(placed("org"));
    for (const widget of [...placed("deployment"), "my-waiting", "my-day", "my-agents"] as const) {
      expect(org.has(widget), widget).toBe(false);
    }
  });

  it("leads a phone with a card that is on that page", () => {
    for (const [view, widget] of Object.entries(PHONE_FIRST)) {
      expect(placed(view as DashboardView)).toContain(widget);
    }
  });
});

describe("visibleSections", () => {
  const holds =
    (...held: Permission[]) =>
    (permission: Permission) =>
      held.includes(permission);

  it("keeps only the cards a reader's permissions allow", () => {
    const sections = visibleSections(DEFAULT_LAYOUTS.me, holds(Perm.agentsView), false);
    const widgets = sections.flatMap((section) => section.entries.map((entry) => entry.widget));

    expect(widgets).toContain("my-waiting");
    expect(widgets).not.toContain("tables");
  });

  it("drops a section whose every widget is refused, heading included", () => {
    // Holding every organization permission does not make somebody an app admin.
    expect(visibleSections(DEFAULT_LAYOUTS.deployment, () => true, false)).toEqual([]);
    expect(visibleSections(DEFAULT_LAYOUTS.org, () => false, false)).toEqual([]);
  });
});

describe("the grid vocabulary", () => {
  it("snaps a column count to the nearest width a card may have", () => {
    expect(nearestSpan(1)).toBe("s4");
    expect(nearestSpan(6)).toBe("s6");
    expect(nearestSpan(9)).toBe("s8");
    expect(nearestSpan(11)).toBe("s12");
    expect(nearestSpan(99)).toBe("s12");
  });

  it("draws a width saved before the grid of thirds so its row still fills", () => {
    expect([drawnWidth("s7"), drawnWidth("s5")]).toEqual(["s8", "s4"]);
    expect(drawnWidth("s3")).toBe("s4");
    expect(drawnWidth("s99")).toBeNull();
    expect(drawnWidth(undefined)).toBeNull();
  });
});

describe("isWidget / isDivider", () => {
  it("splits a widget placement from a section divider", () => {
    const widget = { widget: "runs", span: "s8" } as const;
    const legacy = { kind: "widget", widget: "spend", span: "s6" } as const;
    const divider = { kind: "section", label: "Usage" } as const;

    expect(isWidget(widget)).toBe(true);
    expect(isWidget(legacy)).toBe(true);
    expect(isWidget(divider)).toBe(false);
    expect(isDivider(divider)).toBe(true);
    expect(isDivider(widget)).toBe(false);
  });
});

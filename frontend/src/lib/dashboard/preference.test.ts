import { describe, expect, it } from "vitest";

import { DEFAULT_LAYOUTS, isWidget, type LayoutItem } from "./layouts";
import { WIDGETS } from "./registry";
import {
  CUSTOM_SECTION_ID,
  flattenDefaultToItems,
  groupItems,
  newDivider,
  newPlacement,
  sanitizeEntries,
  sectionsFromItems,
  toStored,
  type StoredEntry,
  ungroupItems,
  visibleItems,
  widgetCatalog,
} from "./preference";
import { Perm, type Permission } from "@/types/permissions";

const holds =
  (...held: Permission[]) =>
  (permission: Permission) =>
    held.includes(permission);

describe("sanitizeEntries", () => {
  it("keeps known widgets, their order and duplicates, whatever height they were saved with", () => {
    expect(
      sanitizeEntries([
        { widget: "runs", span: "s8", rows: "r4" } as StoredEntry,
        { widget: "runs", span: "s6" },
      ]),
    ).toEqual([
      { widget: "runs", span: "s8" },
      { widget: "runs", span: "s6" },
    ]);
  });

  it("drops a widget id the registry no longer knows", () => {
    expect(
      sanitizeEntries([
        { widget: "retired-widget", span: "s6" },
        { widget: "spend", span: "s6" },
      ]),
    ).toEqual([{ widget: "spend", span: "s6" }]);
  });

  it("draws an older width at the nearest of today's, and an unknown one at the widget's own", () => {
    expect(
      sanitizeEntries([
        { widget: "runs", span: "s7" },
        { widget: "runs", span: "s99" },
      ]),
    ).toEqual([
      { widget: "runs", span: "s8" },
      { widget: "runs", span: WIDGETS.runs.defaultSpan },
    ]);
  });

  it("reads a divider with its collapse, without the colour an older release saved", () => {
    expect(
      sanitizeEntries([
        { kind: "section", label: "Mine", collapsed: true } as StoredEntry,
        { kind: "section" },
      ]),
    ).toEqual([
      { kind: "section", label: "Mine", collapsed: true },
      { kind: "section", label: "" },
    ]);
  });
});

describe("flattenDefaultToItems", () => {
  it("lists a shipped view's cards in order, under no heading", () => {
    const items = flattenDefaultToItems(DEFAULT_LAYOUTS.org);
    expect(items[0]).toEqual({ widget: "summary", span: "s8" });
    expect(items.every(isWidget)).toBe(true);
    expect(items).toHaveLength(DEFAULT_LAYOUTS.org.flatMap((section) => section.entries).length);
  });
});

describe("groupItems / ungroupItems", () => {
  it("groups at dividers and round-trips back to the flat list", () => {
    const items: LayoutItem[] = [
      { widget: "runs", span: "s8" },
      { kind: "section", label: "Mine" },
      { widget: "spend", span: "s6" },
    ];
    const sections = groupItems(items);
    expect(sections).toEqual([
      { divider: null, widgets: [{ widget: "runs", span: "s8" }] },
      {
        divider: { kind: "section", label: "Mine" },
        widgets: [{ widget: "spend", span: "s6" }],
      },
    ]);
    expect(ungroupItems(sections)).toEqual(items);
  });

  it("keeps no leading section when the first item is a divider", () => {
    const sections = groupItems([
      { kind: "section", label: "A" },
      { widget: "runs", span: "s8" },
    ]);
    expect(sections).toHaveLength(1);
    expect(sections[0]!.divider?.label).toBe("A");
  });
});

describe("sectionsFromItems", () => {
  it("opens a section at a divider, carrying its label and collapse", () => {
    const sections = sectionsFromItems([
      { kind: "section", label: "Mine", collapsed: true },
      { widget: "spend", span: "s6" },
    ]);
    expect(sections).toEqual([
      {
        id: `${CUSTOM_SECTION_ID}-1`,
        title: "Mine",
        collapsed: true,
        entries: [{ widget: "spend", span: "s6" }],
      },
    ]);
  });

  it("drops a divider with no cards under it", () => {
    expect(sectionsFromItems([{ kind: "section", label: "Empty" }])).toEqual([]);
  });
});

describe("visibleItems", () => {
  it("drops a widget the caller may not see but keeps every divider", () => {
    const items: LayoutItem[] = [
      { kind: "section", label: "Mine" },
      { widget: "runs", span: "s8" },
      { widget: "platform", span: "s8" },
    ];
    const visible = visibleItems(items, holds(Perm.runsView), false);
    expect(visible).toEqual([
      { kind: "section", label: "Mine" },
      { widget: "runs", span: "s8" },
    ]);
  });
});

describe("widgetCatalog", () => {
  it("offers only widgets whose gate the caller passes", () => {
    const catalog = widgetCatalog(holds(Perm.runsView), false).map((def) => def.id);
    expect(catalog).toContain("runs");
    expect(catalog).not.toContain("platform");
    expect(catalog).not.toContain("approvals");
  });

  it("gives an app admin the deployment widgets", () => {
    expect(widgetCatalog(() => false, true).map((def) => def.id)).toContain("platform");
  });
});

describe("newPlacement / newDivider", () => {
  it("mints a card at the widget's own width and an unnamed divider", () => {
    expect(newPlacement("runs")).toEqual({
      widget: "runs",
      span: WIDGETS.runs.defaultSpan,
    });
    expect(newDivider()).toEqual({ kind: "section", label: "" });
  });
});

describe("toStored", () => {
  it("strips a placement to what is persisted", () => {
    expect(toStored([{ widget: "runs", span: "s8" }])).toEqual([{ widget: "runs", span: "s8" }]);
  });

  it("persists a divider's label, and its collapse only when set", () => {
    expect(
      toStored([
        { kind: "section", label: "Mine" },
        { kind: "section", label: "Mine", collapsed: true },
      ]),
    ).toEqual([
      { kind: "section", label: "Mine" },
      { kind: "section", label: "Mine", collapsed: true },
    ]);
  });
});

describe("a card's own settings, read back", () => {
  it("keeps a window, a style and a narrowing the widget still offers", () => {
    const [entry] = sanitizeEntries([
      {
        widget: "runs",
        span: "s8",
        options: { period: "90d", style: "bars", agent_id: "agent-1", user_id: "user-1" },
      },
    ]);

    expect(isWidget(entry!) && entry.options).toEqual({
      period: "90d",
      style: "bars",
      agentId: "agent-1",
      userId: "user-1",
    });
  });

  it("drops a knob the widget does not offer, rather than sending it back", () => {
    // The members card has no window and no subject. A stored agent filter on
    // it would otherwise be written back on the next save and narrow a request
    // nobody asked to narrow.
    const [entry] = sanitizeEntries([
      { widget: "members", span: "s6", options: { period: "90d", agent_id: "agent-1" } },
    ]);

    expect(isWidget(entry!) && entry.options).toBeUndefined();
  });

  it("drops a window this build no longer has", () => {
    const [entry] = sanitizeEntries([
      { widget: "runs", span: "s8", options: { period: "5y", style: "bars" } },
    ]);

    expect(isWidget(entry!) && entry.options).toEqual({ style: "bars" });
  });

  it("carries no options key at all for a card that follows the page", () => {
    // "Follows the page" is the absence of settings, not an empty object - the
    // difference between tracking the filter and happening to agree with it.
    const [entry] = sanitizeEntries([{ widget: "runs", span: "s8", options: {} }]);

    expect(isWidget(entry!) && "options" in entry).toBe(false);
  });

  it("writes them back snake_cased, the way the API takes them", () => {
    const stored = toStored([
      { widget: "runs", span: "s8", options: { period: "90d", agentId: "agent-1" } },
    ]);

    expect(stored[0]?.options).toEqual({
      period: "90d",
      style: undefined,
      agent_id: "agent-1",
      user_id: undefined,
    });
  });
});

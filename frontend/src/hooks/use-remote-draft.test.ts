import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useRemoteDraft } from "./use-remote-draft";
import { CONSOLE_TAB } from "@/lib/console-tab";
import { announceChange } from "@/lib/live-updates";
import type { MadeChange } from "@/types/change-events";

type Draft = { instructions: string };

interface Props {
  local: Draft | null;
  stored: Draft | null | undefined;
  fetchedAt: number;
}

const adopt = vi.fn();

function change(overrides: Partial<MadeChange> = {}): MadeChange {
  return {
    organization_id: "org-1",
    resource: "agent",
    id: "agent-1",
    action: "updated",
    surface: "mcp",
    actor_user_id: "someone-else",
    actor_name: "Ada",
    origin_tab: "another-tab",
    ...overrides,
  };
}

const kept: Draft = { instructions: "Be kind." };
const theirs: Draft = { instructions: "Be brief." };
const mine: Draft = { instructions: "Be thorough." };

function mount(initial: Props) {
  return renderHook(
    (props: Props) => useRemoteDraft({ resource: "agent", id: "agent-1", adopt, ...props }),
    { initialProps: initial },
  );
}

beforeEach(() => {
  adopt.mockReset();
});

describe("useRemoteDraft", () => {
  it("is not held by a run, which is nobody's edit", () => {
    const view = mount({ local: mine, stored: kept, fetchedAt: 1 });

    act(() =>
      announceChange({
        organization_id: "org-1",
        resource: "run",
        id: "agent-1",
        action: "updated",
        surface: "run",
        actor_user_id: null,
        actor_name: null,
        origin_tab: null,
      }),
    );

    expect(view.result.current.held).toBe(false);
  });

  it.each(["knowledge_gap", "room"] as const)(
    "is not held by a system update to %s",
    (resource) => {
      const view = mount({ local: mine, stored: kept, fetchedAt: 1 });

      act(() =>
        announceChange({
          organization_id: "org-1",
          resource,
          id: null,
          action: "updated",
          surface: "system",
          actor_user_id: null,
          actor_name: null,
          origin_tab: null,
        }),
      );

      expect(view.result.current.held).toBe(false);
    },
  );

  it.each([
    ["a member arriving in the console", "presence"],
    ["somebody opening the table", "table_viewers"],
  ] as const)("is not held by %s", (_what, resource) => {
    // Watching the same resource and id, so only the event's kind tells it apart.
    const view = renderHook(() =>
      useRemoteDraft({ resource, id: "row-1", adopt, local: mine, stored: kept, fetchedAt: 1 }),
    );

    act(() =>
      announceChange({
        organization_id: "org-1",
        resource,
        id: "row-1",
        action: "updated",
        surface: "console",
        actor_user_id: "someone-else",
        actor_name: null,
        origin_tab: null,
      }),
    );

    expect(view.result.current.held).toBe(false);
  });

  it("keeps an edit typed while the refetch was in flight", () => {
    const view = mount({ local: kept, stored: kept, fetchedAt: 1 });

    act(() => announceChange(change()));
    view.rerender({ local: mine, stored: kept, fetchedAt: 1 });
    view.rerender({ local: mine, stored: theirs, fetchedAt: 2 });

    expect(adopt).not.toHaveBeenCalled();
    expect(view.result.current.conflict).not.toBeNull();
    expect(view.result.current.held).toBe(true);
  });

  it("holds saving from the event until the refetch, then adopts a clean draft silently", () => {
    const view = mount({ local: kept, stored: kept, fetchedAt: 1 });

    act(() => announceChange(change()));
    expect(view.result.current.held).toBe(true);

    view.rerender({ local: kept, stored: theirs, fetchedAt: 2 });

    expect(adopt).toHaveBeenCalledWith(theirs);
    expect(view.result.current.held).toBe(false);
    expect(view.result.current.conflict).toBeNull();
  });

  it("asks before replacing edits made here, and keeps holding until it is answered", () => {
    const view = mount({ local: mine, stored: kept, fetchedAt: 1 });

    act(() => announceChange(change()));
    view.rerender({ local: mine, stored: theirs, fetchedAt: 2 });

    expect(adopt).not.toHaveBeenCalled();
    expect(view.result.current.conflict?.actor_name).toBe("Ada");
    expect(view.result.current.held).toBe(true);

    act(() => view.result.current.reload());

    expect(adopt).toHaveBeenCalledWith(theirs);
    expect(view.result.current.held).toBe(false);
  });

  it("lets the editor keep their own version, which the next save stores over the other", () => {
    const view = mount({ local: mine, stored: kept, fetchedAt: 1 });

    act(() => announceChange(change()));
    view.rerender({ local: mine, stored: theirs, fetchedAt: 2 });
    act(() => view.result.current.keepMine());

    expect(adopt).not.toHaveBeenCalled();
    expect(view.result.current.conflict).toBeNull();
    expect(view.result.current.held).toBe(false);
  });

  it("lets go without a word when the stored draft did not move", () => {
    const view = mount({ local: mine, stored: kept, fetchedAt: 1 });

    act(() => announceChange(change()));
    view.rerender({ local: mine, stored: kept, fetchedAt: 2 });

    expect(view.result.current.held).toBe(false);
    expect(view.result.current.conflict).toBeNull();
    expect(adopt).not.toHaveBeenCalled();
  });

  it("does nothing while the refetch has not answered, nor when it answered with nothing", () => {
    const view = mount({ local: null, stored: kept, fetchedAt: 1 });

    act(() => announceChange(change()));
    view.rerender({ local: null, stored: kept, fetchedAt: 1 });
    expect(view.result.current.held).toBe(true);

    view.rerender({ local: null, stored: null, fetchedAt: 3 });
    expect(view.result.current.held).toBe(false);

    act(() => view.result.current.reload());
    expect(adopt).not.toHaveBeenCalled();
  });

  it("ignores another row, another kind, and this tab's own saves", () => {
    const view = mount({ local: kept, stored: kept, fetchedAt: 1 });

    act(() => {
      announceChange(change({ id: "agent-2" }));
      announceChange(change({ resource: "skill" }));
      announceChange(change({ surface: "console", origin_tab: CONSOLE_TAB }));
    });

    expect(view.result.current.held).toBe(false);
  });

  it("treats the same person's edit in another tab as a change elsewhere", () => {
    const view = mount({ local: kept, stored: kept, fetchedAt: 1 });

    act(() => announceChange(change({ surface: "console", origin_tab: "other-tab" })));

    expect(view.result.current.held).toBe(true);
  });
});

it("does not report a remote conflict for reordered nested JSON", () => {
  const first = {
    instructions: "Be kind.",
    schema: { type: "object", properties: { a: { type: "string" }, b: { type: "number" } } },
  };
  const reordered = {
    schema: { properties: { b: { type: "number" }, a: { type: "string" } }, type: "object" },
    instructions: "Be kind.",
  };
  const view = renderHook(
    ({ local, stored, fetchedAt }) =>
      useRemoteDraft({ resource: "agent", id: "agent-1", adopt, local, stored, fetchedAt }),
    { initialProps: { local: first, stored: first, fetchedAt: 1 } },
  );
  act(() => announceChange(change()));
  view.rerender({ local: first, stored: reordered, fetchedAt: 2 });
  expect(view.result.current.held).toBe(false);
  expect(view.result.current.conflict).toBeNull();
  expect(adopt).not.toHaveBeenCalled();
});

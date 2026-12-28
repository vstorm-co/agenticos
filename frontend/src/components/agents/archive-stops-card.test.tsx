import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { ArchiveStop } from "@/types/agent-archive";
import { ArchiveStopsCard } from "./archive-stops-card";

const state = vi.hoisted(() => ({
  stops: [] as ArchiveStop[],
  othersWatches: 0,
  hiddenTasks: 0,
  mutate: vi.fn(),
  pending: false,
  enabledArg: undefined as boolean | undefined,
}));
vi.mock("@/hooks/use-agent-archive", () => ({
  useArchiveStops: (_agentId: string, enabled: boolean) => {
    state.enabledArg = enabled;
    return {
      stops: state.stops,
      othersWatches: state.othersWatches,
      hiddenTasks: state.hiddenTasks,
      turnOn: { mutate: state.mutate, isPending: state.pending },
    };
  },
}));

const stop = (overrides: Partial<ArchiveStop>): ArchiveStop => ({
  kind: "routine",
  id: "r1",
  name: "Daily report",
  table_id: null,
  can_enable: true,
  blocked: null,
  ...overrides,
});

beforeEach(() => {
  state.stops = [];
  state.othersWatches = 0;
  state.hiddenTasks = 0;
  state.mutate.mockReset();
  state.pending = false;
});

it("shows nothing when the archive left nothing off, or for somebody who may not edit", () => {
  const { container, rerender } = render(<ArchiveStopsCard agentId="a1" enabled />);
  expect(container).toBeEmptyDOMElement();
  state.stops = [stop({})];
  rerender(<ArchiveStopsCard agentId="a1" enabled={false} />);
  expect(container).toBeEmptyDOMElement();
  expect(state.enabledArg).toBe(false);
});

it("turns everything on, or only what was ticked", async () => {
  state.stops = [
    stop({}),
    stop({ kind: "embed", id: "e1", name: "Website" }),
    stop({
      id: "r2",
      name: "Member's report",
      can_enable: false,
      blocked: "creator_only",
    }),
  ];
  render(<ArchiveStopsCard agentId="a1" enabled />);

  expect(screen.getByRole("heading", { name: "Turned off when archived" })).toBeVisible();
  expect(screen.getByText("Only its creator can turn it on")).toBeVisible();
  expect(screen.queryByRole("checkbox", { name: "Select Member's report" })).toBeNull();
  expect(screen.getByRole("button", { name: "Turn on selected" })).toBeDisabled();

  await userEvent.click(screen.getByRole("checkbox", { name: "Select Website" }));
  await userEvent.click(screen.getByRole("checkbox", { name: "Select Website" }));
  expect(screen.getByRole("button", { name: "Turn on selected" })).toBeDisabled();

  await userEvent.click(screen.getByRole("checkbox", { name: "Select Website" }));
  await userEvent.click(screen.getByRole("button", { name: "Turn on 1 selected" }));
  expect(state.mutate).toHaveBeenLastCalledWith(["e1"], expect.anything());
  act(() => state.mutate.mock.lastCall?.[1].onSuccess());
  expect(screen.getByRole("button", { name: "Turn on selected" })).toBeDisabled();

  await userEvent.click(screen.getByRole("button", { name: "Turn all on" }));
  expect(state.mutate).toHaveBeenLastCalledWith(null, expect.anything());
  act(() => state.mutate.mock.lastCall?.[1].onSuccess());
});

it("offers no buttons when nothing listed is the viewer's to turn on", () => {
  state.stops = [stop({ can_enable: false, blocked: "owner_at_limit", kind: "watch" })];
  render(<ArchiveStopsCard agentId="a1" enabled />);
  expect(screen.getByText("Still archived: its owner has the most watches allowed")).toBeVisible();
  expect(screen.queryByRole("button")).toBeNull();
});

it("counts other members' watches without naming them", () => {
  state.othersWatches = 2;
  render(<ArchiveStopsCard agentId="a1" enabled />);
  expect(
    screen.getByText("2 watches of other members are also off; only their owners can turn them on"),
  ).toBeVisible();
  expect(screen.queryByRole("listitem")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
});

it("lists a cancelled task without a checkbox and links to its board to schedule it again", () => {
  state.stops = [
    stop({
      kind: "task",
      id: "t1",
      name: "Prepare reply",
      table_id: "tb1",
      can_enable: false,
      blocked: "task_cancelled",
    }),
  ];
  render(<ArchiveStopsCard agentId="a1" enabled />);

  expect(screen.getByText("Task")).toBeVisible();
  expect(screen.getByText("Cancelled when the agent was archived")).toBeVisible();
  expect(screen.getByRole("link", { name: "Schedule again" })).toHaveAttribute(
    "href",
    "/tables/tb1",
  );
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.queryByRole("button", { name: "Turn all on" })).toBeNull();
});

it("counts cancelled tasks on boards the viewer cannot see without naming them", () => {
  state.hiddenTasks = 2;
  render(<ArchiveStopsCard agentId="a1" enabled />);

  expect(screen.getByText("2 tasks on boards you cannot see were cancelled too")).toBeVisible();
  expect(screen.queryByRole("listitem")).toBeNull();
});

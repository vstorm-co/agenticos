import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { useAgenticOSAskStore } from "@/stores/agenticos-ask-store";
import type { DayItem, YourDay } from "@/lib/your-day-api";
import { YourDayCard } from "./your-day";

const sample: DayItem = {
  key: "record:123",
  kind: "today",
  label: "Send offer",
  href: "/tables/a?record=123",
  count: 1,
  mine: true,
  source: "user",
  status: null,
  due_at: "2026-12-10T08:00:00Z",
  ended_at: null,
  revision: 1,
  mentioned: true,
};
const day: YourDay = {
  generated_at: "2026-12-10T07:00:00Z",
  state: "written",
  read: false,
  summary: "Review your offer",
  reply_agent_id: "a",
  items: [
    sample,
    {
      ...sample,
      key: "dispute",
      label: "",
      kind: "dispute",
      href: "/settings/memory",
      mentioned: false,
    },
  ],
  incomplete: [],
};
const state = vi.hoisted(() => ({
  entry: null as YourDay | null,
  fetchError: null as Error | null,
  refetch: vi.fn(),
  mark: vi.fn(),
  push: vi.fn(),
  error: vi.fn(),
}));
vi.mock("@/hooks/use-your-day", () => ({
  useYourDay: () => ({
    entry: state.entry,
    refetch: state.refetch,
    error: state.fetchError,
    read: { mutate: state.mark, isPending: false },
  }),
}));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push: state.push }) }));
vi.mock("sonner", () => ({ toast: { error: state.error } }));
beforeEach(() => {
  vi.clearAllMocks();
  state.entry = day;
  state.fetchError = null;
  state.refetch.mockResolvedValue({ data: day });
  useAgenticOSAskStore.setState({ request: null });
});

it("offers a retry without showing the cached edition after a failed read", async () => {
  state.fetchError = new Error("offline");
  render(<YourDayCard />);
  expect(screen.getByRole("alert")).toHaveTextContent("Your day");
  expect(screen.queryByText("Review your offer")).toBeNull();
  expect(screen.queryByRole("link")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.refetch).toHaveBeenCalledOnce();
});

it("refuses a private draft if the access check fails with cached data", async () => {
  state.refetch.mockResolvedValue({ data: day, error: new Error("offline") });
  render(<YourDayCard />);
  await userEvent.click(screen.getByRole("button", { name: /Discuss/ }));
  expect(state.error).toHaveBeenCalledOnce();
  expect(useAgenticOSAskStore.getState().request).toBeNull();
  expect(state.push).not.toHaveBeenCalled();
});

it("keeps decision links separate from the edition acknowledgement", async () => {
  render(<YourDayCard />);
  expect(screen.getByText("Review your offer")).toBeVisible();
  expect(screen.getByRole("link", { name: /Send offer/ })).toHaveAttribute("href", sample.href);
  expect(screen.getByRole("link", { name: /Memory conflicts/ })).toHaveAttribute(
    "href",
    "/settings/memory",
  );
  expect(screen.getAllByRole("button", { name: /Discuss/ })).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "Mark as read" }));
  expect(state.mark).toHaveBeenCalledWith(day.generated_at);
  expect(state.push).not.toHaveBeenCalled();
});
it("checks access before putting only the chosen item in an unsent private draft", async () => {
  render(<YourDayCard />);
  await userEvent.click(screen.getByRole("button", { name: /Discuss/ }));
  const request = useAgenticOSAskStore.getState().request;
  expect(request?.text).toContain("Send offer");
  expect(request?.text).not.toContain("Review your offer");
  expect(request?.privateAgent).toBe("a");
  expect(state.push).toHaveBeenCalledWith(
    `/chat?new=day-${request?.id}&dayDraft=${request?.id}&with=a`,
  );
  expect(state.mark).not.toHaveBeenCalled();
});
it("discards a stale item instead of quoting it after access changes", async () => {
  state.refetch.mockResolvedValue({ data: null });
  render(<YourDayCard />);
  await userEvent.click(screen.getByRole("button", { name: /Discuss/ }));
  expect(useAgenticOSAskStore.getState().request).toBeNull();
  expect(state.error).toHaveBeenCalled();
  expect(state.push).not.toHaveBeenCalled();
});
it("distinguishes partial sources, read editions and quiet days", async () => {
  state.entry = {
    ...day,
    read: true,
    summary: null,
    state: "changed",
    incomplete: ["tables"],
    items: Array.from({ length: 5 }, (_, i) => ({ ...sample, key: String(i) })),
  };
  const view = render(<YourDayCard />);
  expect(screen.queryByText("Mark as read")).toBeNull();
  expect(screen.getByText(/incomplete/)).toBeVisible();
  expect(screen.getAllByRole("link")).toHaveLength(4);
  await userEvent.click(screen.getByRole("button", { name: /Show all/ }));
  expect(screen.getAllByRole("link")).toHaveLength(5);
  state.entry = null;
  view.rerender(<YourDayCard />);
  expect(view.container).toBeEmptyDOMElement();
});

it("groups failed runs in priority order and retains the original links", async () => {
  state.entry = {
    ...day,
    incomplete: ["runs", "questions"],
    items: [
      {
        ...sample,
        key: "run:a",
        href: "/runs?run=a",
        kind: "failed",
        label: "Scheduler",
        source: "agent",
        ended_at: "2026-12-10T07:11:00Z",
        due_at: null,
      },
      sample,
      {
        ...sample,
        key: "run:b",
        href: "/workflows/b/runs/c",
        kind: "failed",
        label: "Export",
        source: "workflow",
        due_at: null,
      },
    ],
  };
  render(<YourDayCard />);
  expect(screen.getByText(/incomplete/)).toHaveTextContent("Runs, Questions");
  expect(screen.getByRole("link", { name: /Send offer/ })).toBeVisible();
  const summary = screen.getByText("Failed runs", { selector: "summary" });
  expect(summary.closest("details")).not.toHaveAttribute("open");
  await userEvent.click(summary);
  expect(summary.closest("details")).toHaveAttribute("open");
  expect(screen.getByRole("link", { name: /Scheduler/ })).toHaveAttribute("href", "/runs?run=a");
  expect(screen.getByRole("link", { name: /Export/ })).toHaveAttribute(
    "href",
    "/workflows/b/runs/c",
  );
  expect(screen.getByRole("link", { name: /Scheduler/ }).querySelector("time")).toHaveAttribute(
    "datetime",
    "2026-12-10T07:11:00Z",
  );
});

it("refuses a stale draft when a queue count changes or access switches to a routine link", async () => {
  render(<YourDayCard />);
  for (const update of [{ count: 2 }, { href: "/routines?routine=a" }, { kind: "assigned" }]) {
    state.refetch.mockResolvedValue({ data: { ...day, items: [{ ...sample, ...update }] } });
    await userEvent.click(screen.getByRole("button", { name: /Discuss/ }));
    expect(state.push).not.toHaveBeenCalled();
  }
  expect(state.error).toHaveBeenCalledTimes(3);
});

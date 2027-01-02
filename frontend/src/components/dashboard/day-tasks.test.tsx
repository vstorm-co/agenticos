import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CalendarLayerItem } from "@/types/tables";
import { AddTask, DayTasks } from "./day-tasks";

const api = vi.hoisted(() => ({
  update: vi.fn(),
  get: vi.fn(),
  create: { mutate: vi.fn(), isPending: false, isError: false },
}));
vi.mock("@/hooks/use-durable-tasks", () => ({
  useDurableTasks: () => ({ update: { mutateAsync: api.update }, create: api.create }),
}));
vi.mock("@/lib/tasks-api", async (original) => ({
  ...(await original<object>()),
  getDurableTask: api.get,
}));
vi.mock("@/stores", () => ({
  useAuthStore: (pick: (state: { user: { id: string } }) => unknown) =>
    pick({ user: { id: "me" } }),
}));

const NOW = new Date(2026, 11, 29, 12);
const TASKS = [
  { id: "x", title: "Send it", start: "2026-12-29", table_id: "tb", record_id: "r" },
  { id: "y", title: "Read it", start: "2026-12-31T10:00:00Z", table_id: null, record_id: null },
] as unknown as CalendarLayerItem[];

const show = (editable = true) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DayTasks tasks={TASKS} now={NOW} editable={editable} />
    </QueryClientProvider>,
  );

beforeEach(() => {
  api.update.mockReset().mockResolvedValue({});
  api.get.mockReset().mockResolvedValue({ id: "r", status: "in_progress", revision: 3 });
  api.create.mutate.mockReset();
  api.create.isPending = false;
});

describe("the day's tasks", () => {
  it("names each with its day and opens it", () => {
    show();
    expect(screen.getByRole("link", { name: "Send it" })).toHaveAttribute(
      "href",
      "/tables/tb/records/r",
    );
    expect(screen.getByText("Today")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Read it" })).toHaveAttribute("href", "/tables");
    expect(screen.getByText("Dec 31")).toBeInTheDocument();
  });

  it("ticks one off, keeps it in its place, and puts it back as it was", async () => {
    const { rerender } = show();
    const [box] = screen.getAllByRole("checkbox");
    await userEvent.click(box!);
    await waitFor(() => expect(screen.getAllByRole("checkbox")[0]).toBeChecked());
    expect(api.update).toHaveBeenLastCalledWith({
      task: expect.objectContaining({ revision: 3 }),
      status: "done",
    });

    // The server's next answer no longer holds it.
    rerender(
      <QueryClientProvider client={new QueryClient()}>
        <DayTasks tasks={TASKS.slice(1)} now={NOW} editable />
      </QueryClientProvider>,
    );
    expect(screen.getAllByRole("link")[0]).toHaveTextContent("Send it");

    await userEvent.click(screen.getAllByRole("checkbox")[0]!);
    await waitFor(() =>
      expect(api.update).toHaveBeenLastCalledWith({
        task: expect.anything(),
        status: "in_progress",
      }),
    );
  });

  it("cannot be ticked by a reader who may not edit, nor without its table", () => {
    const { unmount } = show();
    expect(screen.getAllByRole("checkbox")[1]).toBeDisabled();
    unmount();
    show(false);
    expect(screen.getAllByRole("checkbox")[0]).toBeDisabled();
  });
});

describe("adding a task", () => {
  it("takes a title and Enter, for oneself and due today, then waits for the next", async () => {
    api.create.mutate.mockImplementation((_task, { onSuccess }) => onSuccess());
    render(<AddTask />);
    await userEvent.click(screen.getByRole("button"));
    await userEvent.type(screen.getByRole("textbox"), "  Call Ann {Enter}");
    expect(api.create.mutate).toHaveBeenCalledWith(
      expect.objectContaining({ title: "Call Ann", assignee_user_id: "me", scope: "private" }),
      expect.anything(),
    );
    expect(screen.getByRole("textbox")).toHaveValue("");
    expect(screen.getByRole("textbox")).toHaveFocus();
  });

  it("makes nothing of an empty title, and closes on Escape or when left empty", async () => {
    render(<AddTask />);
    await userEvent.click(screen.getByRole("button"));
    await userEvent.type(screen.getByRole("textbox"), " {Enter}");
    expect(api.create.mutate).not.toHaveBeenCalled();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button"));
    await userEvent.tab();
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});

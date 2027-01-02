import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ConversationTask } from "@/hooks/use-conversation-tasks";
import WorkPage from "./page";
const state = vi.hoisted(() => ({ can: true, stop: vi.fn() }));
const task = (id: string, status: ConversationTask["status"]): ConversationTask => ({
  id,
  title: `Task ${id}`,
  status,
  conversation_id: `chat/${id}`,
  source_conversation_id: "source",
  agent_id: "agent",
  delivery: "pending",
  run_id: null,
  return_run_id: null,
  outcome: status === "completed" ? "Research result" : null,
  created_at: "2026-11-04T12:00:00Z",
});
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => state.can }) }));
vi.mock("@/hooks/use-conversation-tasks", async (original) => ({
  ...(await original<typeof import("@/hooks/use-conversation-tasks")>()),
  useConversationTasks: () => ({
    data: [task("active", "running"), task("done", "completed")],
    isPending: false,
    error: null,
    stop: { isPending: false, mutate: state.stop },
  }),
}));
function mount() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <WorkPage />
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  state.can = true;
  state.stop.mockClear();
});
afterEach(() => vi.restoreAllMocks());

describe("WorkPage", () => {
  it("shows the tasks under way apart from what came back, and stops one", () => {
    mount();
    const active = within(screen.getByRole("region", { name: "In progress" }));
    const finished = within(screen.getByRole("region", { name: "Finished" }));
    expect(active.getByRole("link", { name: "Task active" })).toHaveAttribute(
      "href",
      "/chat?id=chat%2Factive",
    );
    expect(active.queryByText("Task done")).toBeNull();
    expect(finished.getByRole("link", { name: "Task done" })).toBeVisible();
    expect(finished.getByText("Research result")).toBeVisible();
    fireEvent.click(active.getByRole("button", { name: /Stop.*Task active/ }));
    expect(state.stop).toHaveBeenCalledWith("active");
  });
  it("hides routine management from members without agent access", () => {
    state.can = false;
    mount();
    expect(screen.queryByRole("link", { name: /Routines/ })).toBeNull();
  });
});

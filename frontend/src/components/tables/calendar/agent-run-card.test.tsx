import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient, ApiError } from "@/lib/api-client";
import type { DurableTask } from "@/lib/tasks-api";
import type { CalendarAgentRun } from "@/types/tables";

import { AgentRunCard } from "./agent-run-card";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const RUN: CalendarAgentRun = {
  trigger_id: "tr1",
  agent_id: "ag1",
  agent_name: "Nora",
  agent_slug: null,
  agent_has_avatar: false,
  agent_avatar_color: 2,
  one_shot: false,
  expected_seconds: null,
  task_id: null,
  task_table_id: null,
  can_run: false,
  can_move: false,
};

const TASK = {
  id: "task1",
  title: "Prepare the report",
  description: null,
  status: "todo",
  assignee_user_id: null,
  assignee_agent_id: "ag1",
  next_actor: "agent",
  start_at: "2026-12-12T08:00:00Z",
  due_at: null,
  revision: 7,
} as unknown as DurableTask;

let client: QueryClient;
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function renderCard(run: Partial<CalendarAgentRun> = {}) {
  render(
    <AgentRunCard
      run={{ ...RUN, ...run }}
      at="2026-12-12T08:00:00Z"
      title="Prepare the report"
      tableId="t1"
    />,
    { wrapper },
  );
}

describe("AgentRunCard", () => {
  beforeEach(() => {
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    vi.mocked(apiClient.get).mockReset();
    vi.mocked(apiClient.put).mockReset();
    vi.mocked(apiClient.post).mockReset();
    vi.mocked(toast.error).mockReset();
    vi.mocked(toast.success).mockReset();
  });

  it("names a routine and offers only the routines page to a viewer who cannot act", () => {
    renderCard();
    expect(screen.getByText("Repeats on a schedule")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open routines" })).toHaveAttribute(
      "href",
      "/routines",
    );
    expect(screen.queryByRole("button", { name: "Run now" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Move" })).toBeNull();
    expect(screen.queryByText(/about/)).toBeNull();
  });

  it("names a one-off run", () => {
    renderCard({ one_shot: true, expected_seconds: 20 });
    expect(screen.getByText("Runs once")).toBeInTheDocument();
    expect(screen.getByText(/about 1 min/)).toBeInTheDocument();
  });

  it("says why Run now was refused", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(403, "Not yours"));
    renderCard({ can_run: true });
    await userEvent.click(screen.getByRole("button", { name: "Run now" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("confirms a started run", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({});
    renderCard({ can_run: true });
    await userEvent.click(screen.getByRole("button", { name: "Run now" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Run started."));
  });

  it("moves a task's work by changing the task's start against its revision", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(TASK);
    vi.mocked(apiClient.put).mockResolvedValue({ ...TASK, revision: 8 });
    const invalidate = vi.spyOn(client, "invalidateQueries");
    renderCard({ task_id: "task1", task_table_id: "board", can_move: true });
    expect(screen.getByText("Scheduled work on a task")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the task" })).toHaveAttribute(
      "href",
      "/tables/board?record=task1",
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Move" }));
    const input = screen.getByLabelText("New start");
    await user.clear(input);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.type(input, "2026-12-14T10:30");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(apiClient.put).toHaveBeenCalled());
    const [url, body] = vi.mocked(apiClient.put).mock.calls[0]!;
    expect(url).toBe("/tasks/task1");
    expect(body).toMatchObject({
      status: "todo",
      expected_revision: 7,
      start_at: new Date(2026, 11, 14, 10, 30).toISOString(),
    });
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Moved."));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["tables", "t1", "records"] });
    expect(screen.queryByLabelText("New start")).toBeNull();
  });

  it("keeps the new start open when the move is refused", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(404, "Task not found"));
    renderCard({ task_id: "task1", task_table_id: "board", can_move: true });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Move" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.getByLabelText("New start")).toBeInTheDocument();
  });
});

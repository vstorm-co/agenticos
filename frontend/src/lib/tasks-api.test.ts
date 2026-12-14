import { expect, it, vi } from "vitest";
import { apiClient } from "./api-client";
import { getDurableTask, listDurableTasks, moveDurableTask, type DurableTask } from "./tasks-api";
vi.mock("./api-client", () => ({ apiClient: { get: vi.fn(), put: vi.fn() } }));
it("reads the selected task table's next page and forwards cancellation", async () => {
  const controller = new AbortController();
  const page = { items: [], has_more: false };
  vi.mocked(apiClient.get).mockResolvedValue(page);
  expect(await listDurableTasks("private-board", 50, controller.signal)).toBe(page);
  expect(apiClient.get).toHaveBeenCalledWith("/tasks", {
    signal: controller.signal,
    params: { table_id: "private-board", skip: "50", limit: "50" },
  });
});

it("moves a task's start, sending the rest of it as it is, and reads one task", async () => {
  const task = {
    id: "k1",
    title: "Ship",
    description: null,
    status: "todo",
    assignee_user_id: null,
    assignee_agent_id: "a1",
    next_actor: "agent",
    start_at: "2026-12-09T09:00:00Z",
    due_at: null,
    revision: 4,
  } as unknown as DurableTask;
  vi.mocked(apiClient.put).mockResolvedValue(task);
  vi.mocked(apiClient.get).mockResolvedValue(task);
  const controller = new AbortController();

  await moveDurableTask(task, "2026-12-10T09:00:00Z");
  await getDurableTask("k1", controller.signal);

  expect(apiClient.put).toHaveBeenCalledWith("/tasks/k1", {
    title: "Ship",
    description: null,
    status: "todo",
    assignee_user_id: null,
    assignee_agent_id: "a1",
    next_actor: "agent",
    start_at: "2026-12-10T09:00:00Z",
    due_at: null,
    expected_revision: 4,
  });
  expect(apiClient.get).toHaveBeenLastCalledWith("/tasks/k1", { signal: controller.signal });
});

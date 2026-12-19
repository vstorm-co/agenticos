import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  useAppTask,
  useAppTaskActions,
  useAppTasks,
  useOpenAppTask,
  useProjectTasks,
  useRefreshAppTask,
} from "./use-app-tasks";
import * as api from "@/lib/app-tasks-api";
import * as projects from "@/lib/projects-api";
import { qk } from "@/lib/query-keys";
import { appTaskFixture, appTaskRunFixture } from "@/test-utils/app-task";
import type { Project } from "@/types/projects";

/** How the console reads and changes App tasks (#3712). */

afterEach(() => {
  vi.restoreAllMocks();
});

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, invalidate, wrapper };
}

describe("reading tasks", () => {
  it("lists an App's tasks by the trimmed search, and a Project's by its filters", async () => {
    const task = appTaskFixture();
    const listApp = vi.spyOn(api, "listAppTasks").mockResolvedValue({ items: [task], total: 7 });
    const listProject = vi
      .spyOn(api, "listProjectTasks")
      .mockResolvedValue({ items: [task], total: 1 });
    const { wrapper } = setup();
    const app = renderHook(() => useAppTasks("a1", "  acme "), { wrapper });
    await waitFor(() => expect(app.result.current.total).toBe(7));
    expect(listApp).toHaveBeenCalledWith("a1", { q: "acme", limit: 20 });

    const filters = {
      statuses: [],
      workflowId: null,
      since: null,
      until: null,
      skip: 0,
      limit: 20,
    };
    const project = renderHook(() => useProjectTasks("p1", filters), { wrapper });
    await waitFor(() => expect(project.result.current.tasks).toEqual([task]));
    expect(listProject).toHaveBeenCalledWith("p1", filters);
  });

  it("reads nothing before a task is named, and keeps reading one whose work moves", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const get = vi
        .spyOn(api, "getAppTask")
        .mockResolvedValueOnce(appTaskFixture({ status: "running" }))
        .mockResolvedValue(appTaskFixture({ status: "completed" }));
      const { wrapper } = setup();
      const none = renderHook(() => useAppTask(null), { wrapper });
      expect(none.result.current).toMatchObject({ task: null, isLoading: false });

      const one = renderHook(() => useAppTask("t1"), { wrapper });
      await waitFor(() => expect(one.result.current.task?.status).toBe("running"));
      await act(() => vi.advanceTimersByTimeAsync(3100));
      await waitFor(() => expect(one.result.current.task?.status).toBe("completed"));
      expect(get).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });
  it.each(["delivered", "failed"] as const)(
    "polls a completed task until its delivery is %s",
    async (delivery) => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      try {
        const get = vi
          .spyOn(api, "getAppTask")
          .mockResolvedValueOnce(
            appTaskFixture({ status: "completed", runs: [appTaskRunFixture()] }),
          )
          .mockResolvedValue(
            appTaskFixture({ status: "completed", runs: [appTaskRunFixture({ delivery })] }),
          );
        const { wrapper } = setup();
        const { result } = renderHook(() => useAppTask("t1"), { wrapper });

        await waitFor(() => expect(result.current.task?.runs[0]?.delivery).toBeNull());
        await act(() => vi.advanceTimersByTimeAsync(3100));
        await waitFor(() => expect(result.current.task?.runs[0]?.delivery).toBe(delivery));
        await act(() => vi.advanceTimersByTimeAsync(6100));
        expect(get).toHaveBeenCalledTimes(2);
      } finally {
        vi.useRealTimers();
      }
    },
  );
});

describe("the task an App's page opens", () => {
  it("is this App's task, named with its Project", async () => {
    vi.spyOn(api, "getAppTask").mockResolvedValue(appTaskFixture());
    vi.spyOn(projects, "getProject").mockResolvedValue({ name: "Legal" } as Project);
    const { wrapper } = setup();
    const { result } = renderHook(() => useOpenAppTask("a1", "t1"), { wrapper });
    await waitFor(() => expect(result.current.open?.projectName).toBe("Legal"));
    expect(result.current.missing).toBe(false);
  });

  it("is missing when it belongs to another App, or cannot be read", async () => {
    vi.spyOn(api, "getAppTask")
      .mockResolvedValueOnce(appTaskFixture({ project_id: null }))
      .mockRejectedValueOnce(new Error("not found"));
    const { wrapper } = setup();
    const other = renderHook(() => useOpenAppTask("another-app", "t1"), { wrapper });
    await waitFor(() => expect(other.result.current.missing).toBe(true));
    expect(other.result.current.open).toBeNull();

    const gone = renderHook(() => useOpenAppTask("a1", "t2"), { wrapper });
    await waitFor(() => expect(gone.result.current.missing).toBe(true));
  });
});

describe("changing a task", () => {
  it("stores what each change answers and reads its lists and its Project's files again", async () => {
    const task = appTaskFixture();
    const personal = appTaskFixture({ project_id: null });
    vi.spyOn(api, "createAppTask").mockResolvedValue(task);
    vi.spyOn(api, "saveAppTaskState").mockResolvedValue(task);
    vi.spyOn(api, "uploadAppTaskInput").mockResolvedValue({} as never);
    vi.spyOn(api, "chooseAppTaskInput").mockResolvedValue({} as never);
    vi.spyOn(api, "removeAppTaskInput").mockResolvedValue(undefined);
    vi.spyOn(api, "deleteAppTaskDeliverable").mockResolvedValue(undefined);
    vi.spyOn(api, "deleteAppTask").mockResolvedValue(undefined);
    vi.spyOn(api, "redeliverAppTaskRun").mockResolvedValue(task);
    const { client, invalidate, wrapper } = setup();
    const { result } = renderHook(() => useAppTaskActions(), { wrapper });
    const file = new File(["x"], "x.pdf");

    await act(async () => {
      await result.current.create.mutateAsync({
        artifactId: "a1",
        title: "ACME",
        destination: { kind: "personal" },
      });
      await result.current.saveState.mutateAsync({
        taskId: "t1",
        state: {},
        version: 1,
        confirmed: false,
      });
      await result.current.upload.mutateAsync({ task, field: "source", file });
      await result.current.choose.mutateAsync({
        task,
        field: "source",
        projectId: "p1",
        path: "a",
      });
      await result.current.removeInput.mutateAsync({ task: personal, fileId: "f1" });
      await result.current.removeDeliverable.mutateAsync({ task, fileId: "f2" });
      await result.current.redeliver.mutateAsync({ taskId: "t1", runId: "r1" });
    });
    expect(client.getQueryData(qk.appTasks.detail("t1"))).toEqual(task);
    expect(api.uploadAppTaskInput).toHaveBeenCalledWith("t1", "source", file);
    expect(api.chooseAppTaskInput).toHaveBeenCalledWith("t1", "source", "p1", "a");
    expect(api.removeAppTaskInput).toHaveBeenCalledWith("t1", "f1");
    expect(api.deleteAppTaskDeliverable).toHaveBeenCalledWith("t1", "f2");
    expect(api.redeliverAppTaskRun).toHaveBeenCalledWith("t1", "r1");
    const keys = invalidate.mock.calls.map((call) => call[0]?.queryKey);
    expect(keys).toContainEqual(qk.appTasks.all());
    expect(keys).toContainEqual(qk.projects.files("p1"));

    await act(async () => {
      await result.current.remove.mutateAsync(task);
    });
    expect(api.deleteAppTask).toHaveBeenCalledWith("t1");
    expect(client.getQueryData(qk.appTasks.detail("t1"))).toBeUndefined();
  });

  it("reads a task again after one of its runs moved", () => {
    const { invalidate, wrapper } = setup();
    const { result } = renderHook(() => useRefreshAppTask(), { wrapper });
    result.current("t1");
    expect(invalidate).toHaveBeenCalledWith({ queryKey: qk.appTasks.detail("t1") });
  });
});

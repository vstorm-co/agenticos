import { afterEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "./api-client";
import {
  chooseAppTaskInput,
  createAppTask,
  deleteAppTask,
  deleteAppTaskDeliverable,
  getAppTask,
  listAppTaskFiles,
  listAppTasks,
  listProjectTasks,
  readAppTaskBytes,
  readAppTaskText,
  redeliverAppTaskRun,
  removeAppTaskInput,
  saveAppTaskState,
  uploadAppTaskInput,
} from "./app-tasks-api";

/** Where each App task call goes, and what it sends (#3712). */

afterEach(() => {
  vi.restoreAllMocks();
});

describe("an App's tasks", () => {
  it("lists them, searching by title only when asked", async () => {
    const get = vi.spyOn(apiClient, "get").mockResolvedValue({ items: [], total: 0 });
    await listAppTasks("a1", { q: "", limit: 8 });
    await listAppTasks("a1", { q: "acme quote", limit: 8 });
    expect(get.mock.calls.map((call) => call[0])).toEqual([
      "/apps/a1/tasks?limit=8",
      "/apps/a1/tasks?limit=8&q=acme+quote",
    ]);
  });

  it("creates, reads, saves and deletes one", async () => {
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({});
    const get = vi.spyOn(apiClient, "get").mockResolvedValue({});
    const put = vi.spyOn(apiClient, "put").mockResolvedValue({});
    const remove = vi.spyOn(apiClient, "delete").mockResolvedValue(undefined);
    await createAppTask("a1", "ACME", { kind: "personal" });
    await getAppTask("t1");
    await saveAppTaskState("t1", { step: 2 }, 3, true);
    await deleteAppTask("t1");
    expect(post).toHaveBeenCalledWith("/apps/a1/tasks", {
      title: "ACME",
      destination: { kind: "personal" },
    });
    expect(get).toHaveBeenCalledWith("/app-tasks/t1");
    expect(put).toHaveBeenCalledWith("/app-tasks/t1/state", {
      state: { step: 2 },
      version: 3,
      confirmed: true,
    });
    expect(remove).toHaveBeenCalledWith("/app-tasks/t1");
  });
});

describe("a task's files", () => {
  it("uploads one, chooses one from a Project and removes inputs and results", async () => {
    const upload = vi.spyOn(apiClient, "upload").mockResolvedValue({});
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({});
    const remove = vi.spyOn(apiClient, "delete").mockResolvedValue(undefined);
    const file = new File(["%PDF"], "quote.pdf");
    await uploadAppTaskInput("t1", "source", file);
    await chooseAppTaskInput("t1", "source", "p1", "quotes/acme.pdf");
    await removeAppTaskInput("t1", "f1");
    await deleteAppTaskDeliverable("t1", "f2");

    const [path, form] = upload.mock.calls[0] ?? [];
    expect(path).toBe("/app-tasks/t1/inputs");
    expect((form as FormData).get("file")).toBe(file);
    expect((form as FormData).get("field")).toBe("source");
    expect(post).toHaveBeenCalledWith("/app-tasks/t1/inputs/from-project", {
      field: "source",
      project_id: "p1",
      path: "quotes/acme.pdf",
    });
    expect(remove.mock.calls.map((call) => call[0])).toEqual([
      "/app-tasks/t1/inputs/f1",
      "/app-tasks/t1/deliverables/f2",
    ]);
  });

  it("saves a run's results again", async () => {
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({});
    await redeliverAppTaskRun("t1", "r1");
    expect(post).toHaveBeenCalledWith("/app-tasks/t1/runs/r1/deliver");
    await redeliverAppTaskRun("t1", "r1", "Product A");
    expect(post).toHaveBeenLastCalledWith("/app-tasks/t1/runs/r1/deliver", {
      group_name: "Product A",
    });
  });

  it("lists a personal task's files and reads one, as bytes, a download or text", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue({ entries: [] });
    const raw = vi
      .spyOn(apiClient, "raw")
      .mockImplementation(async () => new Response("<p>hi</p>"));
    await listAppTaskFiles("t1");
    expect(apiClient.get).toHaveBeenCalledWith("/app-tasks/t1/files");

    await readAppTaskBytes("t1", "f1/summary.html");
    await readAppTaskBytes("t1", "f1/summary.html", { download: true });
    expect(await readAppTaskText("t1", "f1/style.css")).toEqual({
      content: "<p>hi</p>",
      truncated: false,
    });
    expect(raw.mock.calls.map((call) => call[0])).toEqual([
      "/app-tasks/t1/files/raw?path=f1%2Fsummary.html",
      "/app-tasks/t1/files/raw?path=f1%2Fsummary.html&download=true",
      "/app-tasks/t1/files/raw?path=f1%2Fstyle.css",
    ]);
  });
});

describe("a Project's tasks", () => {
  it("narrows by status, workflow and days, the last day included", async () => {
    const get = vi.spyOn(apiClient, "get").mockResolvedValue({ items: [], total: 0 });
    await listProjectTasks("p1", {
      statuses: ["failed", "completed"],
      workflowId: "w1",
      since: "2026-12-01",
      until: "2026-12-31",
      skip: 20,
      limit: 20,
    });
    await listProjectTasks("p1", {
      statuses: [],
      workflowId: null,
      since: null,
      until: null,
      skip: 0,
      limit: 20,
    });
    expect(get.mock.calls.map((call) => call[0])).toEqual([
      "/projects/p1/tasks?status=failed&status=completed&workflow_id=w1" +
        "&since=2026-12-01T00%3A00%3A00Z&until=2027-01-01T00%3A00%3A00.000Z&skip=20&limit=20",
      "/projects/p1/tasks?skip=0&limit=20",
    ]);
  });
});

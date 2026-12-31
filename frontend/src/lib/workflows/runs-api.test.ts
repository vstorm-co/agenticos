import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { saveBlob } from "@/lib/file-access";

import {
  answerWorkflowRunQuestions,
  listWorkflowRunQuestions,
  cancelWorkflowRun,
  editReplyExpectation,
  downloadWorkflowRunFile,
  getWorkflowRun,
  getWorkflowRunGraph,
  listWorkflowRunFiles,
  listWorkflowRunNodes,
  listRunHistory,
  listWorkflowRuns,
  resolveWorkflowRunStep,
  retryWorkflowRun,
  startWorkflowRun,
  stopStepAgent,
} from "./runs-api";
import { isRunRetryable, isRunTerminal } from "./types";

vi.mock("@/lib/file-access", () => ({ saveBlob: vi.fn() }));

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), raw: vi.fn() } };
});

beforeEach(() => vi.clearAllMocks());

describe("runs-api", () => {
  it("lists one workflow's runs", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    await listWorkflowRuns("wf");
    expect(apiClient.get).toHaveBeenCalledWith("/workflow-runs", {
      params: { workflow_id: "wf", limit: "100" },
    });
  });

  it("reads a run, its steps and the graph it executes", async () => {
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ id: "r" })
      .mockResolvedValueOnce({ items: [], total: 0 })
      .mockResolvedValueOnce({ graph: { entry_node_id: "a" } });
    await expect(getWorkflowRun("r")).resolves.toEqual({ id: "r" });
    await listWorkflowRunNodes("r");
    expect(apiClient.get).toHaveBeenLastCalledWith("/workflow-runs/r/nodes", {
      params: { skip: "0", limit: "500" },
    });
    await expect(getWorkflowRunGraph("r")).resolves.toEqual({ entry_node_id: "a" });
  });

  it("reads every page of a run's steps, and stops when the run has no more", async () => {
    const step = (id: string) => ({ id });
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: [step("a"), step("b")], total: 4 })
      .mockResolvedValueOnce({ items: [step("c")], total: 4 })
      .mockResolvedValueOnce({ items: [], total: 3 });

    const all = await listWorkflowRunNodes("r");

    expect(all).toEqual({ items: [step("a"), step("b"), step("c")], total: 4 });
    expect(vi.mocked(apiClient.get).mock.calls.map((call) => call[1])).toEqual([
      { params: { skip: "0", limit: "500" } },
      { params: { skip: "2", limit: "500" } },
      { params: { skip: "3", limit: "500" } },
    ]);
  });

  it("starts and cancels a run", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ id: "r" });
    await startWorkflowRun({ workflow_id: "wf", mode: "test", input: { a: 1 } });
    expect(apiClient.post).toHaveBeenCalledWith("/workflow-runs", {
      workflow_id: "wf",
      mode: "test",
      input: { a: 1 },
    });
    await cancelWorkflowRun("r");
    expect(apiClient.post).toHaveBeenLastCalledWith("/workflow-runs/r/cancel");
  });
});

describe("starting a run with files", () => {
  it("sends the start and each file, named by its field, in one request", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ id: "r" });
    const pdf = new File(["%PDF"], "c.pdf");
    const notes = [new File(["a"], "a.txt"), new File(["b"], "b.txt")];
    await startWorkflowRun({
      workflow_id: "wf",
      mode: "real",
      input: { note: "urgent" },
      files: { contract: [pdf], annexes: notes, empty: [] },
    });
    const [path, body] = vi.mocked(apiClient.post).mock.lastCall ?? [];
    expect(path).toBe("/workflow-runs/with-files");
    const form = body as FormData;
    expect(JSON.parse(String(form.get("start")))).toEqual({
      workflow_id: "wf",
      mode: "real",
      input: { note: "urgent" },
    });
    expect(form.getAll("fields")).toEqual(["contract", "annexes", "annexes"]);
    expect(form.getAll("files").map((file) => (file as File).name)).toEqual([
      "c.pdf",
      "a.txt",
      "b.txt",
    ]);
  });

  it("starts as JSON when no file was chosen", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ id: "r" });
    await startWorkflowRun({ workflow_id: "wf", files: { contract: [] } });
    expect(apiClient.post).toHaveBeenLastCalledWith("/workflow-runs", { workflow_id: "wf" });
  });
});

describe("a run history", () => {
  it("asks for one page, narrowed only by the filters that are set", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    await listRunHistory({ page: 0 });
    expect(apiClient.get).toHaveBeenLastCalledWith("/workflow-runs", {
      params: { skip: "0", limit: "25" },
    });
    await listRunHistory({
      workflowId: "wf",
      status: "failed",
      mode: "test",
      stepTest: false,
      triggeredBy: "webhook",
      createdAfter: "2026-09-29T12:00:00.000Z",
      page: 2,
    });
    expect(apiClient.get).toHaveBeenLastCalledWith("/workflow-runs", {
      params: {
        skip: "50",
        limit: "25",
        workflow_id: "wf",
        status: "failed",
        mode: "test",
        step_test: "false",
        triggered_by: "webhook",
        created_after: "2026-09-29T12:00:00.000Z",
      },
    });
  });

  it("sends live statuses as repeated query parameters", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    await listRunHistory({ workflowId: "wf", status: ["queued", "running"], page: 1 });
    expect(apiClient.get).toHaveBeenLastCalledWith("/workflow-runs", {
      params: [
        ["skip", "25"],
        ["limit", "25"],
        ["workflow_id", "wf"],
        ["status", "queued"],
        ["status", "running"],
      ],
    });
  });

  it("retries a run, and knows which runs can be", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ id: "r2" });
    await retryWorkflowRun("r");
    expect(apiClient.post).toHaveBeenLastCalledWith("/workflow-runs/r/retry");
    expect(isRunRetryable("failed")).toBe(true);
    expect(isRunRetryable("budget_exceeded")).toBe(true);
    expect(isRunRetryable("succeeded")).toBe(false);
  });
});

describe("a step that needs attention", () => {
  it("posts the choice to the step's rerun route", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ id: "r" });
    await resolveWorkflowRunStep("r", "n", "use_late_result");
    expect(apiClient.post).toHaveBeenLastCalledWith("/workflow-runs/r/steps/n/rerun", {
      choice: "use_late_result",
    });
  });
});

describe("stopping a step's agent", () => {
  it("posts to the step's stop route", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ id: "r" });
    await stopStepAgent("r", "n");
    expect(apiClient.post).toHaveBeenLastCalledWith("/workflow-runs/r/steps/n/stop");
  });
});

describe("a run's files", () => {
  it("lists them and saves one under its name, or its id when it has none", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [] });
    await listWorkflowRunFiles("r");
    expect(apiClient.get).toHaveBeenCalledWith("/workflow-runs/r/files");

    const blob = new Blob(["x"]);
    vi.mocked(apiClient.raw).mockResolvedValue({ blob: async () => blob } as Response);
    const file = {
      id: "f1",
      filename: "report.csv",
      content_type: "text/csv",
      byte_size: 1,
      producing_node_run_id: null,
      created_at: "2026-09-29T10:00:00Z",
    };
    await downloadWorkflowRunFile("r", file);
    expect(apiClient.raw).toHaveBeenCalledWith("/workflow-runs/r/files/f1");
    expect(saveBlob).toHaveBeenCalledWith(blob, "report.csv");
    await downloadWorkflowRunFile("r", { ...file, filename: null });
    expect(saveBlob).toHaveBeenLastCalledWith(blob, "f1");
  });
});

describe("isRunTerminal", () => {
  it("tells a run that ended from one still moving", () => {
    expect(isRunTerminal("succeeded")).toBe(true);
    expect(isRunTerminal("budget_exceeded")).toBe(true);
    expect(isRunTerminal("waiting_approval")).toBe(false);
  });
});

it("saves explicit reply criteria without allowing account replacement", async () => {
  const body = {
    thread_id: "thread",
    expected_sender: "a@example.com",
    not_before: "2026-11-03T10:00:00Z",
    deadline: "2026-11-04T10:00:00Z",
    anchor_message_id: null,
    paused: true,
    review_mailbox: false,
  };
  await editReplyExpectation("r", "n", body);
  expect(apiClient.put).toHaveBeenCalledWith("/workflow-runs/r/steps/n/reply-expectation", body);
});

it("reads authorized questions and posts answers to their original workflow step", async () => {
  vi.mocked(apiClient.get).mockResolvedValue([]);
  await expect(listWorkflowRunQuestions("r")).resolves.toEqual([]);
  expect(apiClient.get).toHaveBeenLastCalledWith("/workflow-runs/r/questions");
  const responses = { tool: [{ answer: "Draft it", skipped: false }] };
  vi.mocked(apiClient.post).mockResolvedValue({ id: "r", status: "running" });
  await answerWorkflowRunQuestions("r", "step", responses);
  expect(apiClient.post).toHaveBeenLastCalledWith("/workflow-runs/r/nodes/step/answers", {
    responses,
  });
  expect(isRunTerminal("waiting_for_user")).toBe(false);
});

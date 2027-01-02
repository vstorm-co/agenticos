import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import {
  archiveWorkflow,
  checkExpression,
  createWorkflow,
  exportWorkflow,
  importWorkflow,
  deleteWorkflow,
  setWorkflowActive,
  updateWorkflowSettings,
  unarchiveWorkflow,
  updateWorkflow,
  getNodeCatalog,
  getWorkflow,
  getWorkflowApprovalsSummary,
  getWorkflowStats,
  getWorkflowsSummary,
  listWorkflowRunDays,
  getWorkflowVersion,
  listWorkflowVersions,
  listWorkflowMcpConnections,
  listWorkflows,
  publishWorkflow,
  restoreWorkflowVersion,
  updateWorkflowDraft,
} from "./workflows-api";
import type { WorkflowDetail, WorkflowGraph } from "./types";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
  };
});

beforeEach(() => {
  vi.clearAllMocks();
});

const GRAPH: WorkflowGraph = {
  entry_node_id: "00000000-0000-0000-0000-000000000001",
  nodes: [],
  edges: [],
  bindings: [],
  scopes: [],
};

describe("workflows-api", () => {
  it("checks syntax without sending the sample or running the workflow", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ error: null });
    await expect(checkExpression("item.price * 2")).resolves.toEqual({ error: null });
    expect(apiClient.post).toHaveBeenCalledWith("/workflows/check-expression", {
      expression: "item.price * 2",
    });
  });
  it("fetches the node catalog", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    await expect(getNodeCatalog()).resolves.toEqual({ items: [], total: 0 });
    expect(apiClient.get).toHaveBeenCalledWith("/workflows/node-catalog");
  });

  it("lists workflows with no pagination params", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    await listWorkflows();
    expect(apiClient.get).toHaveBeenCalledWith("/workflows", undefined);
  });

  it("lists workflows with only a skip, defaulting the limit", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    await listWorkflows({ skip: 5 });
    expect(apiClient.get).toHaveBeenCalledWith("/workflows", {
      params: { skip: "5", limit: "50" },
    });
  });

  it("lists workflows with only a limit, defaulting the skip", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    await listWorkflows({ limit: 10 });
    expect(apiClient.get).toHaveBeenCalledWith("/workflows", {
      params: { skip: "0", limit: "10" },
    });
  });

  it("creates a workflow", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ id: "wf-1" });
    await createWorkflow({ name: "Nightly report" });
    expect(apiClient.post).toHaveBeenCalledWith("/workflows", { name: "Nightly report" });
  });

  it("exports a workflow and imports a file", async () => {
    await exportWorkflow("wf-1");
    expect(apiClient.get).toHaveBeenCalledWith("/workflows/wf-1/export");
    await importWorkflow({ name: "Leads" });
    expect(apiClient.post).toHaveBeenCalledWith("/workflows/import", { name: "Leads" });
  });

  it("reads a workflow's figures over a window", async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ runs: 1 });
    await getWorkflowStats("wf-1", 7);
    expect(apiClient.get).toHaveBeenCalledWith("/workflows/wf-1/stats", { params: { days: "7" } });
  });

  it("reads every workflow's summary over the days given", async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ runs: 1 });
    await getWorkflowsSummary("2026-10-01", "2026-10-07");
    expect(apiClient.get).toHaveBeenCalledWith("/workflows/summary", {
      params: { from: "2026-10-01", to: "2026-10-07" },
    });
  });

  it("reads how each workflow ran over the last days", async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ items: [] });
    await listWorkflowRunDays(30);
    expect(apiClient.get).toHaveBeenCalledWith("/workflows/run-days", { params: { days: "30" } });
  });

  it("reads every workflow's approval outcomes from the approvals route", async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ requests: 1 });
    await getWorkflowApprovalsSummary("2026-10-01", "2026-10-07");
    expect(apiClient.get).toHaveBeenCalledWith("/workflow-approvals/stats", {
      params: { from: "2026-10-01", to: "2026-10-07" },
    });
  });

  it("gets one workflow with its draft graph", async () => {
    const detail = { id: "wf-1", draft_graph: GRAPH } as unknown as WorkflowDetail;
    vi.mocked(apiClient.get).mockResolvedValue(detail);
    await expect(getWorkflow("wf-1")).resolves.toBe(detail);
    expect(apiClient.get).toHaveBeenCalledWith("/workflows/wf-1");
  });

  it("lists a workflow's versions", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [] });
    await listWorkflowVersions("wf-1");
    expect(apiClient.get).toHaveBeenCalledWith("/workflows/wf-1/versions");
  });

  it("fetches one version's frozen graph", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ id: "v1", version: 1, graph: GRAPH });
    await getWorkflowVersion("wf-1", "v1");
    expect(apiClient.get).toHaveBeenCalledWith("/workflows/wf-1/versions/v1");
  });

  it("updates the draft graph against the expected revision", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue({ id: "wf-1" });
    await updateWorkflowDraft("wf-1", { graph: GRAPH, expected_revision: 3 });
    expect(apiClient.patch).toHaveBeenCalledWith("/workflows/wf-1/draft", {
      graph: GRAPH,
      expected_revision: 3,
    });
  });

  it("publishes the draft", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ id: "v1", version: 1 });
    await publishWorkflow("wf-1", { note: "first", expected_revision: 3 });
    expect(apiClient.post).toHaveBeenCalledWith("/workflows/wf-1/publish", {
      note: "first",
      expected_revision: 3,
    });
  });

  it("restores a version to the draft against the draft's revision", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ id: "wf-1", draft_revision: 4 });
    await restoreWorkflowVersion("wf-1", "v-2", { expected_revision: 3 });
    expect(apiClient.post).toHaveBeenCalledWith("/workflows/wf-1/versions/v-2/restore", {
      expected_revision: 3,
    });
  });
});

const SETTINGS = {
  timezone: "Europe/Warsaw",
  default_deadline_seconds: 600,
  error_workflow_id: null,
  run_retention_days: 30,
  keep_succeeded_runs: false,
  max_concurrent_runs: null,
  run_budget_usd: null,
  monthly_budget_usd: null,
};

describe("managing a workflow", () => {
  it("renames, switches, archives, restores and deletes one", async () => {
    await updateWorkflow("wf", { tags: ["a"] });
    await setWorkflowActive("wf", false);
    await updateWorkflowSettings("wf", SETTINGS);
    await archiveWorkflow("wf");
    await unarchiveWorkflow("wf");
    await deleteWorkflow("wf");

    expect(apiClient.patch).toHaveBeenCalledWith("/workflows/wf", { tags: ["a"] });
    expect(apiClient.put).toHaveBeenCalledWith("/workflows/wf/active", { is_active: false });
    expect(apiClient.put).toHaveBeenCalledWith("/workflows/wf/settings", SETTINGS);
    expect(vi.mocked(apiClient.post).mock.calls).toEqual([
      ["/workflows/wf/archive"],
      ["/workflows/wf/unarchive"],
    ]);
    expect(apiClient.delete).toHaveBeenCalledWith("/workflows/wf");
  });
});

it("requests an older workflow-version metadata page by cursor", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ items: [], next_before: null });
  await listWorkflowVersions("wf-1", 7);
  expect(apiClient.get).toHaveBeenCalledWith("/workflows/wf-1/versions", {
    params: { before: "7" },
  });
});

it("lists only the connections the workflow editor may use", async () => {
  const items = [{ id: "notion", name: "Notion" }];
  vi.mocked(apiClient.get).mockResolvedValueOnce({ items });
  expect(await listWorkflowMcpConnections("wf")).toEqual(items);
  expect(apiClient.get).toHaveBeenCalledWith("/workflows/wf/mcp-connections");
});

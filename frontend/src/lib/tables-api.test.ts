import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  archiveTable,
  askForRecordDraft,
  createRecordComment,
  deleteRecordComment,
  dismissRecordCommentAnswer,
  getRecordLinkedFrom,
  getRunRequest,
  listRecordCommentAnswers,
  listRecordComments,
  listRecordRevisions,
  postRecordCommentAnswer,
  restoreRecordRevision,
  updateRecordComment,
  getTableAssignees,
  countRecords,
  uploadTableImage,
  discardTableImage,
  batchRefusal,
  createRecord,
  createRecords,
  createTable,
  deleteRecord,
  exportRecords,
  getRecord,
  getFillStatus,
  getTable,
  listSchemaVersions,
  listTables,
  listAllTables,
  listTablePins,
  listTableTemplates,
  previewSchema,
  queryRecords,
  replaceTablePins,
  searchTablePages,
  startFill,
  stopFill,
  unarchiveTable,
  updateRecord,
  updateSchema,
  updateTable,
} from "./tables-api";
import { apiClient } from "@/lib/api-client";
import { saveBlob } from "./file-access";

vi.mock("@/lib/api-client", () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
    raw: vi.fn(),
    upload: vi.fn(),
  },
}));
vi.mock("./file-access", () => ({ saveBlob: vi.fn() }));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("listTables", () => {
  it("builds no filter params for an empty query", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    await listTables();
    expect(apiClient.get).toHaveBeenCalledWith("/tables", { params: { skip: "0", limit: "50" } });
  });

  it("passes search and includeArchived through to the wire params", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    await listTables({ search: "ord", includeArchived: true, skip: 10, limit: 25 });
    expect(apiClient.get).toHaveBeenCalledWith("/tables", {
      params: { q: "ord", include_archived: "true", skip: "10", limit: "25" },
    });
  });

  it("passes sort through to the wire params when given", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    await listTables({ sort: "updated_at" });
    expect(apiClient.get).toHaveBeenCalledWith("/tables", {
      params: { sort: "updated_at", skip: "0", limit: "50" },
    });
  });
});

it("createTable posts to the collection route", async () => {
  vi.mocked(apiClient.post).mockResolvedValue({ id: "t1" });
  await createTable({ name: "Orders" });
  expect(apiClient.post).toHaveBeenCalledWith("/tables", { name: "Orders" });
});

it("getTable reads one table", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ id: "t1" });
  await getTable("t1");
  expect(apiClient.get).toHaveBeenCalledWith("/tables/t1");
});

it("listSchemaVersions reads a table's schema history", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ items: [] });
  await listSchemaVersions("t1");
  expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/schema-versions");
});

it("updateTable patches one table", async () => {
  vi.mocked(apiClient.patch).mockResolvedValue({ id: "t1" });
  await updateTable("t1", { name: "Renamed" });
  expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1", { name: "Renamed" });
});

it("archiveTable posts to the archive action", async () => {
  vi.mocked(apiClient.post).mockResolvedValue({ id: "t1" });
  await archiveTable("t1");
  expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/archive");
});

it("unarchiveTable posts to the unarchive action", async () => {
  vi.mocked(apiClient.post).mockResolvedValue({ id: "t1" });
  await unarchiveTable("t1");
  expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/unarchive");
});

it("updateSchema puts the full column list", async () => {
  vi.mocked(apiClient.put).mockResolvedValue({ id: "t1" });
  await updateSchema("t1", { expected_version: 1, columns: [] });
  expect(apiClient.put).toHaveBeenCalledWith("/tables/t1/schema", {
    expected_version: 1,
    columns: [],
  });
});

it("searchTablePages asks for pages by title, ten unless told otherwise", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ items: [] });
  await searchTablePages("plan");
  await searchTablePages("plan", 3);
  expect(apiClient.get).toHaveBeenCalledWith("/tables/pages", {
    params: { search: "plan", limit: "10" },
  });
  expect(apiClient.get).toHaveBeenLastCalledWith("/tables/pages", {
    params: { search: "plan", limit: "3" },
  });
});

it("lists the templates and the caller's pins, and replaces the pins in order", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ items: [] });
  vi.mocked(apiClient.put).mockResolvedValue({ items: [] });
  await listTableTemplates();
  await listTablePins();
  await replaceTablePins(["t2", "t1"]);
  expect(apiClient.get).toHaveBeenCalledWith("/tables/templates");
  expect(apiClient.get).toHaveBeenCalledWith("/tables/pins");
  expect(apiClient.put).toHaveBeenCalledWith("/tables/pins", { table_ids: ["t2", "t1"] });
});

it("reads and restores a record's history", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ items: [] });
  vi.mocked(apiClient.post).mockResolvedValue({ id: "r1" });
  await listRecordRevisions("t1", "r1");
  await restoreRecordRevision("t1", "r1", 3, 5);
  expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/records/r1/revisions?limit=50");
  expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/r1/revisions/3/restore", {
    expected_revision: 5,
  });
});

it("lists, writes, edits and deletes a record's comments", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ items: [], has_more: false });
  vi.mocked(apiClient.post).mockResolvedValue({});
  vi.mocked(apiClient.patch).mockResolvedValue({});
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
  const body = { body: "Looks right", mentions: [] };
  await listRecordComments("t1", "r1");
  await createRecordComment("t1", "r1", body);
  await updateRecordComment("t1", "r1", "c1", body);
  await deleteRecordComment("t1", "r1", "c1");
  expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/records/r1/comments?skip=0&limit=200");
  expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/r1/comments", body);
  expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/r1/comments/c1", body);
  expect(apiClient.delete).toHaveBeenCalledWith("/tables/t1/records/r1/comments/c1");
});

it("reads every page of a record's comments, not only the first 200", async () => {
  // Codex on #3959: a long thread lost its newest comments.
  vi.mocked(apiClient.get)
    .mockResolvedValueOnce({ items: [{ id: "c1" }], has_more: true })
    .mockResolvedValueOnce({ items: [{ id: "c2" }], has_more: false });
  const read = await listRecordComments("t1", "r1");
  expect(read).toEqual({ items: [{ id: "c1" }, { id: "c2" }], has_more: false });
  expect(apiClient.get).toHaveBeenLastCalledWith(
    "/tables/t1/records/r1/comments?skip=200&limit=200",
  );
});

it("lists, posts and dismisses the answers of agents asked in the comments", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ items: [] });
  vi.mocked(apiClient.post).mockResolvedValue({});
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
  await listRecordCommentAnswers("t1", "r1");
  await postRecordCommentAnswer("t1", "r1", "q1");
  await dismissRecordCommentAnswer("t1", "r1", "q2");
  expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/records/r1/comments/answers");
  expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/r1/comments/answers/q1");
  expect(apiClient.delete).toHaveBeenCalledWith("/tables/t1/records/r1/comments/answers/q2");
});

it("queues a draft, polls its run, and reads what links to a record", async () => {
  vi.mocked(apiClient.post).mockResolvedValue({ id: "q1" });
  vi.mocked(apiClient.get).mockResolvedValue({ id: "q1" });
  const draft = { agent_id: "a1", column_id: "c1", instruction: "Summarize" };
  await askForRecordDraft("t1", "r1", draft as Parameters<typeof askForRecordDraft>[2]);
  await getRunRequest("q1");
  await getRecordLinkedFrom("t1", "r1");
  expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/r1/drafts", draft);
  expect(apiClient.get).toHaveBeenCalledWith("/run-requests/q1");
  expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/records/r1/linked-from");
});

it("previewSchema posts the change it would make, and can be cancelled", async () => {
  vi.mocked(apiClient.post).mockResolvedValue({ columns: [] });
  const signal = new AbortController().signal;
  const change = { expected_version: 2, columns: [], time_zone: "Europe/Warsaw" };
  await expect(previewSchema("t1", change, signal)).resolves.toEqual({ columns: [] });
  expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/schema/preview", change, { signal });
});

it("starts, stops and reads a column's agent fill", async () => {
  await startFill("t1", "c1", { dry_run: true, refill: false });
  expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/columns/c1/fill", {
    dry_run: true,
    refill: false,
  });
  await stopFill("t1", "c1");
  expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/columns/c1/fill/stop", {});
  await getFillStatus("t1", "c1");
  expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/columns/c1/fill");
});

it("queryRecords posts the typed query", async () => {
  vi.mocked(apiClient.post).mockResolvedValue({ items: [], skip: 0, limit: 50, has_more: false });
  await queryRecords("t1", { filters: [], skip: 0, limit: 50 });
  expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/query", {
    filters: [],
    skip: 0,
    limit: 50,
  });
});

it("createRecord posts to the records collection", async () => {
  vi.mocked(apiClient.post).mockResolvedValue({ id: "r1" });
  await createRecord("t1", { values: {} });
  expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records", { values: {} });
});

it("getRecord reads one record", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ id: "r1" });
  await getRecord("t1", "r1");
  expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/records/r1");
});

it("updateRecord patches named cells with the expected revision", async () => {
  vi.mocked(apiClient.patch).mockResolvedValue({ id: "r1" });
  await updateRecord("t1", "r1", { expected_revision: 2, values: { c1: "x" } });
  expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/r1", {
    expected_revision: 2,
    values: { c1: "x" },
  });
});

it("deleteRecord sends the expected revision as a query param", async () => {
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
  await deleteRecord("t1", "r1", 3);
  expect(apiClient.delete).toHaveBeenCalledWith("/tables/t1/records/r1?expected_revision=3");
});

describe("bulk records", () => {
  it("creates a batch in one call", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ created: 1, failed: [] });

    await createRecords("t1", [{ values: {} }]);
    await createRecords("t1", [{ values: {} }], true);
    await createRecords("t1", [{ values: {} }], true, "2026-11-12T09:00:00Z");

    expect(apiClient.post).toHaveBeenNthCalledWith(1, "/tables/t1/records/batch", {
      records: [{ values: {} }],
      update_existing: false,
    });
    expect(apiClient.post).toHaveBeenNthCalledWith(2, "/tables/t1/records/batch", {
      records: [{ values: {} }],
      update_existing: true,
    });
    expect(apiClient.post).toHaveBeenNthCalledWith(3, "/tables/t1/records/batch", {
      records: [{ values: {} }],
      update_existing: true,
      as_of: "2026-11-12T09:00:00Z",
    });
  });

  it("saves an export under the name the server gives, or a plain one", async () => {
    const blob = new Blob(["a"]);
    const answer = (disposition: string | null) =>
      ({
        headers: new Headers(disposition ? { "content-disposition": disposition } : {}),
        blob: async () => blob,
      }) as unknown as Response;
    vi.mocked(apiClient.raw)
      .mockResolvedValueOnce(answer('attachment; filename="Orders.csv"'))
      .mockResolvedValueOnce(answer(null));

    await exportRecords("t1", { search: "ada" });
    await exportRecords("t1", {});

    expect(apiClient.raw).toHaveBeenCalledWith("/tables/t1/records/export", {
      method: "POST",
      body: { search: "ada" },
    });
    expect(vi.mocked(saveBlob).mock.calls).toEqual([
      [blob, "Orders.csv"],
      [blob, "table.csv"],
    ]);
  });
});

describe("batchRefusal", () => {
  it("is the error a single create would have thrown", () => {
    const error = batchRefusal({
      index: 0,
      code: "ALREADY_EXISTS",
      message: "Taken",
      details: null,
    });

    expect([error.status, error.code, error.message]).toEqual([422, "ALREADY_EXISTS", "Taken"]);
  });
});

it("pins the organization for a delayed record deletion", async () => {
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
  await deleteRecord("t1", "r1", 3, "org-a");
  expect(apiClient.delete).toHaveBeenCalledWith("/tables/t1/records/r1?expected_revision=3", {
    headers: { "X-Organization-Id": "org-a" },
  });
});

describe("listAllTables", () => {
  it("loads tables beyond the first page for complete resource pickers", async () => {
    const first = Array.from({ length: 100 }, (_, i) => ({ id: `t-${i}`, name: `Table ${i}` }));
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: first, total: 101 })
      .mockResolvedValueOnce({ items: [{ id: "t-last", name: "Last" }], total: 101 });
    const all = await listAllTables();
    expect(all).toHaveLength(101);
    expect(all.at(-1)?.id).toBe("t-last");
    expect(apiClient.get).toHaveBeenNthCalledWith(2, "/tables", {
      params: { skip: "100", limit: "100" },
    });
  });

  it("does not present a partial catalog as complete when another page fails", async () => {
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: [{ id: "t1" }], total: 2 })
      .mockRejectedValueOnce(new Error("second page failed"));
    await expect(listAllTables()).rejects.toThrow("second page failed");
  });

  it("stops on an empty page when tables were removed during paging", async () => {
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: [{ id: "t1" }], total: 2 })
      .mockResolvedValueOnce({ items: [], total: 2 });
    expect(await listAllTables()).toHaveLength(1);
  });
});

it("counts matching records and scopes image uploads and abandoned-image cleanup", async () => {
  await countRecords("table", { filters: [] });
  expect(apiClient.post).toHaveBeenCalledWith("/tables/table/records/count", { filters: [] });
  const file = new File(["png"], "clipboard.png", { type: "image/png" });
  vi.mocked(apiClient.upload).mockResolvedValueOnce({ id: "image", url: "/image" });
  expect(await uploadTableImage("table", file)).toEqual({ id: "image", url: "/image" });
  expect(apiClient.upload).toHaveBeenCalledWith("/tables/table/media", file);
  await discardTableImage("table", "image");
  expect(apiClient.delete).toHaveBeenCalledWith("/tables/table/media/image");
});

it("loads table-specific authorized assignees", async () => {
  vi.mocked(apiClient.get).mockResolvedValue([]);
  expect(await getTableAssignees("t1")).toEqual([]);
  expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/assignee-options");
});

it("listSchemaVersions requests only the needed version", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ items: [] });
  await listSchemaVersions("t1", 7);
  expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/schema-versions", {
    params: { version: "7" },
  });
});

import { beforeEach, describe, expect, it, vi } from "vitest";

import { fetchTableViewers, type TableViewer } from "./table-viewers-api";

const http = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: http }));

const ANNA: TableViewer = {
  user_id: "anna",
  name: "Anna Nowak",
  has_avatar: false,
  avatar_color: null,
  record_id: "rec-1",
  column_id: "col-1",
};

beforeEach(() => vi.clearAllMocks());

describe("fetchTableViewers", () => {
  it("reads who has the table open, and where in it", async () => {
    http.get.mockResolvedValue({
      items: [ANNA, { ...ANNA, user_id: "piotr", record_id: null, column_id: null }],
    });

    await expect(fetchTableViewers("t-1")).resolves.toEqual([
      ANNA,
      { ...ANNA, user_id: "piotr", record_id: null, column_id: null },
    ]);
    expect(http.get).toHaveBeenCalledWith("/tables/t-1/viewers");
  });

  it("keeps a table id from reaching another path", async () => {
    http.get.mockResolvedValue({ items: [] });

    await fetchTableViewers("../agents");

    expect(http.get).toHaveBeenCalledWith("/tables/..%2Fagents/viewers");
  });

  it("refuses an answer that is not a list of people", async () => {
    http.get.mockResolvedValue({ items: [{ user_id: "anna" }] });

    await expect(fetchTableViewers("t-1")).rejects.toThrow();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { CellMeta, ColumnDef, RecordRead } from "@/types/tables";

import { CellReviewSheet } from "./cell-review-sheet";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn() } };
});

const name: ColumnDef = {
  id: "c1",
  label: "Customer",
  type: "text",
  nullable: true,
  default: null,
  options: [],
  archived: false,
};
const city: ColumnDef = { ...name, id: "c2", label: "City" };

function meta(state: CellMeta["state"], overrides: Partial<CellMeta> = {}): CellMeta {
  return {
    state,
    agent_id: "a1",
    run_id: null,
    fill_id: "f1",
    sources: [],
    note: null,
    filled_at: "2026-12-09T10:00:00Z",
    ...overrides,
  };
}

function record(id: string, values: RecordRead["values"], cell: CellMeta): RecordRead {
  return {
    id,
    table_id: "t1",
    external_id: null,
    schema_version: 1,
    values,
    revision: 2,
    created_at: "2026-12-01T00:00:00Z",
    cell_meta: { c2: cell },
  };
}

const unsure = record(
  "r1",
  { c1: "Acme", c2: "Gdańsk" },
  meta("needs_review", {
    note: "Two offices on the page",
    sources: [{ title: "Acme contact", url: "https://acme.example/contact" }],
  }),
);
const failed = record("r2", { c1: "Beta" }, meta("failed", { note: "No site found" }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function sheet(
  canEdit = true,
  {
    column = city,
    columns = [name, city],
  }: { column?: ColumnDef | null; columns?: ColumnDef[] } = {},
) {
  const onOpenRecord = vi.fn();
  const onOpenChange = vi.fn();
  render(
    <CellReviewSheet
      tableId="t1"
      column={column}
      columns={columns}
      canEdit={canEdit}
      onOpenChange={onOpenChange}
      onOpenRecord={onOpenRecord}
    />,
    { wrapper },
  );
  return { onOpenRecord, onOpenChange };
}

beforeEach(() => {
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.post).mockReset();
});

describe("CellReviewSheet", () => {
  it("lists the cells waiting on a person with why and where from, and keeps one", async () => {
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: [unsure, failed], skip: 0, limit: 50, has_more: false })
      .mockResolvedValue({ items: [failed], skip: 0, limit: 50, has_more: false });
    vi.mocked(apiClient.post).mockResolvedValue(unsure);
    sheet();

    const first = await screen.findByText("Acme");
    const item = first.closest("li") as HTMLElement;
    expect(within(item).getByText("Gdańsk")).toBeInTheDocument();
    expect(within(item).getByText("Two offices on the page")).toBeInTheDocument();
    expect(within(item).getByRole("link", { name: /Acme contact/ })).toHaveAttribute(
      "href",
      "https://acme.example/contact",
    );
    expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/columns/c2/fill/review?skip=0&limit=50");

    await userEvent.click(within(item).getByRole("button", { name: "Keep" }));
    expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/columns/c2/fill/review/r1/accept", {
      revision: 2,
      run_id: null,
    });
    await waitFor(() => expect(screen.queryByText("Acme")).toBeNull());
  });

  it("opens a record to correct, and fills the cells it could not fill again", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [failed],
      skip: 0,
      limit: 50,
      has_more: false,
    });
    vi.mocked(apiClient.post).mockResolvedValue({
      estimate: { cells: 1, more: 0, per_cell_usd: null, total_usd: null, basis: "none" },
      fill: null,
    });
    const { onOpenRecord } = sheet();
    const item = (await screen.findByText("Beta")).closest("li") as HTMLElement;
    expect(within(item).getByText("Empty")).toBeInTheDocument();
    expect(within(item).queryByRole("button", { name: "Keep" })).toBeNull();

    await userEvent.click(within(item).getByRole("button", { name: "Open to correct" }));
    expect(onOpenRecord).toHaveBeenCalledWith("r2");
    await userEvent.click(screen.getByRole("button", { name: "Fill the empty cells again" }));
    expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/columns/c2/fill", {
      refill: false,
      rest: false,
    });
  });

  it("offers a reader only to open, says when nothing waits, and loads more", async () => {
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: [unsure], skip: 0, limit: 50, has_more: true })
      .mockResolvedValueOnce({ items: [failed], skip: 1, limit: 50, has_more: false });
    sheet(false);
    const item = (await screen.findByText("Acme")).closest("li") as HTMLElement;
    expect(within(item).queryByRole("button", { name: "Keep" })).toBeNull();
    expect(within(item).getByRole("button", { name: "Open" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(await screen.findByText("Beta")).toBeInTheDocument();
    expect(apiClient.get).toHaveBeenLastCalledWith(
      "/tables/t1/columns/c2/fill/review?skip=1&limit=50",
    );
    expect(screen.queryByRole("button", { name: "Fill the empty cells again" })).toBeNull();
  });

  it("names a record with no other column, shows a true or false answer and a bare link", async () => {
    const answered: ColumnDef = { ...city, type: "boolean" };
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [
        record(
          "r3",
          { c2: true },
          meta("needs_review", { sources: [{ title: "", url: "https://gamma.example" }] }),
        ),
        record("r4", { c2: false }, meta("needs_review")),
      ],
      skip: 0,
      limit: 50,
      has_more: false,
    });
    vi.mocked(apiClient.post).mockRejectedValue(new Error("The cell changed"));
    sheet(true, { column: answered, columns: [answered] });

    const item = (await screen.findByText("True")).closest("li") as HTMLElement;
    expect(within(item).getByText("Untitled")).toBeInTheDocument();
    expect(screen.getByText("False")).toBeInTheDocument();
    expect(within(item).getByRole("link", { name: /gamma\.example/ })).toHaveAttribute(
      "href",
      "https://gamma.example",
    );
    await userEvent.click(within(item).getByRole("button", { name: "Keep" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The cell changed");
  });

  it("says why filling again was refused", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [failed],
      skip: 0,
      limit: 50,
      has_more: false,
    });
    vi.mocked(apiClient.post).mockRejectedValue(new Error("The daily cap is reached"));
    sheet();
    await screen.findByText("Beta");
    await userEvent.click(screen.getByRole("button", { name: "Fill the empty cells again" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The daily cap is reached");
  });

  it("stays closed and reads nothing with no column", () => {
    sheet(true, { column: null });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("says when nothing waits on a review, and when the list cannot be read", async () => {
    vi.mocked(apiClient.get)
      .mockRejectedValueOnce(new Error("Tables are down"))
      .mockResolvedValue({ items: [], skip: 0, limit: 50, has_more: false });
    const { onOpenChange } = sheet();
    expect(await screen.findByText("Tables are down")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /retry|try again/i }));
    expect(
      await screen.findByText("Nothing in this column waits on a review."),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /close/i }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});

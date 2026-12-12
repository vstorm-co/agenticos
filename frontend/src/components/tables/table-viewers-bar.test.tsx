import { render as draw, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TableViewersBar } from "./table-viewers-bar";
import type { TableViewer } from "@/lib/table-viewers-api";
import { useAuthStore, useOrgStore } from "@/stores";
import type { ColumnDef } from "@/types/tables";

const http = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: http }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));

const DUE = { id: "col-due", label: "Due at", type: "date", archived: false } as ColumnDef;

function viewer(id: string, name: string, place: Partial<TableViewer> = {}): TableViewer {
  return {
    user_id: id,
    name,
    has_avatar: false,
    avatar_color: null,
    record_id: null,
    column_id: null,
    ...place,
  };
}

function render(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return draw(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function answer(...people: TableViewer[]) {
  http.get.mockImplementation(async (path: string) =>
    path === "/tables/t-1/viewers" ? { items: people } : { items: [] },
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useOrgStore.setState({ activeOrgId: "org-1" });
  useAuthStore.setState({ user: { id: "me" } as never });
});

describe("TableViewersBar", () => {
  it("says who else is viewing the table, leaving the reader out", async () => {
    answer(viewer("me", "Kacper"), viewer("anna", "Anna Nowak"));

    render(<TableViewersBar tableId="t-1" columns={[DUE]} />);

    expect(await screen.findByText("Anna Nowak is viewing this table")).toBeInTheDocument();
  });

  it("counts several people rather than naming them", async () => {
    answer(viewer("anna", "Anna"), viewer("piotr", "Piotr", { record_id: "r-9" }));

    render(<TableViewersBar tableId="t-1" columns={[DUE]} />);

    expect(await screen.findByText("2 people are viewing this table")).toBeInTheDocument();
  });

  it("says who is editing which cell before who is only looking", async () => {
    answer(
      viewer("anna", "Anna"),
      viewer("piotr", "Piotr", { record_id: "r-1", column_id: "col-due" }),
    );

    render(<TableViewersBar tableId="t-1" columns={[DUE]} />);

    expect(await screen.findByText("Piotr is editing the cell Due at")).toBeInTheDocument();
  });

  it("in a record, shows only the people on that record", async () => {
    answer(
      viewer("anna", "Anna", { record_id: "r-1" }),
      viewer("piotr", "Piotr", { record_id: "r-2" }),
    );

    render(<TableViewersBar tableId="t-1" recordId="r-1" columns={[DUE]} />);

    expect(await screen.findByText("Anna is viewing this record")).toBeInTheDocument();
    expect(screen.queryByText(/Piotr/)).not.toBeInTheDocument();
  });

  it("names no column the reader cannot see, and says only that they are here", async () => {
    answer(viewer("anna", "Anna", { record_id: "r-1", column_id: "col-hidden" }));

    render(<TableViewersBar tableId="t-1" recordId="r-1" columns={[DUE]} />);

    expect(await screen.findByText("Anna is viewing this record")).toBeInTheDocument();
  });

  it("draws nothing when the reader is alone", async () => {
    answer(viewer("me", "Kacper"));

    const { container } = render(<TableViewersBar tableId="t-1" columns={[DUE]} />);

    await vi.waitFor(() => expect(http.get).toHaveBeenCalledWith("/tables/t-1/viewers"));
    expect(container).toBeEmptyDOMElement();
  });
});

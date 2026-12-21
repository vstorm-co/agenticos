import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import TablesPage from "./page";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores";
import { ApiError, apiClient } from "@/lib/api-client";
import type { PageHit, TableList, TableListItem, TableTemplate } from "@/types/tables";

/**
 * The Tables home: its templates and list of tables, its search, the create
 * control's permission gate, and the create dialog wired through to a real navigation. `create-table-dialog.test.tsx`
 * covers the dialog's own field behaviour; this suite proves the page renders
 * it, gates it, and reacts correctly to what it produces.
 */

let canCreate = true;
let params = new URLSearchParams();
const push = vi.fn();

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  usePathname: () => "/tables",
  useSearchParams: () => params,
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => canCreate }) }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function table(overrides: Partial<TableListItem> = {}): TableListItem {
  return {
    id: "t-1",
    name: "Orders",
    description: "Customer orders",
    visibility: "private",
    owner_user_id: "u-1",
    schema_version: 1,
    archived_at: null,
    created_at: "2026-08-01T00:00:00Z",
    updated_at: null,
    can_edit: true,
    record_count: 3,
    column_count: 2,
    belongs_to: { kind: "me", id: null, name: null },
    view_kinds: ["table"],
    last_change: null,
    ...overrides,
  };
}

const SCOPES = { mine: 1, organization: 4, agents: 2, projects: 0, shared: 3 };
const TEMPLATES: TableTemplate[] = [
  { id: "note", columns: [{ label: "Title", type: "text" }], view_kinds: ["list"] },
  { id: "crm", columns: [{ label: "Company", type: "text" }], view_kinds: ["kanban", "table"] },
];

/** The params of the latest catalog read, whatever else the page fetched after it. */
function lastListParams(): Record<string, string> {
  const reads = vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === "/tables");
  return (reads.at(-1)?.[1] as { params: Record<string, string> }).params;
}

function listed(items: TableListItem[], total = items.length): TableList {
  return { items, total, scopes: SCOPES };
}

/** Answer each GET by its path, as the server would: the catalog and its templates. */
function serve({
  list = listed([table()]),
  boards = [] as unknown[],
  pages = [] as PageHit[],
}: {
  list?: TableList | Error;
  boards?: unknown[];
  pages?: PageHit[];
} = {}) {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path === "/tables") {
      if (list instanceof Error) throw list;
      return list;
    }
    if (path === "/tables/templates") return { items: TEMPLATES };
    if (path === "/tables/pages") return { items: pages, has_more: false };
    if (path === "/tasks/boards") return boards;
    if (path.endsWith("/views")) return { items: [] };
    if (path.endsWith("/imports"))
      return { imports: [], records: 0, record_limit: 100_000, max_bytes: 1, part_bytes: 1 };
    if (path.startsWith("/tables/")) return { ...table(), columns: [] };
    return {};
  });
}

async function showFilters() {
  const toggle = screen.queryByRole("button", { name: /^Filters/ });
  if (toggle?.getAttribute("aria-expanded") === "false") await userEvent.click(toggle);
}

const viewport = vi.hoisted(() => ({ phone: false }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => viewport.phone }));

beforeEach(() => {
  viewport.phone = false;
  canCreate = true;
  params = new URLSearchParams();
  window.history.replaceState({}, "", "/tables");
  push.mockReset();
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.post).mockReset();
  vi.mocked(apiClient.put).mockReset();
});

afterEach(() => {
  useAuthStore.setState({ user: null });
  useOrgStore.setState({ activeOrgId: null });
});

describe("the tables home", () => {
  it("shows a load failure with retry instead of an empty catalog", async () => {
    serve({ list: new Error("network unavailable") });
    render(<TablesPage />, { wrapper });
    expect(await screen.findByText("Something went wrong")).toBeVisible();
    serve();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Orders")).toBeVisible();
  });

  it("reserves the card grid while the first page loads", async () => {
    serve();
    vi.mocked(apiClient.get).mockImplementation(() => new Promise(() => {}));
    const view = render(<TablesPage />, { wrapper });
    const busy = view.container.querySelector("[aria-busy='true']");
    expect(busy?.tagName).toBe("UL");
    expect(busy?.querySelectorAll('[data-slot="resource-card"]')).toHaveLength(3);
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("requests the private task board first with the remaining tables in recent order", async () => {
    serve();
    render(<TablesPage />, { wrapper });
    await screen.findByText("Orders");
    expect(lastListParams()).toMatchObject({ sort: "home" });
    expect(lastListParams()).not.toHaveProperty("scope");
    expect(screen.queryByRole("tab")).not.toBeInTheDocument();
  });

  it("narrows to whose tables a link names", async () => {
    params = new URLSearchParams("scope=shared");
    serve({ list: listed([]) });
    render(<TablesPage />, { wrapper });

    expect(await screen.findByText("Nothing is shared with you yet")).toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledWith("/tables", {
      params: expect.objectContaining({ scope: "shared" }),
    });
  });

  it("lists live tables only until archived ones are asked for, and keeps that in the URL", async () => {
    serve();
    const user = userEvent.setup();
    render(<TablesPage />, { wrapper });
    await screen.findByText("Orders");
    expect(lastListParams()).not.toHaveProperty("include_archived");
    serve({
      list: listed([
        table(),
        table({ id: "t-2", name: "Old orders", archived_at: "2026-10-01T09:00:00Z" }),
      ]),
    });

    await showFilters();
    await user.click(screen.getByRole("combobox", { name: "Which tables" }));
    await user.click(screen.getByRole("option", { name: "Archived included" }));

    await waitFor(() => expect(lastListParams()).toMatchObject({ include_archived: "true" }));
    expect(await screen.findByText("Old orders")).toBeInTheDocument();
    expect(screen.getByText("Archived")).toBeInTheDocument();
    expect(window.location.search).toBe("?show=all");
  });

  it("opens the table from a compact phone row with its owner on the icon", async () => {
    viewport.phone = true;
    serve({
      list: listed([
        table({
          id: "t-1",
          name: "Leads",
          record_count: 214,
          belongs_to: { kind: "agent", id: "a-1", name: "Scout" },
        }),
      ]),
    });
    render(<TablesPage />, { wrapper });
    const row = await screen.findByRole("link", { name: "Open Leads" });
    expect(row).toHaveAttribute("href", "/tables/t-1");
    expect(row).toHaveTextContent(/^Leads$/);
    expect(row).toHaveAccessibleDescription(/Scout/);
    expect(row.querySelector(".lucide-chevron-right")).toHaveAttribute("aria-hidden", "true");
  });

  it("lists each table with what it belongs to, its views, its size and its last change", async () => {
    serve({
      list: listed([
        table({
          id: "t-1",
          name: "Leads",
          record_count: 214,
          belongs_to: { kind: "agent", id: "a-1", name: "Scout" },
          view_kinds: ["table", "kanban"],
          last_change: {
            at: new Date(Date.now() - 120_000).toISOString(),
            source: { kind: "agent", id: "a-1", name: "Scout" },
          },
        }),
        table({
          id: "t-2",
          name: "Backlog",
          belongs_to: { kind: "project", id: "p-1", name: "Product" },
        }),
        table({
          id: "t-3",
          name: "Referrals",
          belongs_to: { kind: "person", id: "u-2", name: "Maria" },
        }),
      ]),
    });
    render(<TablesPage />, { wrapper });

    const leads = (await screen.findByRole("link", { name: "Open Leads" })).closest("li");
    expect(leads).not.toBeNull();
    const row = within(leads as HTMLElement);
    expect(row.getByText("Agent: Scout")).toBeInTheDocument();
    expect(row.getByRole("img", { name: "Kanban" })).toBeInTheDocument();
    // Under the name, as a user's email is under theirs.
    expect(row.getAllByText("214 records")).toHaveLength(1);
    // Who last wrote, and the agent the table belongs to, shown by name.
    expect(row.getAllByText("Scout")).toHaveLength(2);
    expect(row.getByText("· 2m ago")).toBeInTheDocument();
    expect(screen.getByText("Project: Product")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Referrals" }).closest("li")).toHaveTextContent(
      "Maria",
    );
    expect(screen.getByRole("link", { name: "Open Leads" })).toHaveAttribute("href", "/tables/t-1");
  });

  it("uses a single linked card even without views or activity", async () => {
    serve({
      list: listed([table({ id: "t-9", name: "Bare", view_kinds: [], description: "My notes" })]),
    });
    render(<TablesPage />, { wrapper });
    const link = await screen.findByRole("link", { name: "Open Bare" });
    expect(link).toHaveAttribute("href", "/tables/t-9");
    expect(link.closest("li")).toHaveTextContent("My notes");
    expect(link.closest("li")).toHaveTextContent("Last change—");
    expect(screen.queryByRole("button", { name: "Open Bare" })).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("starts a table from a template in New table, numbering a taken name, and opens it", async () => {
    serve();
    vi.mocked(apiClient.post)
      .mockRejectedValueOnce(new ApiError(409, "taken"))
      .mockResolvedValueOnce({ ...table(), id: "t-crm", name: "CRM 2" });
    render(<TablesPage />, { wrapper });
    await screen.findByText("Orders");
    // The templates are a step of New table, not a row above the list.
    expect(screen.queryByRole("button", { name: /^CRM/ })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "New table" }));
    // Only the templates the server offers, beside the task board and a blank table.
    expect(await screen.findByRole("button", { name: /^Blank table/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Roadmap/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^CRM/ }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/tables/t-crm"));
    expect(apiClient.post).toHaveBeenNthCalledWith(1, "/tables", { name: "CRM", template: "crm" });
    expect(apiClient.post).toHaveBeenNthCalledWith(2, "/tables", {
      name: "CRM 2",
      template: "crm",
    });
  });

  it("opens the person's own task board rather than making another", async () => {
    useAuthStore.setState({
      user: {
        id: "person",
        email: "person@example.com",
        is_active: true,
        created_at: "2026-11-01",
      },
    });
    useOrgStore.setState({ activeOrgId: "org" });
    serve({
      boards: [
        {
          id: "board",
          scope_kind: "private",
          scope_id: "person",
          table_id: "tasks",
          scope_name: null,
          can_edit: true,
        },
      ],
    });
    render(<TablesPage />, { wrapper });
    await screen.findByText("Orders");

    await userEvent.click(screen.getByRole("button", { name: "New table" }));
    await userEvent.click(await screen.findByRole("button", { name: /^Task board/ }));

    expect(push).toHaveBeenCalledWith("/tables/tasks");
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("says which tables the Agents filter counts", async () => {
    // #3959 review: "tables an agent has written to" read as their whole history.
    params = new URLSearchParams("scope=agents");
    serve({ list: listed([]) });
    render(<TablesPage />, { wrapper });

    expect(await screen.findByText("No agent tables yet")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Agent task boards, and tables with a record an agent made or changed last.",
      ),
    ).toBeInTheDocument();
  });

  it("shows the filtered-empty copy, not the empty list's, once a search matches nothing", async () => {
    serve({ list: listed([]) });
    render(<TablesPage />, { wrapper });
    await screen.findByText("No tables yet");

    await userEvent.type(screen.getByPlaceholderText("Search tables…"), "zzz");

    expect(await screen.findByText("No table matches")).toBeInTheDocument();
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith(
        "/tables",
        expect.objectContaining({ params: expect.objectContaining({ q: "zzz" }) }),
      ),
    );
  });

  it("finds pages by title beside the tables a search matches", async () => {
    serve({
      list: listed([]),
      pages: [
        { table_id: "t9", table_name: "Meeting notes", record_id: "r9", title: "Acme kickoff" },
      ],
    });
    render(<TablesPage />, { wrapper });
    await screen.findByText("No tables yet");
    expect(screen.queryByRole("region", { name: "Pages" })).toBeNull();

    await userEvent.type(screen.getByPlaceholderText("Search tables…"), "acme");

    const page = await screen.findByRole("link", { name: "Acme kickoff" });
    expect(page).toHaveAttribute("href", "/tables/t9/records/r9");
    expect(screen.getByText("Meeting notes")).toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledWith("/tables/pages", {
      params: { search: "acme", limit: "10" },
    });
  });

  it("hides creating from a caller without tables:create", async () => {
    canCreate = false;
    serve();
    render(<TablesPage />, { wrapper });

    await screen.findByText("Orders");
    expect(screen.queryByRole("button", { name: "New table" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Blank table/ })).not.toBeInTheDocument();
  });

  it("creates a table from the dialog and navigates to its detail page", async () => {
    serve({ list: listed([]) });
    vi.mocked(apiClient.post).mockResolvedValue({ ...table(), id: "t-new", name: "Invoices" });
    render(<TablesPage />, { wrapper });
    await screen.findByText("No tables yet");

    await userEvent.click(screen.getByRole("button", { name: "New table" }));
    await userEvent.click(await screen.findByRole("button", { name: /^Blank table/ }));
    await userEvent.type(screen.getByLabelText("Name"), "Invoices");
    await userEvent.click(screen.getByRole("button", { name: "Create table" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/tables",
        expect.objectContaining({ name: "Invoices" }),
      ),
    );
    await waitFor(() => expect(push).toHaveBeenCalledWith("/tables/t-new"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("imports a file's rows into a table started from it, then opens the table", async () => {
    serve({ list: listed([]) });
    vi.mocked(apiClient.post)
      .mockResolvedValueOnce({
        ...table(),
        id: "t-new",
        name: "Leads",
        columns: [
          {
            id: "c-company",
            label: "Company",
            type: "text",
            nullable: true,
            default: null,
            options: [],
            archived: false,
          },
        ],
      })
      .mockResolvedValueOnce({ created: 1, failed: [] });
    render(<TablesPage />, { wrapper });
    await screen.findByText("No tables yet");

    await userEvent.click(screen.getByRole("button", { name: "New table" }));
    await userEvent.click(await screen.findByRole("button", { name: /^Blank table/ }));
    await act(async () => {
      fireEvent.change(screen.getByLabelText("Start from a CSV file"), {
        target: { files: [new File(["Company,Seats\nAcme,3\n"], "Leads.csv")] },
      });
    });
    // Seats is left out of the table, so it is not imported either.
    await userEvent.click(
      screen.getAllByRole("button", { name: "Remove column" })[1] as HTMLElement,
    );
    await userEvent.click(screen.getByRole("button", { name: "Create table" }));

    expect(await screen.findByRole("combobox", { name: "Where Company goes" })).toHaveTextContent(
      "Company",
    );
    expect(push).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Import 1 row" }));
    expect(await screen.findByText("1 record added.")).toBeInTheDocument();

    await userEvent.click(screen.getAllByRole("button", { name: "Close" })[0] as HTMLElement);
    expect(push).toHaveBeenCalledWith("/tables/t-new");
  });
});

it("creates only a missing personal task table on the first authorized visit", async () => {
  useAuthStore.setState({
    user: { id: "person", email: "person@example.com", is_active: true, created_at: "2026-11-01" },
  });
  useOrgStore.setState({ activeOrgId: "org" });
  serve();
  vi.mocked(apiClient.post).mockResolvedValue({
    id: "board",
    scope_kind: "private",
    scope_id: "person",
    table_id: "task-table",
    scope_name: null,
    can_edit: true,
  });
  const view = render(<TablesPage />, { wrapper });
  await waitFor(() => expect(apiClient.post).toHaveBeenCalledTimes(1));
  expect(apiClient.post).toHaveBeenCalledWith("/tasks/boards", {
    scope: "private",
    scope_id: undefined,
  });
  view.rerender(<TablesPage />);
  await screen.findByText("Orders");
  expect(apiClient.post).toHaveBeenCalledTimes(1);
  view.unmount();
});

it.each(["existing", "forbidden"] as const)(
  "does not create a personal task table when %s",
  async (reason) => {
    useAuthStore.setState({
      user: {
        id: "person",
        email: "person@example.com",
        is_active: true,
        created_at: "2026-11-01",
      },
    });
    useOrgStore.setState({ activeOrgId: "org" });
    canCreate = reason !== "forbidden";
    serve({
      boards: [
        {
          id: "board",
          scope_kind: "private",
          scope_id: "person",
          table_id: "tasks",
          scope_name: null,
          can_edit: true,
        },
      ],
    });
    render(<TablesPage />, { wrapper });
    await screen.findByText("Orders");
    expect(apiClient.post).not.toHaveBeenCalled();
  },
);

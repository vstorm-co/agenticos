import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useRemovalStore } from "@/stores/removal-store";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient, ApiError } from "@/lib/api-client";
import { useAuthStore, useLiveFeedStore, useOrgStore, useTableViewStore } from "@/stores";
import type { TableViewer } from "@/lib/table-viewers-api";
import type {
  ColumnDef,
  RecordComment,
  RecordLinkedFrom,
  RecordRead,
  RecordRevision,
  TableRead,
} from "@/types/tables";
import { namedIn, RecordComments } from "./record-comments";
import { RecordActivity } from "./record-activity";
import { RecordLinkedFrom as LinkedFromCard } from "./record-linked-from";
import { RecordPage } from "./record-page";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
const searchParams = vi.hoisted(() => ({ current: new URLSearchParams() }));
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn(), prefetch: vi.fn(), back: vi.fn() }),
  useSearchParams: () => searchParams.current,
  usePathname: () => "/tables/t1/records/r1",
  useParams: () => ({}),
  redirect: vi.fn(),
  permanentRedirect: vi.fn(),
}));

const columns: ColumnDef[] = [
  {
    id: "c1",
    label: "Name",
    type: "text",
    nullable: true,
    default: null,
    options: [],
    archived: false,
  },
  {
    id: "c2",
    label: "Notes",
    type: "rich_text",
    nullable: true,
    default: null,
    options: [],
    archived: false,
  },
];

const table = {
  id: "t1",
  name: "Leads",
  icon: null,
  columns,
  can_edit: true,
  can_manage: true,
} as unknown as TableRead;

const record: RecordRead = {
  id: "r1",
  table_id: "t1",
  external_id: null,
  schema_version: 1,
  values: { c1: "Northwind", c2: "# Plan" },
  revision: 3,
  created_at: "2026-12-01T00:00:00Z",
};

const ada = { kind: "user" as const, id: "u1", name: "Ada" };

function comment(overrides: Partial<RecordComment> = {}): RecordComment {
  return {
    id: "k1",
    record_id: "r1",
    parent_id: null,
    body: "Call them on Monday",
    author: ada,
    mentions: [],
    created_at: "2026-12-08T10:00:00Z",
    edited_at: null,
    can_edit: true,
    can_delete: true,
    ...overrides,
  };
}

const revisions: RecordRevision[] = [
  {
    revision: 3,
    operation: "update",
    at: "2026-12-08T10:00:00Z",
    actor: { kind: "agent", id: "a1", name: "Scout" },
    before: { c1: "Northwnd" },
    after: { c1: "Northwind" },
  },
  {
    revision: 1,
    operation: "create",
    at: "2026-12-01T00:00:00Z",
    actor: ada,
    before: {},
    after: { c1: "Northwnd" },
  },
];

const linked: RecordLinkedFrom = {
  records: [
    {
      table_id: "t2",
      table_name: "Deals",
      column_id: "d1",
      column_label: "Company",
      record_id: "r9",
      title: "Q1 renewal",
    },
  ],
  projects: [{ id: "p1", name: "Sales" }],
  has_more: false,
};

let comments: RecordComment[] = [];
let viewers: TableViewer[] = [];
let boards: Record<string, unknown>[] = [];
let task: Record<string, unknown> = {};
let answers: Record<string, unknown>[] = [];

function answer(request: Record<string, unknown>, threadId = "k1") {
  // The server sends the comment posting would write once the run answered.
  const result = request.result as { output?: string; status?: string } | undefined;
  const output = result?.status === "completed" ? result.output?.trim() : undefined;
  return {
    request: { id: "q1", ...request },
    agent_id: "a1",
    agent_name: "Scout",
    thread_id: threadId,
    comment: output || null,
    shortened: false,
  };
}

function serve(url: string) {
  if (url === "/tables/t1") return Promise.resolve(table);
  if (url === "/tables/t1/records/r1") return Promise.resolve(record);
  if (url.startsWith("/tables/t1/records/r1/revisions"))
    return Promise.resolve({ items: revisions, has_more: false });
  if (url === "/tables/t1/records/r1/comments/answers") return Promise.resolve({ items: answers });
  if (url.startsWith("/tables/t1/records/r1/comments"))
    return Promise.resolve({ items: comments, has_more: false });
  if (url === "/tables/t1/records/r1/linked-from") return Promise.resolve(linked);
  if (url === "/tasks/boards") return Promise.resolve(boards);
  if (url === "/tasks") return Promise.resolve({ items: [task], has_more: false });
  if (url === "/tables/t1/viewers") return Promise.resolve({ items: viewers });
  if (url.startsWith("/orgs/o1/members"))
    return Promise.resolve({
      items: [
        { user_id: "u2", full_name: "Grace Hopper", email: "grace@example.com" },
        { user_id: "u3", full_name: "", email: "lin@example.com" },
      ],
      total: 2,
    });
  if (url === "/agents")
    return Promise.resolve({
      items: [
        { id: "a0", name: "Locked", status: "published", kind: "agent", can_run: false },
        { id: "a1", name: "Scout", status: "published", kind: "agent", can_run: true },
        { id: "a2", name: "Judge", status: "published", kind: "eval_judge", can_run: true },
      ],
      total: 3,
    });
  return Promise.reject(new Error(`unexpected GET ${url}`));
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  vi.clearAllMocks();
  comments = [];
  answers = [];
  viewers = [];
  boards = [];
  task = { id: "r1", title: "Call", status: "planned", revision: 3 };
  useLiveFeedStore.setState({ viewing: null });
  searchParams.current = new URLSearchParams();
  useTableViewStore.getState().reset();
  useOrgStore.setState({ activeOrgId: null });
  vi.mocked(apiClient.get).mockImplementation((url: string) => serve(url) as never);
});

/** Serve every read, but refuse the first one of `failing` until `fixed` is called. */
function failFirst(failing: string) {
  let broken = true;
  vi.mocked(apiClient.get).mockImplementation(
    (url: string) =>
      (broken && url.startsWith(failing)
        ? Promise.reject(new Error("offline"))
        : serve(url)) as never,
  );
  return () => {
    broken = false;
  };
}

async function rename(name: string) {
  await userEvent.click(await screen.findByRole("button", { name: "Northwind" }));
  const field = screen.getByRole("textbox", { name: "Rename Northwind" });
  await userEvent.clear(field);
  await userEvent.type(field, `${name}{Enter}`);
}

describe("namedIn", () => {
  it("keeps only the people whose @name is still in the body, once each", () => {
    const picked = [
      { id: "u1", name: "Ada" },
      { id: "u2", name: "Grace" },
    ];
    expect(namedIn("@Ada and @Ada, see this", picked)).toEqual(["u1"]);
    expect(namedIn("nobody here", picked)).toEqual([]);
  });
});

describe("RecordPage", () => {
  it("finishes a task of a board the reader may edit, and offers nothing once it is done", async () => {
    useOrgStore.setState({ activeOrgId: "o1" });
    useAuthStore.setState({ user: { id: "u1" } as never });
    boards = [{ table_id: "t1", can_edit: true }];
    vi.mocked(apiClient.put).mockImplementation((async () => {
      task = { ...task, status: "done", revision: 4 };
      return task;
    }) as never);
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "Mark done" }));

    expect(apiClient.put).toHaveBeenCalledWith(
      "/tasks/r1",
      expect.objectContaining({ status: "done", expected_revision: 3 }),
    );
    await waitFor(() => expect(screen.queryByRole("button", { name: "Mark done" })).toBeNull());
    useAuthStore.setState({ user: null });
  });

  it("gives a phone's title the whole line, the task's step under it", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: true,
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    useOrgStore.setState({ activeOrgId: "o1" });
    useAuthStore.setState({ user: { id: "u1" } as never });
    boards = [{ table_id: "t1", can_edit: true }];
    const { container } = render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    const done = await screen.findByRole("button", { name: "Mark done" });
    expect(container.querySelector("[data-page-heading]")).not.toContainElement(done);
    useAuthStore.setState({ user: null });
    vi.unstubAllGlobals();
  });

  it("names the record by its first column, under its table, with a way back to the row", async () => {
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    expect(await screen.findByRole("heading", { name: "Northwind" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Leads" }).getAttribute("href")).toBe("/tables/t1");
    // Named in the title, it is not a field of its own as well.
    expect(screen.queryByLabelText("Name")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "More actions" }));
    expect(
      (await screen.findByRole("menuitem", { name: /open as row/i })).getAttribute("href"),
    ).toBe("/tables/t1?record=r1");
    await userEvent.keyboard("{Escape}");
    expect(await screen.findByText("Q1 renewal")).toBeTruthy();
  });

  it("tells the others the reader is on this record, and names who else has it open", async () => {
    // Opened as a page, the table's own view is gone: this page is where the
    // reader is, or colleagues are told they left while they keep editing (#3902).
    viewers = [
      {
        user_id: "u2",
        name: "Grace Hopper",
        has_avatar: false,
        avatar_color: null,
        record_id: "r1",
        column_id: null,
      },
    ];
    const { unmount } = render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });

    expect(useLiveFeedStore.getState().viewing).toEqual({
      tableId: "t1",
      recordId: "r1",
      columnId: null,
    });
    expect(await screen.findByText("Grace Hopper is viewing this record")).toBeTruthy();
    unmount();
    expect(useLiveFeedStore.getState().viewing).toBeNull();
  });

  it("names a record by a no in words, and an unnamed one as untitled", async () => {
    const done: ColumnDef = { ...columns[0]!, id: "c9", label: "Done", type: "boolean" };
    vi.mocked(apiClient.get).mockImplementation((url: string) =>
      url === "/tables/t1"
        ? Promise.resolve({ ...table, columns: [done] })
        : url === "/tables/t1/records/r1"
          ? Promise.resolve({ ...record, values: { c9: false } })
          : serve(url),
    );
    const shown = render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    expect(await screen.findByRole("heading", { name: "False" })).toBeTruthy();
    shown.unmount();

    vi.mocked(apiClient.get).mockImplementation((url: string) =>
      url === "/tables/t1"
        ? Promise.resolve({ ...table, columns: columns.map((c) => ({ ...c, archived: true })) })
        : serve(url),
    );
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    expect(await screen.findByRole("heading", { name: "Untitled record" })).toBeTruthy();
  });

  it("reads the record again on Retry when it was the read that failed", async () => {
    let failing = true;
    vi.mocked(apiClient.get).mockImplementation(
      (url: string) =>
        (url === "/tables/t1/records/r1" && failing
          ? Promise.reject(new Error("offline"))
          : serve(url)) as never,
    );
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    const retry = await screen.findByRole("button", { name: /retry|try again/i });
    failing = false;
    await userEvent.click(retry);

    expect(await screen.findByRole("heading", { name: "Northwind" })).toBeTruthy();
  });

  it("names a numbered record by its first text, its key in the breadcrumb", async () => {
    const key: ColumnDef = {
      ...columns[0]!,
      id: "c0",
      label: "Key",
      type: "autonumber",
      prefix: "TASK",
    } as ColumnDef;
    const numbered = { ...table, columns: [key, ...columns] } as TableRead;
    vi.mocked(apiClient.get).mockImplementation(
      (url: string) =>
        (url === "/tables/t1"
          ? Promise.resolve(numbered)
          : url === "/tables/t1/records/r1"
            ? Promise.resolve({ ...record, values: { ...record.values, c0: 2 } })
            : serve(url)) as never,
    );
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });

    expect(await screen.findByRole("heading", { name: "Northwind" })).toBeTruthy();
    expect(screen.getByRole("navigation", { name: /breadcrumb/i })).toHaveTextContent(/TASK-2/);
    // No comments yet draws no empty state: the comment box says what to do.
    expect(screen.queryByText(/no comments yet/i)).toBeNull();
  });

  it("says why when the record cannot be read", async () => {
    vi.mocked(apiClient.get).mockImplementation(((url: string) =>
      url === "/tables/t1/records/r1"
        ? Promise.reject(new ApiError(404, "Record not found", { detail: "Record not found" }))
        : serve(url)) as never);
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    expect(await screen.findByRole("button", { name: /retry|try again/i })).toBeTruthy();
  });

  it("names a record whose first column is yes or no by that answer", async () => {
    const done: ColumnDef = { ...columns[0]!, id: "b1", label: "Done", type: "boolean" };
    vi.mocked(apiClient.get).mockImplementation(((url: string) =>
      url === "/tables/t1"
        ? Promise.resolve({ ...table, columns: [done] })
        : url === "/tables/t1/records/r1"
          ? Promise.resolve({ ...record, values: { b1: true } })
          : serve(url)) as never);
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    expect(await screen.findByRole("heading", { name: "True" })).toBeTruthy();
  });

  it("goes back to the table when the record turns out to be deleted", async () => {
    let reads = 0;
    vi.mocked(apiClient.get).mockImplementation(((url: string) => {
      if (url === "/tables/t1/records/r1" && ++reads > 1)
        return Promise.reject(new ApiError(404, "gone"));
      return serve(url);
    }) as never);
    vi.mocked(apiClient.patch).mockRejectedValue(
      new ApiError(409, "stale", {
        error: { code: "REVISION_CONFLICT", message: "stale", details: null },
      }),
    );
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    await rename("Northwind Ltd");
    await waitFor(() => expect(push).toHaveBeenCalledWith("/tables/t1"));
  });

  it("commits a field against the record's revision", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue({ ...record, revision: 4 });
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    await rename("Northwind Ltd");
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith(
        "/tables/t1/records/r1",
        expect.objectContaining({ expected_revision: 3, values: { c1: "Northwind Ltd" } }),
      ),
    );
  });
});

describe("the record's fields on its page", () => {
  const phone: ColumnDef = { ...columns[0]!, id: "c3", label: "Phone" };
  const wide = { ...table, columns: [...columns, phone] };
  const serveWide = (url: string) =>
    (url === "/tables/t1" ? Promise.resolve(wide) : serve(url)) as never;

  it("keeps empty ones behind one button", async () => {
    vi.mocked(apiClient.get).mockImplementation(serveWide);
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    const more = await screen.findByRole("button", { name: "Show 1 empty field" });
    expect(screen.queryByLabelText("Phone")).toBeNull();
    await userEvent.click(more);
    expect(screen.getByLabelText("Phone")).toBeVisible();
    expect(screen.queryByRole("button", { name: /empty field/ })).toBeNull();
  });

  it("brings a refused name's field back with the reason", async () => {
    vi.mocked(apiClient.patch).mockRejectedValue(
      new ApiError(409, "stale", {
        error: { code: "REVISION_CONFLICT", message: "stale", details: null },
      }),
    );
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    await rename("Northwind Ltd");
    expect(await screen.findByLabelText("Name")).toHaveValue("Northwind Ltd");
    expect(screen.getByText("Someone else changed this field.")).toBeVisible();
  });

  it("gives a reader the name as text", async () => {
    vi.mocked(apiClient.get).mockImplementation(
      (url: string) =>
        (url === "/tables/t1"
          ? Promise.resolve({ ...table, can_edit: false })
          : serve(url)) as never,
    );
    render(<RecordPage tableId="t1" recordId="r1" />, { wrapper });
    await screen.findByRole("heading", { name: "Northwind" });
    expect(screen.queryByRole("button", { name: "Northwind" })).toBeNull();
  });
});

describe("RecordActivity", () => {
  it("lists who changed what, and restores an earlier revision against the current one", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ ...record, revision: 4 });
    render(<RecordActivity tableId="t1" record={record} columns={columns} canEdit />, {
      wrapper,
    });
    expect(await screen.findByText("Scout")).toBeTruthy();
    expect(screen.getByText("Northwnd")).toBeTruthy();
    // The newest revision is the record as it is: nothing to restore.
    const restores = screen.getAllByRole("button", { name: "Restore" });
    expect(restores).toHaveLength(1);
    await userEvent.click(restores[0]!);
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Restore" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/r1/revisions/1/restore", {
        expected_revision: 3,
      }),
    );
    expect(toast.success).toHaveBeenCalled();
  });

  it("reads a yes/no change as its words, and offers the read again when it fails", async () => {
    const done: ColumnDef = { ...columns[0]!, id: "b1", label: "Done", type: "boolean" };
    const fixed = failFirst("/tables/t1/records/r1/revisions");
    render(<RecordActivity tableId="t1" record={record} columns={[...columns, done]} canEdit />, {
      wrapper,
    });
    const retry = await screen.findByRole("button", { name: /retry|try again/i });
    fixed();
    vi.mocked(apiClient.get).mockImplementation(((url: string) =>
      url.startsWith("/tables/t1/records/r1/revisions")
        ? Promise.resolve({
            items: [{ ...revisions[0]!, before: { b1: false }, after: { b1: true } }],
            has_more: false,
          })
        : serve(url)) as never);
    await userEvent.click(retry);
    expect(await screen.findByText("True")).toBeTruthy();
    expect(screen.getByText("False")).toBeTruthy();
  });

  it("keeps the record as it is when a restore is cancelled", async () => {
    render(<RecordActivity tableId="t1" record={record} columns={columns} canEdit />, {
      wrapper,
    });
    await userEvent.click((await screen.findAllByRole("button", { name: "Restore" }))[0]!);
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("draws a select's change in its options' colours, an empty side as empty", async () => {
    const stage: ColumnDef = {
      id: "c3",
      label: "Stage",
      type: "single_select",
      nullable: true,
      default: null,
      options: [{ id: "lead", label: "Lead", color: "blue" }] as ColumnDef["options"],
      archived: false,
    };
    vi.mocked(apiClient.get).mockImplementation(((url: string) =>
      url.startsWith("/tables/t1/records/r1/revisions")
        ? Promise.resolve({
            items: [{ ...revisions[0]!, before: { c3: null }, after: { c3: "lead" } }],
            has_more: false,
          })
        : Promise.reject(new Error(url))) as never);
    render(
      <RecordActivity tableId="t1" record={record} columns={[...columns, stage]} canEdit={false} />,
      { wrapper },
    );
    const chip = await screen.findByText("Lead");
    expect(chip.className).toMatch(/rounded-md/);
    expect(screen.getByText("empty")).toBeTruthy();
  });

  it("names the agent whose draft a person accepted", async () => {
    vi.mocked(apiClient.get).mockImplementation(((url: string) =>
      url.startsWith("/tables/t1/records/r1/revisions")
        ? Promise.resolve({
            items: [
              {
                ...revisions[0]!,
                actor: { ...ada, drafted_by_id: "a1", drafted_by_name: "Scout" },
              },
            ],
            has_more: false,
          })
        : Promise.reject(new Error(url))) as never);
    render(<RecordActivity tableId="t1" record={record} columns={columns} canEdit />, {
      wrapper,
    });
    expect(await screen.findByText("drafted by Scout")).toBeTruthy();
    expect(screen.getByText("Ada")).toBeTruthy();
  });

  it("offers no restore to a reader", async () => {
    render(<RecordActivity tableId="t1" record={record} columns={columns} canEdit={false} />, {
      wrapper,
    });
    expect(await screen.findByText("Scout")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Restore" })).toBeNull();
  });

  it("names a type change and shows the old value as its old column read it", async () => {
    // #3959 review: "true" in a text column that became a yes/no showed as nothing.
    const done: ColumnDef = { ...columns[0]!, id: "b1", label: "Done", type: "boolean" };
    vi.mocked(apiClient.get).mockImplementation(((url: string) =>
      url.startsWith("/tables/t1/records/r1/revisions")
        ? Promise.resolve({
            items: [
              {
                ...revisions[0]!,
                operation: "retype",
                before: { b1: "maybe" },
                after: {},
                before_text: { b1: "maybe" },
              },
            ],
            has_more: false,
          })
        : serve(url)) as never);
    render(<RecordActivity tableId="t1" record={record} columns={[...columns, done]} canEdit />, {
      wrapper,
    });
    expect(await screen.findByText(/changed its type/)).toBeTruthy();
    expect(screen.getByText("maybe")).toBeTruthy();
  });

  it("reads older changes on request", async () => {
    vi.mocked(apiClient.get).mockImplementation(((url: string) => {
      if (url.includes("/revisions?skip=0"))
        return Promise.resolve({ items: [revisions[0]], has_more: true });
      if (url.includes("/revisions?skip=1"))
        return Promise.resolve({ items: [revisions[1]], has_more: false });
      return serve(url);
    }) as never);
    render(<RecordActivity tableId="t1" record={record} columns={columns} canEdit={false} />, {
      wrapper,
    });
    await userEvent.click(await screen.findByRole("button", { name: "Show older changes" }));

    expect(await screen.findByText("Ada")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Show older changes" })).toBeNull();
    expect(apiClient.get).toHaveBeenCalledWith("/tables/t1/records/r1/revisions?skip=1&limit=50");
  });
});

describe("namedIn", () => {
  it("keeps the members whose whole @Name is still in the text", () => {
    const ann = { id: "u1", name: "Ann" };
    const anna = { id: "u2", name: "Anna" };
    expect(namedIn("@Anna can you check?", [ann, anna])).toEqual(["u2"]);
    expect(namedIn("@Ann and @Anna", [ann, anna, ann])).toEqual(["u1", "u2"]);
  });
});

describe("RecordComments", () => {
  it("shows replies under their thread and posts a reply to the thread's first comment", async () => {
    comments = [comment(), comment({ id: "k2", parent_id: "k1", body: "Done", can_edit: false })];
    vi.mocked(apiClient.post).mockResolvedValue({ comment: comment(), unreached: [] });
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    expect(await screen.findByText("Call them on Monday")).toBeTruthy();
    expect(screen.getByText("Done")).toBeTruthy();
    // Only the first comment is the caller's to edit.
    expect(screen.getAllByRole("button", { name: "Edit" })).toHaveLength(1);
    await userEvent.click(screen.getAllByRole("button", { name: "Reply" })[0]!);
    // The thread's box, under the one on top for a new thread.
    const boxes = screen.getAllByRole("combobox", { name: "Comment" });
    await userEvent.type(boxes.at(-1)!, "On it");
    await userEvent.click(screen.getAllByRole("button", { name: "Reply" }).at(-1)!);
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/r1/comments", {
        body: "On it",
        mentions: [],
        parent_id: "k1",
      }),
    );
  });

  async function askScout() {
    vi.mocked(apiClient.post).mockImplementation((() => {
      answers = [answer({ status: "queued" }, "k2")];
      return Promise.resolve({
        comment: comment({ id: "k2" }),
        unreached: [],
        asked: { id: "q1", status: "queued" },
      });
    }) as never);
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    const box = await screen.findByRole("combobox", { name: "Comment" });
    await userEvent.type(box, "@");
    expect(await screen.findByRole("option", { name: /Scout/ })).toBeTruthy();
    expect(screen.queryByRole("option", { name: /Judge/ })).toBeNull();
    // #3959 review: an agent the reader cannot run was offered and refused once asked.
    expect(screen.queryByRole("option", { name: /Locked/ })).toBeNull();
    await userEvent.type(box, "Sc{Enter}");
    await userEvent.type(box, "what is next?");
    await userEvent.click(screen.getByRole("button", { name: "Comment" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/r1/comments", {
        body: "@Scout what is next?",
        mentions: [],
        ask_agent_id: "a1",
      }),
    );
  }

  it("asks an agent named with @ and says it is answering", async () => {
    await askScout();
    expect(await screen.findByText("Scout is answering…")).toBeTruthy();
  });

  it("shows the agent's answer in its thread, unposted, until the asker posts it", async () => {
    comments = [comment()];
    answers = [
      answer({
        status: "completed",
        result: { run_id: "run1", output: " Call Acme. ", status: "completed" },
      }),
    ];
    vi.mocked(apiClient.post).mockResolvedValue({ comment: comment({ id: "k3" }), unreached: [] });
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    expect(await screen.findByText("Call Acme.")).toBeTruthy();
    expect(screen.getByText("Only you see this answer until you post it.")).toBeTruthy();
    const reads = () =>
      vi
        .mocked(apiClient.get)
        .mock.calls.filter(
          ([url]) => String(url) === "/tables/t1/records/r1/comments?skip=0&limit=200",
        ).length;
    const before = reads();
    await userEvent.click(screen.getByRole("button", { name: "Post answer" }));
    expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/r1/comments/answers/q1");
    await waitFor(() => expect(reads()).toBeGreaterThan(before));
  });

  it("shows a cut answer as it will be posted, and says it is cut", async () => {
    // #3959 review: the whole answer was shown, and a cut one posted.
    comments = [comment()];
    answers = [
      {
        ...answer({
          status: "completed",
          result: { run_id: "run1", output: "Long answer with the caveat", status: "completed" },
        }),
        comment: "Long answer…",
        shortened: true,
      },
    ];
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    expect(await screen.findByText("Long answer…")).toBeTruthy();
    expect(screen.queryByText(/with the caveat/)).toBeNull();
    expect(
      screen.getByText("The answer is longer than a comment, so only this much is posted."),
    ).toBeTruthy();
  });

  it("says the answers could not be read, rather than that there are none, and retries", async () => {
    comments = [comment()];
    let fail = true;
    vi.mocked(apiClient.get).mockImplementation(((url: string) =>
      url === "/tables/t1/records/r1/comments/answers" && fail
        ? Promise.reject(new Error("Answers are down"))
        : serve(url)) as never);
    answers = [
      answer({
        status: "completed",
        result: { run_id: "run1", output: "Call Acme.", status: "completed" },
      }),
    ];
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    expect(await screen.findByText("Answers are down")).toBeTruthy();

    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Call Acme.")).toBeTruthy();
  });

  it("discards an answer without posting it", async () => {
    answers = [
      answer(
        { status: "completed", result: { run_id: "run1", output: "Ok", status: "completed" } },
        "gone",
      ),
    ];
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Discard" }));
    expect(apiClient.delete).toHaveBeenCalledWith("/tables/t1/records/r1/comments/answers/q1");
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("says when the agent could not answer, until dismissed", async () => {
    answers = [answer({ status: "failed", error: "The budget is spent." })];
    comments = [comment()];
    vi.mocked(apiClient.delete).mockImplementation((() => {
      answers = [];
      return Promise.resolve(undefined);
    }) as never);
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Scout could not answer. The budget is spent.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(apiClient.delete).toHaveBeenCalledWith("/tables/t1/records/r1/comments/answers/q1");
  });

  it("names a deleted agent generically", async () => {
    answers = [{ ...answer({ status: "running" }), agent_name: "" }];
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    expect(await screen.findByText("An agent is answering…")).toBeTruthy();
  });

  it("asks no agent whose @name was deleted before sending", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ comment: comment(), unreached: [] });
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    const box = await screen.findByRole("combobox", { name: "Comment" });
    await userEvent.type(box, "@Sc");
    await userEvent.click(await screen.findByRole("option", { name: /Scout/ }));
    expect(box).toHaveValue("@Scout ");
    await userEvent.clear(box);
    await userEvent.type(box, "Never mind");
    await userEvent.click(screen.getByRole("button", { name: "Comment" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/r1/comments", {
        body: "Never mind",
        mentions: [],
      }),
    );
  });

  it("keeps what was typed while the last comment was on its way", async () => {
    let arrive: (value: unknown) => void = () => undefined;
    vi.mocked(apiClient.post).mockImplementation(
      () => new Promise((resolve) => (arrive = resolve)) as never,
    );
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    const box = await screen.findByRole("combobox", { name: "Comment" });
    await userEvent.type(box, "First");
    await userEvent.click(screen.getByRole("button", { name: "Comment" }));
    await userEvent.type(box, " and next");
    await act(async () => arrive({ comment: comment(), unreached: [] }));
    await waitFor(() => expect(box).toHaveValue("and next"));
  });

  it("keeps a reply's box open with what was typed while the reply was on its way", async () => {
    comments = [comment()];
    let arrive: (value: unknown) => void = () => undefined;
    vi.mocked(apiClient.post).mockImplementation(
      () => new Promise((resolve) => (arrive = resolve)) as never,
    );
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    await screen.findByText("Call them on Monday");
    await userEvent.click(screen.getAllByRole("button", { name: "Reply" })[0]!);
    const box = screen.getAllByRole("combobox", { name: "Comment" }).at(-1)!;
    await userEvent.type(box, "On it");
    await userEvent.click(screen.getAllByRole("button", { name: "Reply" }).at(-1)!);
    await userEvent.type(box, " and more");
    await act(async () => arrive({ comment: comment(), unreached: [] }));
    await waitFor(() => expect(box).toHaveValue("and more"));
    expect(box).toBeInTheDocument();

    await userEvent.click(screen.getAllByRole("button", { name: "Reply" }).at(-1)!);
    await act(async () => arrive({ comment: comment(), unreached: [] }));
    await waitFor(() => expect(box).not.toBeInTheDocument());
  });

  it("holds an edit still while it saves, and closes it once saved", async () => {
    comments = [comment()];
    let arrive: (value: unknown) => void = () => undefined;
    vi.mocked(apiClient.patch).mockImplementation(
      () => new Promise((resolve) => (arrive = resolve)) as never,
    );
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    await screen.findByText("Call them on Monday");
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const box = screen.getAllByRole("combobox", { name: "Comment" }).at(-1)!;
    await userEvent.type(box, "!");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(box).toHaveAttribute("readonly"));
    await act(async () =>
      arrive({ comment: comment({ body: "Call them on Monday!" }), unreached: [] }),
    );
    await waitFor(() => expect(box).not.toBeInTheDocument());
  });

  it("empties the box once what it held was sent", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ comment: comment(), unreached: [] });
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    const box = await screen.findByRole("combobox", { name: "Comment" });
    await userEvent.type(box, "Done");
    await userEvent.click(screen.getByRole("button", { name: "Comment" }));
    await waitFor(() => expect(box).toHaveValue(""));
  });

  it("says who a comment named but could not tell", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ comment: comment(), unreached: ["Grace"] });
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    await userEvent.type(await screen.findByRole("combobox", { name: "Comment" }), "Hello");
    await userEvent.click(screen.getByRole("button", { name: "Comment" }));
    await waitFor(() =>
      expect(toast.warning).toHaveBeenCalledWith(expect.stringContaining("Grace")),
    );
  });

  it("edits a comment in place", async () => {
    comments = [comment()];
    vi.mocked(apiClient.patch).mockResolvedValue({ comment: comment(), unreached: [] });
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const box = screen.getAllByRole("combobox", { name: "Comment" }).at(-1)!;
    await userEvent.clear(box);
    await userEvent.type(box, "Call them on Tuesday");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/tables/t1/records/r1/comments/k1", {
        body: "Call them on Tuesday",
        mentions: [],
      }),
    );
  });

  it("deletes a comment, its replies with it, once it can no longer be undone", async () => {
    comments = [comment()];
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(apiClient.delete).not.toHaveBeenCalled();
    act(() => useRemovalStore.getState().flush());
    await waitFor(() =>
      expect(apiClient.delete).toHaveBeenCalledWith("/tables/t1/records/r1/comments/k1"),
    );
  });

  it("picks people and agents from the keyboard and sends on Ctrl+Enter", async () => {
    useOrgStore.setState({ activeOrgId: "o1" });
    vi.mocked(apiClient.post).mockResolvedValue({ comment: comment(), unreached: [] });
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    const box = await screen.findByRole("combobox", { name: "Comment" });
    // Nothing to send yet: Ctrl+Enter does nothing.
    await userEvent.type(box, "{Control>}{Enter}{/Control}");
    expect(apiClient.post).not.toHaveBeenCalled();

    await userEvent.type(box, "@");
    expect(await screen.findByRole("option", { name: /Grace Hopper/ })).toBeTruthy();
    // A member with no name is offered by their address.
    expect(screen.getByRole("option", { name: /lin@example.com/ })).toBeTruthy();
    await userEvent.keyboard("{ArrowDown}{ArrowUp}{Escape}");
    expect(box).toHaveAttribute("aria-expanded", "false");

    await userEvent.type(box, "Gr");
    await waitFor(() => expect(box).toHaveAttribute("aria-expanded", "true"));
    await userEvent.keyboard("{Tab}");
    // The same person named twice is one mention.
    await userEvent.type(box, "and @Gr");
    await waitFor(() => expect(box).toHaveAttribute("aria-expanded", "true"));
    await userEvent.keyboard("{Enter}");
    await userEvent.type(box, "{Control>}{Enter}{/Control}");

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/tables/t1/records/r1/comments", {
        body: expect.stringContaining("@Grace Hopper"),
        mentions: ["u2"],
      }),
    );
  });

  it("offers the comments again when they cannot be read", async () => {
    const fixed = failFirst("/tables/t1/records/r1/comments");
    comments = [comment()];
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    const retry = await screen.findByRole("button", { name: /retry|try again/i });
    fixed();
    await userEvent.click(retry);
    expect(await screen.findByText("Call them on Monday")).toBeTruthy();
  });

  it("cancels an edit, a reply opened from a reply, and a delete", async () => {
    comments = [comment(), comment({ id: "k2", parent_id: "k1", body: "Done" })];
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    await screen.findByText("Done");

    await userEvent.click(screen.getAllByRole("button", { name: "Edit" })[0]!);
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getAllByRole("combobox", { name: "Comment" })).toHaveLength(1);

    // Replying to a reply answers in its thread.
    await userEvent.click(screen.getAllByRole("button", { name: "Reply" })[1]!);
    expect(screen.getAllByRole("combobox", { name: "Comment" })).toHaveLength(2);
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getAllByRole("combobox", { name: "Comment" })).toHaveLength(1);

    await userEvent.click(screen.getAllByRole("button", { name: "Delete" })[1]!);
    await userEvent.click(screen.getByRole("button", { name: /Done deleted/ }));
    act(() => useRemovalStore.getState().flush());
    expect(apiClient.delete).not.toHaveBeenCalled();
  });

  it("marks the comment a link points at", async () => {
    comments = [comment(), comment({ id: "k2", body: "Second" })];
    searchParams.current = new URLSearchParams("comment=k2");
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    render(<RecordComments tableId="t1" recordId="r1" />, { wrapper });
    await screen.findByText("Second");
    const marked = document.getElementById("comment-k2");
    expect(marked?.className).toContain("ring-1");
    expect(document.getElementById("comment-k1")?.className).not.toContain("ring-1");
    await waitFor(() => expect(scroll).toHaveBeenCalled());
  });
});

describe("RecordLinkedFrom", () => {
  it("links each record that points here, and each project holding the table", async () => {
    render(<LinkedFromCard tableId="t1" recordId="r1" />, { wrapper });
    expect((await screen.findByRole("link", { name: "Q1 renewal" })).getAttribute("href")).toBe(
      "/tables/t2/records/r9",
    );
    expect(screen.getByText("Deals · Company")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Sales" }).getAttribute("href")).toBe("/projects/p1");
  });

  it("offers the read again when it fails", async () => {
    const fixed = failFirst("/tables/t1/records/r1/linked-from");
    render(<LinkedFromCard tableId="t1" recordId="r1" />, { wrapper });
    const retry = await screen.findByRole("button", { name: /retry|try again/i });
    fixed();
    await userEvent.click(retry);
    expect(await screen.findByRole("link", { name: "Q1 renewal" })).toBeTruthy();
  });

  it("draws no section when nothing links here", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ records: [], projects: [], has_more: false });
    const { container } = render(<LinkedFromCard tableId="t1" recordId="r1" />, { wrapper });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});

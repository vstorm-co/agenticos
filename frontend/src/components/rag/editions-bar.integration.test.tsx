import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { addedFile } from "@/lib/editions";
import type {
  EditionFile,
  EditionGroup,
  EditionPattern,
  GroupingChange,
  GroupingPreview,
} from "@/types/editions";
import type { KBDocumentQuery } from "@/types";
import type { GroupingTarget } from "./document-group-dialog";
import { EditionsBar } from "./editions-bar";

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));
const toastSuccess = vi.fn();
const toastError = vi.fn();
vi.mock("sonner", () => ({
  toast: {
    success: (message: string) => toastSuccess(message),
    error: (message: string) => toastError(message),
  },
}));

const PATTERN: EditionPattern = {
  kind: "simple",
  template: "{name} rev {version}",
  order: "letters",
  automatic: false,
};

function file(id: string, more: Partial<EditionFile> = {}): EditionFile {
  return {
    document_id: id,
    filename: `${id}.pdf`,
    label: null,
    position: null,
    is_duplicate: false,
    added_at: "2026-12-01T10:00:00Z",
    chunk_count: 3,
    indexed: true,
    decided_by: null,
    searched_now: true,
    searched_after: true,
    notes: [],
    ...more,
  };
}

/** What the backend holds, and what a name pattern would group. */
const server = {
  groups: [] as EditionGroup[],
  waiting: [] as EditionFile[],
  patterns: [] as EditionPattern[],
  proposed: [] as { name: string; files: string[] }[],
  documents: [] as object[],
};

/** The preview of a change: the last place of each document is current. */
function answer(change: GroupingChange): GroupingPreview {
  const named = new Set([
    ...change.not_editions,
    ...change.groups.flatMap((group) => group.files.map((each) => each.document_id)),
  ]);
  const proposed = !change.patterns?.length
    ? []
    : server.proposed.flatMap(({ name, files }) => {
        const left = files.filter((id) => !named.has(id));
        return left.length === 0
          ? []
          : [
              {
                id: null,
                name,
                files: left.map((id, at) => ({
                  document_id: id,
                  label: "",
                  position: at + 1,
                  is_duplicate: false,
                })),
              },
            ];
      });
  const groups = [...change.groups, ...proposed].map((group) => {
    const last = Math.max(...group.files.map((each) => each.position));
    return {
      id: group.id,
      name: group.name,
      files: group.files.map((each) =>
        file(each.document_id, {
          label: each.label || each.document_id,
          position: each.position,
          is_duplicate: each.is_duplicate,
          searched_after: each.position === last && !each.is_duplicate,
          notes: each.document_id.startsWith("odd") ? ["title_differs"] : [],
        }),
      ),
    };
  });
  const files = groups.flatMap((group) => group.files);
  return {
    preview_token: "preview-token",
    groups,
    unmatched: [file("poster")],
    totals: {
      documents: groups.length,
      files: files.length,
      leaving_search: files.filter((each) => !each.searched_after).length,
      returning_to_search: 0,
      unmatched: 1,
    },
  };
}

const get = vi.mocked(apiClient.get);
const post = vi.mocked(apiClient.post);
const saved = () => post.mock.calls.filter(([path]) => path === "/kb/kb-1/editions");

beforeEach(() => {
  vi.clearAllMocks();
  Object.assign(server, { groups: [], waiting: [], patterns: [], proposed: [], documents: [] });
  get.mockImplementation(async (path: string) => {
    const url = new URL(path, "http://console.example.com");
    if (url.pathname === "/kb/kb-1/documents") return { items: server.documents, total: 0 };
    if (url.pathname !== "/kb/kb-1/editions") return { id: url.pathname.split("/").at(-1) };
    const wanted = url.searchParams.get("name_contains") ?? "";
    const one = url.searchParams.get("group_id");
    const groups = server.groups.filter(
      (group) => (one === null || group.id === one) && group.name.includes(wanted),
    );
    const waiting = server.waiting.filter((each) => each.filename.includes(wanted));
    return {
      groups,
      groups_total: groups.length,
      patterns: server.patterns,
      waiting,
      waiting_total: waiting.length,
    };
  });
  post.mockImplementation(async (path: string, body?: unknown) =>
    path.endsWith("/preview") ? answer(body as GroupingChange) : {},
  );
});

function Bar({ target: first = null, mayEdit = true, onOpenFile = vi.fn() }: BarProps) {
  const [target, setTarget] = useState<GroupingTarget | null>(first);
  const [filter, setFilter] = useState<KBDocumentQuery["versions"]>();
  return (
    <EditionsBar
      kbId="kb-1"
      mayEdit={mayEdit}
      filter={filter}
      onFilter={setFilter}
      target={target}
      onTarget={setTarget}
      onOpenFile={onOpenFile}
    />
  );
}

interface BarProps {
  target?: GroupingTarget | null;
  mayEdit?: boolean;
  onOpenFile?: () => void;
}

function show(props: BarProps = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Bar {...props} />
    </QueryClientProvider>,
  );
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const row = (name: string) => {
  const item = button(`Open ${name}`).closest("li");
  if (!item) throw new Error(`${name} is in no row`);
  return within(item);
};
const tick = async (...files: string[]) => {
  for (const name of files) {
    await userEvent.click(screen.getByRole("checkbox", { name: `Select ${name}` }));
  }
};
const names = () =>
  screen.getAllByRole("button", { name: /^Open / }).map((each) => each.textContent);

describe("the versions of a knowledge base's documents", () => {
  it("offers a base nobody grouped only the way to start, and a reader nothing", async () => {
    const { unmount } = show();
    expect(await screen.findByRole("button", { name: "Group by name" })).toBeInTheDocument();
    expect(screen.queryByText(/several versions/)).not.toBeInTheDocument();
    unmount();

    show({ mayEdit: false });
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("says how many there are and filters the files by what a search reads", async () => {
    server.groups = [{ id: "g", name: "House rules", files: [file("a")] }];
    server.patterns = [PATTERN, { ...PATTERN, automatic: true }];
    show();
    expect(await screen.findByText("1 document in several versions")).toBeInTheDocument();
    expect(button("2 name patterns")).toBeInTheDocument();
    const filter = screen.getByLabelText("Show versions");
    expect(filter).toHaveDisplayValue("All files");
    await userEvent.selectOptions(filter, "Current versions only");
    expect(filter).toHaveValue("current");
    await userEvent.selectOptions(filter, "All files");
    expect(filter).toHaveValue("");
  });

  it("says when they could not be loaded, and tries again", async () => {
    get.mockRejectedValueOnce(new Error("down"));
    show();
    expect(await screen.findByText("The versions could not be loaded.")).toBeInTheDocument();
    await userEvent.click(button("Retry"));
    expect(await screen.findByRole("button", { name: "Group by name" })).toBeInTheDocument();
  });
});

describe("grouping by hand", () => {
  const target = () => ({ groupId: null, files: [addedFile(file("a")), addedFile(file("b"))] });

  it("orders, labels and names the files, and saves what the server has checked", async () => {
    show({ target: target() });
    expect(names()).toEqual(["a.pdf", "b.pdf"]);
    expect(button("Save")).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Version label of a.pdf"), "2026");
    await userEvent.click(button("Move a.pdf down"));
    expect(names()).toEqual(["b.pdf", "a.pdf"]);
    // Which one is current follows at once, before the server has said anything.
    expect(row("b.pdf").getByText("Current")).toBeInTheDocument();
    expect(row("a.pdf").getByText("Older version")).toBeInTheDocument();
    // Numbered only where nobody and no pattern has named the version.
    expect(row("b.pdf").getByText("v2")).toBeInTheDocument();
    expect(row("a.pdf").queryByText("v1")).not.toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    await userEvent.type(screen.getByLabelText("Document name"), "House rules");
    await waitFor(() => expect(button("Save")).toBeEnabled());
    expect(screen.getByText(/1 document with versions · 1 file becomes/)).toBeInTheDocument();
    expect(screen.getByText(/Published agents and workflows answer from/)).toBeInTheDocument();

    // An edit has to be checked before it can be saved, which it is by itself.
    expect(screen.queryByRole("button", { name: "Mark as duplicates" })).not.toBeInTheDocument();
    await tick("a.pdf", "b.pdf");
    await userEvent.click(button("Same version, search both"));
    expect(button("Save")).toBeDisabled();
    expect(screen.getAllByText("Current")).toHaveLength(2);
    expect(row("a.pdf").getByText("Same version as b.pdf")).toBeInTheDocument();
    // The one listed first stays, whichever was ticked first, and nothing stays ticked.
    await tick("a.pdf", "b.pdf");
    await userEvent.click(button("Mark as duplicates"));
    expect(row("a.pdf").getByText("Duplicate")).toBeInTheDocument();
    expect(row("a.pdf").getByText("Duplicate of b.pdf")).toBeInTheDocument();
    await waitFor(() => expect(button("Save")).toBeEnabled());
    await userEvent.click(button("Save"));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Versions saved"));
    expect(saved()).toEqual([
      [
        "/kb/kb-1/editions",
        {
          preview_token: "preview-token",
          not_editions: [],
          groups: [
            {
              id: null,
              name: "House rules",
              files: [
                { document_id: "b", label: "b", position: 1, is_duplicate: false },
                { document_id: "a", label: "2026", position: 1, is_duplicate: true },
              ],
            },
          ],
        },
      ],
    ]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("makes a duplicate a version of its own again, and unticks a file", async () => {
    show({ target: target() });
    await tick("a.pdf", "b.pdf", "b.pdf");
    expect(screen.queryByRole("button", { name: "Mark as duplicates" })).not.toBeInTheDocument();
    await tick("b.pdf");
    await userEvent.click(button("Mark as duplicates"));
    await userEvent.click(button("Make b.pdf a version of its own"));
    expect(screen.queryByText("Duplicate")).not.toBeInTheDocument();
  });

  it("starts with the newest file on top, however they were listed", () => {
    const newest = addedFile(file("new", { added_at: "2026-12-05T10:00:00Z" }));
    show({ target: { groupId: null, files: [addedFile(file("old")), newest] } });
    expect(names()).toEqual(["new.pdf", "old.pdf"]);
  });

  it("says which files cannot be searched yet or were added twice", async () => {
    server.groups = [
      {
        id: "g",
        name: "House rules",
        files: [
          file("first", { filename: "rules.pdf", position: 1 }),
          file("again", { filename: "rules.pdf", position: 1, added_at: "2026-12-02T10:00:00Z" }),
          file("new", { position: 2, indexed: false }),
        ],
      },
    ];
    show({ target: { groupId: "g", files: [] } });
    await screen.findByDisplayValue("House rules");
    expect(row("new.pdf").getByText("Not indexed yet")).toBeInTheDocument();
    expect(screen.getAllByText("Current")).toHaveLength(1);
    expect(screen.getByText("Duplicate")).toBeInTheDocument();
    expect(screen.getByText("Duplicate of rules.pdf")).toBeInTheDocument();
  });

  it("shows how it looks now when something had changed since", async () => {
    show({ target: target() });
    await userEvent.type(screen.getByLabelText("Document name"), "House rules");
    await waitFor(() => expect(button("Save")).toBeEnabled());
    post.mockRejectedValueOnce(
      new ApiError(409, "Changed", { error: { code: "GROUPING_CHANGED", message: "Changed" } }),
    );
    await userEvent.click(button("Save"));
    expect(await screen.findByText(/had changed since you opened it/)).toBeInTheDocument();
    await waitFor(() => expect(button("Save")).toBeEnabled());
    await userEvent.click(button("Save"));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Versions saved"));
  });

  it("keeps the dialog open and says why when it cannot be checked or saved", async () => {
    show({ target: target() });
    const taken = "This knowledge base already has a document named 'House rules'.";
    post.mockRejectedValueOnce(new ApiError(400, taken, { error: { code: "X", message: taken } }));
    await userEvent.type(screen.getByLabelText("Document name"), "House rules");
    expect(await screen.findByText(taken)).toBeInTheDocument();
    expect(button("Save")).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Document name"), " 2");
    await waitFor(() => expect(button("Save")).toBeEnabled());
    expect(screen.queryByText(taken)).not.toBeInTheDocument();
    const down = "The database is away.";
    post.mockRejectedValueOnce(new ApiError(503, down, { error: { code: "X", message: down } }));
    await userEvent.click(button("Save"));
    await waitFor(() => expect(toastError).toHaveBeenCalledWith(down));
    expect(button("Save")).toBeEnabled();
  });

  it("asks again when a check failed for a reason that is over", async () => {
    show({ target: target() });
    const down = "The database is away.";
    post.mockRejectedValueOnce(new ApiError(503, down, { error: { code: "X", message: down } }));
    await userEvent.type(screen.getByLabelText("Document name"), "House rules");
    expect(await screen.findByText(down)).toBeInTheDocument();
    await userEvent.click(button("Retry"));
    await waitFor(() => expect(button("Save")).toBeEnabled());
    expect(screen.queryByText(down)).not.toBeInTheDocument();
  });

  it("adds files to a document that exists, found by its name, and more files by theirs", async () => {
    server.groups = [
      { id: "g", name: "House rules", files: [file("old", { label: "2025", position: 1 })] },
    ];
    server.documents = [
      {
        id: "c",
        filename: "c.pdf",
        created_at: "2026-12-02T10:00:00Z",
        chunk_count: 2,
        vector_document_id: "v-c",
        edition: null,
      },
    ];
    show({ target: { groupId: null, files: [addedFile(file("a"))] } });
    await userEvent.type(
      screen.getByRole("searchbox", { name: "Add to an existing document instead" }),
      "nothing{Enter}",
    );
    expect(await screen.findByText("Nothing found.")).toBeInTheDocument();
    const existing = screen.getByRole("searchbox", { name: "Add to an existing document instead" });
    await userEvent.clear(existing);
    await userEvent.type(existing, "House{Enter}");
    await userEvent.click(await screen.findByRole("button", { name: /House rules/ }));

    expect(await screen.findByDisplayValue("House rules")).toBeInTheDocument();
    expect(names()).toEqual(["a.pdf", "old.pdf"]);
    await userEvent.type(screen.getByRole("searchbox", { name: "Add another file" }), "c{Enter}");
    await userEvent.click(await screen.findByRole("button", { name: "c.pdf" }));
    expect(names()).toEqual(["c.pdf", "a.pdf", "old.pdf"]);
    // One that was added here is only not added any more.
    await userEvent.click(button("Take a.pdf out"));
    expect(names()).toEqual(["c.pdf", "old.pdf"]);
    expect(screen.queryByText("Taken out")).not.toBeInTheDocument();
  });

  it("checks at once what taking a file out of its document comes to, and puts it back", async () => {
    server.groups = [
      { id: "g", name: "House rules", files: [file("a", { position: 1, label: "2025" })] },
    ];
    show({ target: { groupId: "g", files: [], takeOutId: "a" } });
    // The document is left without files, and is still there to put the file back in.
    await waitFor(() => expect(button("Save")).toBeEnabled());
    expect(post).toHaveBeenCalledWith("/kb/kb-1/editions/preview", {
      groups: [],
      not_editions: ["a"],
    });
    await userEvent.click(button("Put a.pdf back"));
    expect(names()).toEqual(["a.pdf"]);
  });

  it("says when the document is gone or cannot be read", async () => {
    const { unmount } = show({ target: { groupId: "g", files: [] } });
    expect(await screen.findByText(/This document no longer exists/)).toBeInTheDocument();
    unmount();

    server.groups = [{ id: "g", name: "House rules", files: [file("a")] }];
    const answering = get.getMockImplementation();
    get.mockRejectedValue(new Error("down"));
    show({ target: { groupId: "g", files: [] } });
    const dialog = await screen.findByRole("dialog");
    const retry = await within(dialog).findByRole("button", { name: "Retry" });
    if (answering) get.mockImplementation(answering);
    await userEvent.click(retry);
    expect(await screen.findByDisplayValue("House rules")).toBeInTheDocument();
  });
});

describe("grouping by name", () => {
  beforeEach(() => {
    server.proposed = [
      { name: "House rules", files: ["rules A", "rules B"] },
      { name: "Menu", files: ["odd menu A", "menu B"] },
    ];
  });

  const template = () => screen.getByLabelText("File name looks like");

  async function open() {
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Group by name" }));
    expect(button("Preview")).toBeDisabled();
    await userEvent.type(template(), "{{name} rev {{version}");
    await userEvent.click(button("Preview"));
    await screen.findByRole("region", { name: "House rules" });
  }

  it("explains the placeholders on an example", async () => {
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Group by name" }));
    expect(screen.getByText("Booking terms 4734B.pdf")).toBeInTheDocument();
    expect(screen.getByText(/What tells the versions apart/)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Type"), "Regular expression");
    expect(screen.getByText(/Name the groups/)).toBeInTheDocument();
    expect(screen.queryByText("Booking terms 4734B.pdf")).not.toBeInTheDocument();
  });

  it("shows what the pattern groups and saves the groups, the pattern and the switch", async () => {
    await open();
    expect(
      screen.getByText(/2 documents with versions · 2 files become older versions/),
    ).toBeInTheDocument();
    expect(screen.getByText("Different title")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "poster.pdf", hidden: true })).toBeInTheDocument();

    const automatic = screen.getByRole("switch", { name: "Group new files automatically" });
    expect(automatic).not.toBeChecked();
    await userEvent.click(button("Take odd menu A.pdf out"));
    // Part of what is saved, so it is checked too, and the edits stay.
    await userEvent.click(automatic);
    expect(button("Save")).toBeDisabled();
    await waitFor(() => expect(button("Save")).toBeEnabled());
    await userEvent.click(button("Save"));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Versions saved"));
    expect(saved()[0]?.[1]).toMatchObject({
      patterns: [{ ...PATTERN, automatic: true }],
      not_editions: ["odd menu A"],
      groups: [{ name: "House rules" }, { name: "Menu", files: [{ document_id: "menu B" }] }],
    });
  });

  it("puts back the first file of a new document after another check", async () => {
    await open();
    const rules = () => within(screen.getByRole("region", { name: "House rules" }));
    await userEvent.click(button("Take rules A.pdf out"));
    await waitFor(() => expect(button("Save")).toBeEnabled());
    expect(screen.getByText("Taken out")).toBeInTheDocument();
    await userEvent.click(button("Put rules A.pdf back"));
    expect(rules().getByText("rules A.pdf")).toBeInTheDocument();
    expect(rules().getByText("rules B.pdf")).toBeInTheDocument();
  });

  it("forgets what was edited when a pattern changes", async () => {
    await open();
    await userEvent.click(button("Take rules A.pdf out"));
    await userEvent.selectOptions(screen.getByLabelText("Versions are"), "numbers");
    expect(screen.queryByText("Taken out")).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "House rules" })).not.toBeInTheDocument();
    expect(button("Preview")).toBeEnabled();
  });

  it("keeps several patterns, and says what is wrong beside the one it is about", async () => {
    server.patterns = [PATTERN];
    show();
    await userEvent.click(await screen.findByRole("button", { name: "1 name pattern" }));
    await userEvent.click(button("Add another pattern"));
    expect(button("Preview")).toBeDisabled();
    expect(screen.getByText("The first pattern that fits a file is used.")).toBeInTheDocument();
    const second = within(screen.getByRole("region", { name: "Pattern 2" }));
    const input = second.getByLabelText("File name looks like");
    const message = "The pattern needs {version}.";
    post.mockRejectedValueOnce(
      new ApiError(422, "Invalid", {
        error: {
          code: "VALIDATION_ERROR",
          message: "Invalid",
          details: { fields: [{ field: "patterns.1", message }] },
        },
      }),
    );
    await userEvent.type(input, "{{name}{Enter}");
    await waitFor(() => expect(input).toBeInvalid());
    expect(input).toHaveAccessibleDescription(message);

    await userEvent.type(input, " v{{version}{Enter}");
    await waitFor(() => expect(button("Save")).toBeEnabled());
    expect(input).toBeValid();
    await userEvent.click(button("Save"));
    await waitFor(() => expect(saved()).toHaveLength(1));
    expect(saved()[0]?.[1]).toMatchObject({
      patterns: [PATTERN, { ...PATTERN, template: "{name} v{version}" }],
    });
  });

  it("can be saved when nothing fits yet", async () => {
    server.proposed = [];
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Group by name" }));
    await userEvent.type(template(), "{{name} rev {{version}{Enter}");
    expect(await screen.findByText(/No ungrouped file fits/)).toBeInTheDocument();
    expect(button("Save")).toBeEnabled();
  });

  it("finds one document among many, a page at a time", async () => {
    server.proposed = Array.from({ length: 23 }, (_, at) => ({
      name: `Hall ${String(at + 1).padStart(2, "0")}`,
      files: [`hall ${at + 1} A`],
    }));
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Group by name" }));
    await userEvent.type(template(), "{{name} {{version}{Enter}");
    await screen.findByRole("region", { name: "Hall 01" });
    expect(screen.getAllByRole("region", { name: /^Hall/ })).toHaveLength(10);
    await userEvent.type(screen.getByRole("searchbox", { name: /Find a document/ }), "hall 23");
    expect(screen.getAllByRole("region", { name: /^Hall/ })).toHaveLength(1);
    await userEvent.type(screen.getByRole("searchbox", { name: /Find a document/ }), "4");
    expect(screen.getByText("Nothing found.")).toBeInTheDocument();
  });

  it("removes the last pattern and leaves what it grouped", async () => {
    server.patterns = [PATTERN];
    show();
    await userEvent.click(await screen.findByRole("button", { name: "1 name pattern" }));
    await userEvent.click(button("Remove pattern 1"));
    expect(screen.getByText(/Documents that were grouped stay grouped/)).toBeInTheDocument();
    await userEvent.click(button("Preview"));
    await waitFor(() => expect(button("Save")).toBeEnabled());
    await userEvent.click(button("Save"));
    await waitFor(() => expect(saved()).toHaveLength(1));
    expect(saved()[0]?.[1]).toMatchObject({ groups: [], patterns: [] });
  });
});

describe("files waiting for a decision", () => {
  beforeEach(() => {
    server.patterns = [PATTERN];
    server.waiting = [file("poster"), file("map")];
  });

  async function open(props: BarProps = {}) {
    show(props);
    await userEvent.click(
      await screen.findByRole("button", { name: "2 files are not grouped yet" }),
    );
    await screen.findByRole("button", { name: "Open poster.pdf" });
  }

  it("says that files are versions of nothing", async () => {
    await open();
    expect(button("Not a version of anything")).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "Select poster.pdf" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select map.pdf" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select map.pdf" }));
    await userEvent.click(button("Not a version of anything"));
    expect(screen.getByText("This file is not a version of anything?")).toBeInTheDocument();
    const down = "The database is away.";
    post.mockRejectedValueOnce(new ApiError(503, down, { error: { code: "X", message: down } }));
    await userEvent.click(button("Not a version of anything"));
    await waitFor(() => expect(toastError).toHaveBeenCalledWith(down));
    await userEvent.click(button("Not a version of anything"));
    await waitFor(() => expect(saved()).toHaveLength(1));
    expect(saved()[0]?.[1]).toMatchObject({ groups: [], not_editions: ["poster"] });
  });

  it("adds files to a document in the dialog that does that", async () => {
    await open();
    await userEvent.click(screen.getByRole("checkbox", { name: "Select poster.pdf" }));
    await userEvent.click(button("Add to a document"));
    expect(await screen.findByText("Versions of one document")).toBeInTheDocument();
    expect(names()).toEqual(["poster.pdf"]);
  });

  it("is only to be read without write access, and a file can be opened", async () => {
    const onOpenFile = vi.fn();
    await open({ mayEdit: false, onOpenFile });
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add to a document/ })).not.toBeInTheDocument();
    await userEvent.click(button("Open poster.pdf"));
    await waitFor(() => expect(onOpenFile).toHaveBeenCalledWith({ id: "poster" }));
    get.mockRejectedValueOnce(
      new ApiError(404, "Gone", { error: { code: "NOT_FOUND", message: "Gone" } }),
    );
    await userEvent.click(button("Open map.pdf"));
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("Gone"));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search" }), "zzz");
    expect(await screen.findByText("Nothing found.")).toBeInTheDocument();
  });
});

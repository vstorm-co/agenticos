import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentProps } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { KBDocument } from "@/types";
import { ApiError } from "@/lib/api-error";
import { DocumentsTable } from "./documents-table";

const toastError = vi.fn();
vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: (message: string) => toastError(message) },
}));

const download = vi.fn().mockResolvedValue(undefined);
vi.mock("@/lib/rag-api", () => ({ kbDocumentAccess: () => ({ download }) }));

const stored: KBDocument = {
  id: "doc-1",
  collection_name: "knowledge",
  filename: "handbook.pdf",
  filetype: "pdf",
  filesize: 100,
  status: "stored",
  error_message: null,
  vector_document_id: null,
  chunk_count: 0,
  has_file: true,
  has_parsed_content: true,
  created_at: "2026-11-25T10:00:00Z",
  completed_at: null,
  parser: "liteparse",
  image_description_model: null,
  embedding_model: null,
  was_overridden: false,
  organizational_unit: null,
};

function show(overrides: Partial<ComponentProps<typeof DocumentsTable>> = {}) {
  const props: ComponentProps<typeof DocumentsTable> = {
    kbId: "kb-1",
    documents: [stored],
    documentsTotal: 1,
    page: 0,
    pageSize: 20,
    isLoading: false,
    mayEdit: true,
    onPage: vi.fn(),
    onPreview: vi.fn(),
    onRemove: vi.fn(),
    onParse: vi.fn().mockResolvedValue([]),
    onRetry: vi.fn().mockResolvedValue(undefined),
    onChooseFiles: vi.fn(),
    ...overrides,
  };
  render(<DocumentsTable {...props} />);
  return props;
}

describe("stored knowledge content", () => {
  it("queues only selected stored originals and keeps failures checked", async () => {
    const onParse = vi.fn().mockResolvedValue(["doc-1"]);
    show({
      onParse,
      documents: [
        stored,
        { ...stored, id: "b", filename: "b.txt" },
        { ...stored, id: "c", filename: "c.txt", parse_state: "parsing" },
        { ...stored, id: "d", filename: "d.txt", status: "done" },
      ],
    });
    expect(screen.getAllByRole("checkbox")).toHaveLength(3);
    await userEvent.click(screen.getByRole("checkbox", { name: /Select all stored/ }));
    const second = screen.getByRole("checkbox", { name: "Select b.txt" });
    await userEvent.click(second);
    expect(screen.getByRole("button", { name: "Parse selected (1)" })).toBeEnabled();
    await userEvent.click(second);
    await userEvent.click(screen.getByRole("button", { name: "Parse selected (2)" }));
    expect(onParse).toHaveBeenCalledExactlyOnceWith(["doc-1", "b"]);
    expect(second).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Select handbook.pdf" })).not.toBeChecked();
  });

  it("labels the file as unindexed and runs indexing only after an explicit click", async () => {
    let finish: () => void = () => {};
    const onRetry = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          finish = resolve;
        }),
    );
    show({ onRetry });
    expect(screen.getByText("Stored · not indexed")).toBeInTheDocument();
    const index = screen.getByRole("button", { name: "Index handbook.pdf" });
    expect(index.parentElement).toHaveClass("items-center", "flex-wrap");
    expect(index.parentElement).toContainElement(screen.getByText("Stored · not indexed"));
    expect(onRetry).not.toHaveBeenCalled();
    await userEvent.click(index);
    expect(index).toBeDisabled();
    await userEvent.click(index);
    expect(onRetry).toHaveBeenCalledExactlyOnceWith(stored);
    await act(async () => finish());
    await waitFor(() => expect(index).toBeEnabled());
  });

  it("opens the preview from either line of the document without changing its accessible name", async () => {
    const doc = { ...stored, status: "done" as const, chunk_count: 1 };
    const { onPreview } = show({ documents: [doc] });
    const preview = screen.getByRole("button", { name: doc.filename });
    expect(preview).toHaveAccessibleDescription("pdf · 100 B · 1 chunk");
    const user = userEvent.setup();
    await user.click(within(preview).getByText("pdf · 100 B · 1 chunk"));
    await user.click(within(preview).getByText(doc.filename));
    expect(onPreview).toHaveBeenCalledTimes(2);
    expect(onPreview).toHaveBeenCalledWith(doc);
  });

  it("opens a document from a button in its row, and offers none where there is nothing to open", async () => {
    const { onPreview } = show({
      documents: [
        stored,
        { ...stored, id: "gone", filename: "gone.pdf", has_file: false, has_parsed_content: false },
      ],
    });
    await userEvent.click(screen.getByRole("button", { name: `Open ${stored.filename}` }));
    expect(onPreview).toHaveBeenCalledWith(stored);
    expect(screen.queryByRole("button", { name: "Open gone.pdf" })).toBeNull();
  });

  it("previews a parsed-only snapshot without offering a missing original or indexing", async () => {
    const props = show({ documents: [{ ...stored, has_file: false }] });
    await userEvent.click(screen.getByRole("button", { name: "handbook.pdf" }));
    expect(props.onPreview).toHaveBeenCalledWith({ ...stored, has_file: false });
    expect(screen.queryByRole("button", { name: "Download file" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Index / })).not.toBeInTheDocument();
  });

  it("downloads the original independently of the vector index", async () => {
    download.mockClear();
    show();
    await userEvent.click(screen.getByRole("button", { name: "More actions for handbook.pdf" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Download file" }));
    expect(download).toHaveBeenCalledOnce();
  });

  it("uses the same download and remove actions from the compact menu", async () => {
    download.mockClear();
    const { onRemove, onPreview } = show();
    const menu = screen.getByRole("button", { name: "More actions for handbook.pdf" });
    await userEvent.click(menu);
    await userEvent.click(screen.getByRole("menuitem", { name: "Preview file" }));
    expect(onPreview).toHaveBeenCalledExactlyOnceWith(stored);
    await userEvent.click(menu);
    await userEvent.click(screen.getByRole("menuitem", { name: "Download file" }));
    expect(download).toHaveBeenCalledOnce();
    await userEvent.click(menu);
    await userEvent.click(screen.getByRole("menuitem", { name: "Remove document" }));
    expect(onRemove).toHaveBeenCalledExactlyOnceWith(stored);
  });

  it("allows another download after the first request was refused", async () => {
    download.mockClear().mockRejectedValueOnce(new ApiError(403, "Download refused"));
    show();
    const user = userEvent.setup();
    const menu = screen.getByRole("button", { name: "More actions for handbook.pdf" });
    const request = async () => {
      await user.click(menu);
      await user.click(screen.getByRole("menuitem", { name: "Download file" }));
    };
    await request();
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("Download refused"));
    await request();
    expect(download).toHaveBeenCalledTimes(2);
  });

  it("offers no actions to a viewer when both the file and preview are unavailable", () => {
    show({
      mayEdit: false,
      documents: [{ ...stored, has_file: false, has_parsed_content: false }],
    });
    expect(screen.getByText(stored.filename)).toBeVisible();
    expect(screen.queryByRole("button", { name: /handbook.pdf/ })).toBeNull();
  });

  it("only offers download in the compact menu for a viewer", async () => {
    show({ mayEdit: false });
    await userEvent.click(screen.getByRole("button", { name: "More actions for handbook.pdf" }));
    expect(screen.getByRole("menuitem", { name: "Download file" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Remove document" })).toBeNull();
  });

  it("offers retry for a failed original and respects read-only resource access", () => {
    const { unmount } = render(
      <DocumentsTable
        kbId="kb-1"
        documents={[{ ...stored, status: "error" }]}
        documentsTotal={1}
        page={0}
        pageSize={20}
        isLoading={false}
        mayEdit
        onPage={vi.fn()}
        onPreview={vi.fn()}
        onRemove={vi.fn()}
        onParse={vi.fn()}
        onRetry={vi.fn()}
        onChooseFiles={vi.fn()}
      />,
    );
    expect(screen.getByRole("button", { name: "Retry handbook.pdf" })).toBeInTheDocument();
    unmount();
    show({ mayEdit: false });
    expect(screen.queryByRole("button", { name: /Index / })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove document/ })).not.toBeInTheDocument();
  });

  it("does not expose unavailable previews or start another processing attempt", () => {
    show({
      documents: [{ ...stored, status: "processing", has_file: false, has_parsed_content: false }],
    });
    expect(screen.queryByRole("button", { name: "handbook.pdf" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Index / })).not.toBeInTheDocument();
  });
});

function failedDocument(overrides: Partial<KBDocument> = {}): KBDocument {
  return {
    ...stored,
    filename: "scan.png",
    filetype: "png",
    status: "error",
    error_message: "Docling found no text in this file.",
    ...overrides,
  };
}
function showFailed(doc: KBDocument, mayEdit = true, onRetry = vi.fn(async () => {})) {
  show({ documents: [doc], mayEdit, onRetry });
  return onRetry;
}

describe("retrying a failed document", () => {
  beforeEach(() => toastError.mockReset());

  it("asks for a retry from the icon beside Failed", async () => {
    const doc = failedDocument();
    const onRetry = showFailed(doc);

    await userEvent.click(screen.getByRole("button", { name: "Retry scan.png" }));

    expect(onRetry).toHaveBeenCalledWith(doc);
  });

  it("says why when the retry is refused", async () => {
    const refused = vi.fn(async () => {
      throw new ApiError(400, "This collection's parser no longer reads '.png' files", {
        error: {
          code: "BAD_REQUEST",
          message: "This collection's parser no longer reads '.png' files",
        },
      });
    });
    showFailed(failedDocument(), true, refused);

    await userEvent.click(screen.getByRole("button", { name: "Retry scan.png" }));

    await waitFor(() => expect(toastError).toHaveBeenCalled());
  });

  it.each([
    ["a finished document", failedDocument({ status: "done" }), true],
    ["a document with no stored file", failedDocument({ has_file: false }), true],
    ["someone who cannot edit the collection", failedDocument(), false],
  ])("offers no retry for %s", (_, doc, mayEdit) => {
    showFailed(doc, mayEdit);

    expect(screen.queryByRole("button", { name: /^Retry/ })).toBeNull();
  });
});

describe("picture description warning", () => {
  const done: KBDocument = { ...stored, status: "done", completed_at: "2026-11-25T10:01:00Z" };
  const warned = (failed: number, total: number, status = "done"): KBDocument => ({
    ...done,
    status,
    ingestion_warnings: { image_description: { failed, total } },
  });

  it.each([
    [1, 4, "Pictures not described: 1 of 4"],
    [3, 4, "Pictures not described: 3 of 4"],
  ])("tells how many pictures failed (%i of %i)", (failed, total, text) => {
    show({ documents: [warned(failed, total)] });
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it.each([1, 3])("retries %i missing descriptions on a finished document", async (failed) => {
    const doc = warned(failed, 8);
    const onRetry = vi.fn().mockResolvedValue(undefined);
    show({ documents: [doc], onRetry });
    const retry = screen.getByRole("button", {
      name: "Retry missing picture descriptions in handbook.pdf",
    });
    await userEvent.click(retry);
    expect(onRetry).toHaveBeenCalledExactlyOnceWith(doc);
  });

  it.each([
    [false, true],
    [true, false],
  ])(
    "keeps the warning without offering an unavailable retry (edit=%s, file=%s)",
    (mayEdit, hasFile) => {
      show({ documents: [{ ...warned(1, 8), has_file: hasFile }], mayEdit });
      expect(screen.getByText("Pictures not described: 1 of 8")).toBeVisible();
      expect(screen.queryByRole("button", { name: /Retry missing/ })).toBeNull();
    },
  );

  it("keeps a failed retry visible and actionable without marking the whole document failed", () => {
    show({ documents: [{ ...warned(1, 8), error_message: "Previous index kept" }] });
    expect(screen.getByText("Previous index kept")).toBeVisible();
    expect(screen.getByRole("button", { name: /Retry missing/ })).toBeEnabled();
  });

  it("is silent without a warning, with none failed, or when the document is not done", () => {
    show({
      documents: [
        { ...done, id: "a", filename: "a.pdf" },
        { ...done, id: "b", filename: "b.pdf", ingestion_warnings: null },
        { ...warned(0, 4), id: "c", filename: "c.pdf" },
        { ...warned(2, 4, "error"), id: "d", filename: "d.pdf" },
        { ...warned(2, 4, "processing"), id: "e", filename: "e.pdf" },
      ],
      documentsTotal: 5,
    });
    expect(screen.queryByText(/Pictures not described/)).toBeNull();
  });
});

describe("paging", () => {
  it("numbers the pages of a collection larger than one", async () => {
    const props = show({ documentsTotal: 45, page: 1 });

    expect(screen.getByText("21–40 of 45")).toBeVisible();
    expect(screen.getByText("2 / 3")).toBeVisible();
    expect(screen.queryByText("45 documents")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(props.onPage).toHaveBeenCalledWith(2);
    await userEvent.click(screen.getByRole("button", { name: "Previous page" }));
    expect(props.onPage).toHaveBeenCalledWith(0);
  });

  it("shows no pager when everything fits on one page", () => {
    show({ documentsTotal: 1 });

    expect(screen.queryByRole("button", { name: "Next page" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Load more/ })).toBeNull();
  });
});

describe("the parser column", () => {
  it("is left out while every file was read by the same one", () => {
    show({});
    expect(screen.queryByRole("columnheader", { name: /Parsed with/ })).toBeNull();
  });
});

describe("document column menus", () => {
  const open = (name: RegExp) =>
    userEvent.click(within(screen.getByRole("columnheader", { name })).getByRole("button"));
  it("combines a name, parser and status with the existing sort", async () => {
    const onQuery = vi.fn();
    const query = { sort_by: "filename", direction: "asc", status: "processing" } as const;
    show({ onQuery, query, documentsTotal: 45 });
    await open(/Name/);
    await userEvent.type(screen.getByRole("searchbox"), "  A_&% B{Enter}");
    expect(onQuery).toHaveBeenLastCalledWith({ ...query, name_contains: "A_&% B" });
    await open(/Parsed with/);
    await userEvent.click(screen.getByRole("button", { name: "pymupdf" }));
    expect(onQuery).toHaveBeenLastCalledWith({ ...query, parser: "pymupdf" });
    await open(/Status/);
    await userEvent.click(screen.getByRole("button", { name: "Missing picture descriptions" }));
    expect(onQuery).toHaveBeenLastCalledWith({ ...query, status: "missing_pictures" });
    await open(/Status/);
    await userEvent.click(screen.getByRole("button", { name: "All" }));
    expect(onQuery).toHaveBeenLastCalledWith({ ...query, status: undefined });
  });
  it("switches the sort column and clears the active order on a second click", async () => {
    const onQuery = vi.fn();
    show({ onQuery, query: { sort_by: "parser", direction: "desc", name_contains: "guide" } });
    await open(/Status/);
    await userEvent.click(screen.getByRole("button", { name: "Sort ascending" }));
    expect(onQuery).toHaveBeenLastCalledWith({
      sort_by: "status",
      direction: "asc",
      name_contains: "guide",
    });
    await open(/Parsed with/);
    await userEvent.click(screen.getByRole("button", { name: "Sort descending" }));
    expect(onQuery).toHaveBeenLastCalledWith({
      name_contains: "guide",
      sort_by: undefined,
      direction: undefined,
    });
  });
  it("offers a reset when no document matches", async () => {
    const onQuery = vi.fn();
    show({ onQuery, query: { status: "error" }, documents: [], documentsTotal: 0 });
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(onQuery).toHaveBeenCalledWith({});
  });
});

describe("files that are versions of one document", () => {
  const indexed: KBDocument = { ...stored, status: "done", vector_document_id: "v-1" };
  const edition = {
    group_id: "g",
    document: "House rules",
    label: "2025",
    number: 1,
    count: 2,
    searched: false,
    duplicate: false,
    decided_by: "pattern" as const,
  };
  const old: KBDocument = { ...indexed, id: "old", filename: "rules 2025.pdf", edition };
  const current: KBDocument = {
    ...indexed,
    id: "new",
    filename: "rules 2026.pdf",
    edition: { ...edition, label: "rules 2026", number: 2, searched: true, decided_by: "person" },
  };
  const menu = async (at: number) => {
    const [, ...rows] = screen.getAllByRole("row");
    const row = rows[at];
    if (!row) throw new Error("no such row");
    await userEvent.click(within(row).getAllByRole("button").at(-1) ?? row);
  };

  it("marks which version a file is, of which document, and whether it is searched", () => {
    const twin = { ...old, id: "twin", edition: { ...edition, duplicate: true } };
    const late = { ...old, id: "late", vector_document_id: null };
    show({ documents: [old, current, twin, late] });
    const [, first, second, third, fourth] = screen.getAllByRole("row");
    if (!first || !second || !third || !fourth) throw new Error("four rows expected");
    expect(within(first).getByText("2025")).toBeInTheDocument();
    expect(first).not.toHaveTextContent("v1");
    expect(first).toHaveTextContent("Older version");
    expect(first).toHaveTextContent("House rules");
    expect(within(first).getByTitle("Grouped by a name pattern")).toBeInTheDocument();
    // A label that is only the file's own name says nothing the row does not.
    expect(within(second).getByText("v2")).toBeInTheDocument();
    expect(second).toHaveTextContent("Current");
    expect(within(second).getByTitle("Grouped by a person")).toBeInTheDocument();
    expect(third).toHaveTextContent("Duplicate");
    expect(fourth).toHaveTextContent("Not indexed yet");
  });

  it("groups the selected files, whether or not they are indexed", async () => {
    const onGroup = vi.fn();
    show({ onGroup, documents: [stored, indexed, old].map((d, at) => ({ ...d, id: `${at}` })) });
    const boxes = screen.getAllByRole("checkbox", { name: /^Select (handbook|rules)/ });
    expect(boxes).toHaveLength(3);
    for (const box of boxes.slice(1)) await userEvent.click(box);
    await userEvent.click(
      screen.getByRole("button", { name: "These 2 are versions of one document" }),
    );
    expect(onGroup.mock.calls[0]?.[0].map((doc: KBDocument) => doc.id)).toEqual(["1", "2"]);
  });

  it("changes a wrong placement from the file's own menu", async () => {
    const asked = { onGroup: vi.fn(), onEditVersions: vi.fn(), onNotAVersion: vi.fn() };
    show({ ...asked, documents: [old, indexed] });
    await menu(0);
    expect(screen.queryByRole("menuitem", { name: "Add to a document" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("menuitem", { name: "Edit versions" }));
    expect(asked.onEditVersions).toHaveBeenCalledWith(old);
    await menu(0);
    await userEvent.click(screen.getByRole("menuitem", { name: "Not a version of this document" }));
    expect(asked.onNotAVersion).toHaveBeenCalledWith(old);
    await menu(1);
    await userEvent.click(screen.getByRole("menuitem", { name: "Add to a document" }));
    expect(asked.onGroup).toHaveBeenCalledWith([indexed]);
  });

  it("only shows the versions to somebody without write access", async () => {
    show({ mayEdit: false, onGroup: vi.fn(), onEditVersions: vi.fn(), documents: [old] });
    expect(screen.getByText("2025")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    await menu(0);
    expect(screen.queryByRole("menuitem", { name: "Edit versions" })).not.toBeInTheDocument();
  });
});

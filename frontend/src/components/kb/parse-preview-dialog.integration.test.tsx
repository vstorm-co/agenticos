import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  DocumentPreviewDialog,
  ParsePreviewDialog,
  useStagedUploads,
  type StagedFile,
} from "./parse-preview-dialog";
import { apiClient } from "@/lib/api-client";
import type { KBDocument } from "@/types";

/**
 * Upload, parse, look, then index.
 *
 * Files arrive as stored originals; the dialog parses them without indexing,
 * shows each beside what it became with its chunks numbered, and indexes the
 * batch only when asked.
 */

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
vi.mock("@/components/chat/markdown-content", () => ({
  MarkdownContent: ({ content }: { content: string }) => <div>{content}</div>,
}));
vi.mock("@/components/files/file-content", () => ({
  FileContent: ({ name }: { name: string }) => <div>original of {name}</div>,
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const PARSED = {
  id: "doc-1",
  filename: "manual.pdf",
  parser: "pymupdf",
  chunk_count: 2,
  has_text: true,
  pages: [{ page_num: 1, chunks: ["the first chunk", "the second chunk"], has_text: true }],
};

function row(parse_state: KBDocument["parse_state"], extra: Partial<KBDocument> = {}): KBDocument {
  return {
    id: "doc-1",
    collection_name: "manuals",
    filename: "manual.pdf",
    filetype: "application/pdf",
    filesize: 10,
    status: "stored",
    error_message: null,
    vector_document_id: null,
    chunk_count: 0,
    has_file: true,
    has_parsed_content: parse_state === "parsed",
    parse_state,
    created_at: "2026-12-08T10:00:00Z",
    completed_at: null,
    parser: "pymupdf",
    image_description_model: null,
    embedding_model: null,
    was_overridden: false,
    organizational_unit: null,
    ...extra,
  };
}

const STORED: StagedFile = {
  key: "0",
  filename: "manual.pdf",
  upload: "stored",
  documentId: "doc-1",
};

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function show(items: StagedFile[]) {
  const handlers = {
    onRemove: vi.fn(),
    onClose: vi.fn(),
    onIndexed: vi.fn(),
    onOpenSettings: vi.fn(),
  };
  render(<ParsePreviewDialog kbId="kb-1" kbName="Manuals" items={items} {...handlers} />, {
    wrapper,
  });
  return handlers;
}

let current: KBDocument;
let parsed: Record<string, unknown>;
let pages: { page_num: number; width: number; height: number }[];

beforeEach(() => {
  vi.clearAllMocks();
  current = row(null);
  parsed = PARSED;
  pages = [];
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path.endsWith("/parsed")) return parsed;
    if (path.endsWith("/pages")) return { pages };
    return current;
  });
  vi.mocked(apiClient.post).mockResolvedValue({});
});

describe("the upload preview", () => {
  it("parses and indexes just the checked files without changing the open preview", async () => {
    const second = { ...STORED, key: "1", filename: "second.pdf", documentId: "doc-2" };
    const { onIndexed } = show([STORED, second]);
    const preview = await screen.findByText("original of manual.pdf");
    const all = screen.getByRole("checkbox", { name: "Select all" });
    await userEvent.click(all);
    expect(screen.getByRole("button", { name: "Parse selected (0)" })).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "Select second.pdf" }));
    expect(all).toBePartiallyChecked();
    await userEvent.click(screen.getByRole("button", { name: "Parse selected (1)" }));
    expect(apiClient.post).toHaveBeenCalledExactlyOnceWith("/rag/documents/doc-2/parse");
    expect(preview).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Index 1 file" }));
    expect(onIndexed).toHaveBeenCalledWith([second]);
  });

  it("parses a stored file on request and shows its chunks numbered beside the original", async () => {
    show([STORED]);
    expect(await screen.findByText("original of manual.pdf")).toBeInTheDocument();
    expect(screen.getAllByText("Not parsed yet").length).toBeGreaterThan(0);

    current = row("parsed");
    await userEvent.click(screen.getByRole("button", { name: "Parse" }));

    expect(apiClient.post).toHaveBeenCalledWith("/rag/documents/doc-1/parse");
    expect(await screen.findByRole("listitem", { name: "Chunk 1" })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "Chunk 2" })).toBeInTheDocument();
    expect(screen.getByText("the second chunk")).toBeInTheDocument();
    // The counts sit in the pane's header, the overlap caveat on a mark beside them.
    expect(screen.getByText("2 chunks")).toBeVisible();
    expect(screen.getByText("31 characters")).toBeVisible();
    expect(
      screen.getByRole("button", {
        name: "adjacent chunks repeat their overlap, so boundary text appears twice",
      }),
    ).toBeVisible();
  });

  it("shows why a parse failed and offers it again", async () => {
    current = row("failed", { error_message: "The PDF is encrypted" });
    show([STORED]);

    expect(await screen.findByText("The PDF is encrypted")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Parse again" })).toBeEnabled();
  });

  it("indexes the batch only when asked, then hands the page back", async () => {
    current = row("parsed");
    const { onIndexed, onClose } = show([STORED]);
    const index = await screen.findByRole("button", { name: "Index 1 file" });
    await waitFor(() => expect(index).toBeEnabled());

    await userEvent.click(index);

    expect(apiClient.post).toHaveBeenCalledWith("/rag/documents/doc-1/retry");
    expect(onIndexed).toHaveBeenCalledWith([STORED]);
    expect(onClose).not.toHaveBeenCalled();
  });

  it("hands back only the files it indexed, never a batch added meanwhile", async () => {
    current = row("parsed");
    let answer: () => void = () => undefined;
    vi.mocked(apiClient.post).mockImplementation(
      () => new Promise((resolve) => (answer = () => resolve({}))),
    );
    const later: StagedFile = { key: "1", filename: "later.pdf", upload: "uploading" };
    const handlers = {
      onRemove: vi.fn(),
      onClose: vi.fn(),
      onIndexed: vi.fn(),
      onOpenSettings: vi.fn(),
    };
    const { rerender } = render(
      <ParsePreviewDialog kbId="kb-1" kbName="Manuals" items={[STORED]} {...handlers} />,
      { wrapper },
    );
    const index = await screen.findByRole("button", { name: "Index 1 file" });
    await waitFor(() => expect(index).toBeEnabled());

    await userEvent.click(index);
    rerender(
      <ParsePreviewDialog kbId="kb-1" kbName="Manuals" items={[STORED, later]} {...handlers} />,
    );
    await act(async () => answer());

    await waitFor(() => expect(handlers.onIndexed).toHaveBeenCalledWith([STORED]));
    expect(handlers.onClose).not.toHaveBeenCalled();
  });

  it("holds the index while a file is still parsing", async () => {
    current = row("parsing");
    show([STORED]);

    expect(await screen.findByText("Parsing…", { selector: "p" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Index 1 file" })).toBeDisabled();
  });

  it("says an upload failed, with nothing to parse or index", async () => {
    show([
      {
        key: "0",
        filename: "notes.exe",
        upload: "failed",
        error: "File type '.exe' not supported",
      },
    ]);

    expect(screen.getByText("File type '.exe' not supported")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Parse all" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Index 0 files" })).toBeDisabled();
  });

  it("takes a file out of the batch", async () => {
    const { onRemove } = show([STORED]);

    await userEvent.click(await screen.findByRole("button", { name: "Remove manual.pdf" }));

    expect(onRemove).toHaveBeenCalledWith(STORED);
  });
});

describe("staging uploads", () => {
  it("uploads files in turn and records what each became", async () => {
    const upload = vi
      .fn<(file: File) => Promise<string | undefined>>()
      .mockResolvedValueOnce("doc-1")
      .mockRejectedValueOnce(new Error("Too large"))
      .mockResolvedValueOnce(undefined);
    const { result } = renderHook(() => useStagedUploads(upload));

    await act(async () => {
      await result.current.add([
        new File(["a"], "a.pdf"),
        new File(["b"], "b.pdf"),
        new File(["c"], "c.pdf"),
      ]);
    });

    expect(result.current.items).toEqual([
      { key: "0", filename: "a.pdf", upload: "stored", documentId: "doc-1" },
      { key: "1", filename: "b.pdf", upload: "failed", error: "Too large" },
      { key: "2", filename: "c.pdf", upload: "failed" },
    ]);

    act(() => result.current.remove("0"));
    expect(result.current.items.map(({ key }) => key)).toEqual(["1", "2"]);
    act(() => result.current.clear());
    expect(result.current.items).toEqual([]);
  });
});

describe("what a model read", () => {
  it("says pictures go unread while describing is off, and opens the settings", async () => {
    current = row("parsed");
    parsed = { ...PARSED, describes_pictures: false, image_model: null, pictures: [] };
    const { onOpenSettings } = show([STORED]);

    expect(await screen.findByText(/describing pictures is off/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Open settings" }));
    expect(onOpenSettings).toHaveBeenCalled();
  });

  it("counts the pictures the model described, and names the model", async () => {
    current = row("parsed");
    parsed = {
      ...PARSED,
      describes_pictures: true,
      image_model: "openai:gpt-4o",
      pictures: [
        { page_num: 1, fate: "described", bbox: null, page_size: null, description: "A chart" },
        { page_num: 1, fate: "too_small", bbox: null, page_size: null, description: "" },
        {
          page_num: 1,
          fate: "skipped",
          bbox: null,
          page_size: null,
          description: "",
          reason: "duplicate",
          refers_to: 1,
        },
      ],
    };
    show([STORED]);

    // The duplicate is described as picture 1: not counted a second time.
    expect(await screen.findByText("Pictures described: 1 of 2, by openai:gpt-4o")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Open settings" })).toBeNull();
  });

  it("says a preview sends nothing to the model: pictures and scans wait for the index", async () => {
    current = row("parsed");
    parsed = {
      ...PARSED,
      describes_pictures: true,
      image_model: "openai:gpt-4o",
      pictures: [
        { page_num: 1, fate: "pending", bbox: null, page_size: null, description: "" },
        { page_num: 1, fate: "too_small", bbox: null, page_size: null, description: "" },
        { page_num: 1, fate: "too_large", bbox: null, page_size: null, description: "" },
        { page_num: 2, fate: "pending", bbox: null, page_size: null, description: "", scan: true },
        {
          page_num: 1,
          fate: "skipped",
          bbox: null,
          page_size: null,
          description: "",
          reason: "grouped",
          refers_to: 1,
        },
      ],
    };
    show([STORED]);

    expect(await screen.findByText("1 picture waits for indexing")).toBeVisible();
    expect(
      screen.getByText("gpt-4o describes them when you index. Parsing sends nothing to a model."),
    ).toBeVisible();
    expect(
      screen.getByText("Scanned pages: 1. gpt-4o reads them when the document is indexed."),
    ).toBeVisible();
    expect(screen.getByText("1 too small")).toBeVisible();
    expect(screen.getByText("1 too large")).toBeVisible();
    // Described with picture 1, so it is neither waiting nor one of the total.
    expect(screen.getByText("1 not described on its own")).toBeVisible();
  });

  it("names the scans waiting for the index while describing pictures is off", async () => {
    current = row("parsed");
    parsed = {
      ...PARSED,
      describes_pictures: false,
      image_model: null,
      pictures: [
        { page_num: 1, fate: "pending", bbox: null, page_size: null, description: "", scan: true },
      ],
    };
    show([STORED]);

    expect(await screen.findByText(/describing pictures is off/)).toBeVisible();
    expect(
      screen.getByText("Scanned pages: 1. A model reads them when the document is indexed."),
    ).toBeVisible();
  });

  it("draws a PDF's pages in place of the browser's viewer, so both panes can scroll together", async () => {
    current = row("parsed");
    pages = [
      { page_num: 1, width: 600, height: 800 },
      { page_num: 2, width: 600, height: 800 },
    ];
    show([STORED]);

    expect(await screen.findByText("Page 2")).toBeInTheDocument();
    expect(screen.queryByText("original of manual.pdf")).toBeNull();
    expect(screen.getByText("page 1 / 2")).toBeVisible();
  });
});

describe("a document of the list, opened", () => {
  function open(doc: KBDocument, kbName?: string, mayEdit = true) {
    const handlers = { onClose: vi.fn(), onIndexed: vi.fn(), onOpenSettings: vi.fn() };
    render(
      <DocumentPreviewDialog
        kbId="kb-1"
        kbName={kbName}
        document={doc}
        mayEdit={mayEdit}
        {...handlers}
      />,
      { wrapper },
    );
    return handlers;
  }

  it("reads in the window files are added through: the original beside its chunks", async () => {
    current = row(null, { status: "done", chunk_count: 2 });
    pages = [{ page_num: 1, width: 600, height: 800 }];
    open(current, "Manuals");

    expect(screen.getByRole("heading", { name: "manual.pdf" })).toBeInTheDocument();
    expect(screen.getByText(/In Manuals/)).toBeInTheDocument();
    expect(await screen.findByRole("listitem", { name: "Chunk 1" })).toBeInTheDocument();
    expect(await screen.findByText("page 1 / 1")).toBeVisible();
    // One document: no list of files to pick from or take one out of, nothing to index.
    expect(screen.queryByRole("list", { name: "Files in this upload" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Index/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Parse all" })).toBeNull();
  });

  it("shows the records it became as JSON on request", async () => {
    current = row(null, { status: "done", chunk_count: 2 });
    open(current);
    const json = await screen.findByRole("button", { name: "JSON" });

    await userEvent.click(json);

    expect(json).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByText("chunks:")).toBeInTheDocument();
  });

  it("parses and indexes a stored original from the same window", async () => {
    current = row("parsed");
    const handlers = open(current, "Manuals");
    await screen.findByRole("listitem", { name: "Chunk 1" });

    await userEvent.click(screen.getByRole("button", { name: "Index 1 file" }));

    expect(apiClient.post).toHaveBeenCalledWith("/rag/documents/doc-1/retry");
    await waitFor(() => expect(handlers.onIndexed).toHaveBeenCalled());
  });

  it("offers a reader who may not edit the base neither parse nor index", async () => {
    current = row("parsed");
    open(current, "Manuals", false);
    await screen.findByRole("listitem", { name: "Chunk 1" });

    expect(screen.queryByRole("button", { name: "Parse again" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Index/ })).toBeNull();
    expect(screen.getByRole("button", { name: "JSON" })).toBeVisible();
  });

  it("waits for indexing to finish before showing the chunks", async () => {
    current = row(null, { status: "processing" });
    open(current);

    expect(await screen.findByText("The chunks show here once indexing finishes.")).toBeVisible();
    expect(
      vi.mocked(apiClient.get).mock.calls.filter(([path]) => String(path).endsWith("/parsed")),
    ).toHaveLength(0);
  });
});

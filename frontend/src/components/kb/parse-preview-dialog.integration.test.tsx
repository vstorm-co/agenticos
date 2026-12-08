import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ParsePreviewDialog, useStagedUploads, type StagedFile } from "./parse-preview-dialog";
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
  const handlers = { onRemove: vi.fn(), onClose: vi.fn(), onIndexed: vi.fn() };
  render(<ParsePreviewDialog kbId="kb-1" kbName="Manuals" items={items} {...handlers} />, {
    wrapper,
  });
  return handlers;
}

let current: KBDocument;

beforeEach(() => {
  vi.clearAllMocks();
  current = row(null);
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path.endsWith("/parsed")) return PARSED;
    return current;
  });
  vi.mocked(apiClient.post).mockResolvedValue({});
});

describe("the upload preview", () => {
  it("parses a stored file on request and shows its chunks numbered beside the original", async () => {
    show([STORED]);
    expect(await screen.findByText("original of manual.pdf")).toBeInTheDocument();
    expect(screen.getAllByText("Not parsed yet").length).toBeGreaterThan(0);

    current = row("parsed");
    await userEvent.click(screen.getByRole("button", { name: "Parse" }));

    expect(apiClient.post).toHaveBeenCalledWith("/rag/documents/doc-1/parse");
    expect(await screen.findByText("Chunk 1")).toBeInTheDocument();
    expect(screen.getByText("Chunk 2")).toBeInTheDocument();
    expect(screen.getByText("the second chunk")).toBeInTheDocument();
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
    expect(onIndexed).toHaveBeenCalled();
    expect(onClose).toHaveBeenCalled();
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

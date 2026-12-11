import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as rag from "./rag-api";
import { ApiError, apiClient } from "./api-client";
import { useOrgStore } from "@/stores";

vi.mock("./api-client", async () => {
  const actual = await vi.importActual<typeof import("./api-client")>("./api-client");
  return {
    ...actual,
    // `raw` is the real one, over a stubbed `fetch`: what is under test is the
    // request it builds - the organization header above all - not that it ran.
    apiClient: {
      get: vi.fn(),
      post: vi.fn(),
      patch: vi.fn(),
      delete: vi.fn(),
      raw: actual.apiClient.raw.bind(actual.apiClient),
    },
  };
});

/**
 * The RAG endpoints, as paths and payloads.
 *
 * Thin by design - there is nothing to assert about a wrapper except the two
 * things a typo silently breaks: which URL it addresses, and what it sends. A
 * wrong path here answers 404 in a panel that renders its empty state, so the
 * failure looks like "no documents" rather than like a bug.
 */
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
  vi.mocked(apiClient.post).mockResolvedValue({ id: "x" });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("listing sync sources", () => {
  it("lists every source the caller reaches, or one collection's", async () => {
    await rag.listSyncSources();
    await rag.listSyncSources("Policies & HR");

    expect(apiClient.get).toHaveBeenNthCalledWith(1, "/rag/sync/sources");
    expect(apiClient.get).toHaveBeenNthCalledWith(
      2,
      "/rag/sync/sources?collection_name=Policies%20%26%20HR",
    );
  });
});

describe("search and parsed documents", () => {
  it("sends a search as a body, because a query is not a path", async () => {
    await rag.searchDocuments({ query: "refunds", limit: 5 });

    expect(apiClient.post).toHaveBeenCalledWith(
      "/rag/search",
      { query: "refunds", limit: 5 },
      { signal: undefined },
    );
  });

  it("forwards cancellation to the search transport", async () => {
    const controller = new AbortController();
    await rag.searchDocuments({ query: "policy" }, controller.signal);
    expect(apiClient.post).toHaveBeenCalledWith(
      "/rag/search",
      { query: "policy" },
      { signal: controller.signal },
    );
  });

  it("reads what a parser made of one document", async () => {
    await rag.getParsedKBDocument("kb-1", "doc-1");

    expect(apiClient.get).toHaveBeenCalledWith("/kb/kb-1/documents/doc-1/parsed");
  });
});

describe("downloading a knowledge-base document", () => {
  const created: string[] = [];
  const revoked: string[] = [];

  beforeEach(() => {
    created.length = 0;
    revoked.length = 0;
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: vi.fn(() => {
        const url = `blob:${created.length}`;
        created.push(url);
        return url;
      }),
      revokeObjectURL: vi.fn((url: string) => revoked.push(url)),
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: true, status: 200, blob: () => Promise.resolve(new Blob()) }),
    );
    useOrgStore.getState().setActiveOrgId(null);
  });

  it("saves the original bytes under the document's own filename", async () => {
    // Not the id: a file called `9f3c…pdf` in somebody's downloads folder is a
    // file they cannot find again.
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    await rag.kbDocumentAccess("kb-1", { id: "d-1", filename: "handbook.pdf" }).download();

    const anchor = click.mock.instances[0] as HTMLAnchorElement;
    expect(anchor.download).toBe("handbook.pdf");
    click.mockRestore();
  });

  it("reads the document as bytes for what is rendered from them", async () => {
    const blob = new Blob(["%PDF-"], { type: "application/pdf" });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: true, status: 200, blob: () => Promise.resolve(blob) }),
    );

    const bytes = await rag
      .kbDocumentAccess("kb-1", { id: "d-1", filename: "handbook.pdf" })
      .readBytes();

    expect(bytes).toBe(blob);
  });

  it("keys its two bodies apart, because one route answers both", async () => {
    // Text and bytes come back from the same `/download`, so nothing but the key
    // stops a cached string being handed to a viewer showing a PDF.
    const access = rag.kbDocumentAccess("kb-1", { id: "d-1", filename: "handbook.pdf" });

    expect(access.textKey).not.toEqual(access.bytesKey);
  });

  it("reads the document as characters when that is what the viewer asked for", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        text: () => Promise.resolve("# Handbook"),
      }),
    );

    const text = await rag.kbDocumentAccess("kb-1", { id: "d-1", filename: "h.md" }).readText();

    expect(text).toEqual({ content: "# Handbook", truncated: false });
  });

  it("says the download failed rather than saving an empty file", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 403,
        json: () => Promise.resolve({ detail: "Not your knowledge base" }),
      }),
    );

    const failure = await rag
      .kbDocumentAccess("kb-1", { id: "d-1", filename: "handbook.pdf" })
      .download()
      .catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(ApiError);
    expect((failure as ApiError).status).toBe(403);
  });

  it("reads the document from the organization on screen", async () => {
    // No header is not no tenant, it is the personal one.
    useOrgStore.getState().setActiveOrgId("org-b");
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    await rag.kbDocumentAccess("kb-1", { id: "d-1", filename: "handbook.pdf" }).download();

    const init = vi.mocked(fetch).mock.calls[0]![1] as { headers: Record<string, string> };
    expect(init.headers["X-Organization-Id"]).toBe("org-b");
    click.mockRestore();
  });
});

describe("reading a document's pages and pictures as bytes", () => {
  beforeEach(() => {
    useOrgStore.getState().setActiveOrgId("org-b");
  });

  it.each([
    [
      "a rendered page, at the width asked for",
      () => rag.readKBDocumentPage("kb-1", "d-1", 3, 800),
      "/kb/kb-1/documents/d-1/pages/3?width=800",
    ],
    [
      "a kept picture, by its id",
      () => rag.readKBDocumentPicture("kb-1", "d-1", "p-9"),
      "/kb/kb-1/documents/d-1/pictures/p-9",
    ],
  ])("reads %s from the organization on screen", async (_name, read, path) => {
    const blob = new Blob(["png"], { type: "image/png" });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: true, status: 200, blob: () => Promise.resolve(blob) }),
    );

    expect(await read()).toBe(blob);

    const [url, init] = vi.mocked(fetch).mock.calls[0]! as [
      string,
      { headers: Record<string, string> },
    ];
    expect(url).toContain(path);
    expect(init.headers["X-Organization-Id"]).toBe("org-b");
  });
});

describe("finding the document a citation names", () => {
  it("asks the base for exactly that name, escaped", async () => {
    const doc = { id: "d1", filename: "Q3 & Q4.md" };
    vi.mocked(apiClient.get).mockResolvedValueOnce({ items: [doc], total: 1 });

    await expect(rag.findKBDocument("kb1", "Q3 & Q4.md")).resolves.toBe(doc);
    expect(apiClient.get).toHaveBeenCalledWith(
      "/kb/kb1/documents?filename=Q3%20%26%20Q4.md&limit=1",
    );
  });

  it("is null once the base no longer holds it", async () => {
    await expect(rag.findKBDocument("kb1", "gone.md")).resolves.toBeNull();
  });
});

describe("retrying a failed document", () => {
  it("sends an empty change after a Revert, so the collection's settings alone apply", async () => {
    await rag.retryKBDocument("doc-1", {});

    expect(apiClient.post).toHaveBeenCalledWith("/rag/documents/doc-1/retry", {
      ingestion_override: {},
    });
  });

  it("carries the changes pending for the next uploads", async () => {
    await rag.retryKBDocument("doc-1", { ocr: true });

    expect(apiClient.post).toHaveBeenCalledWith("/rag/documents/doc-1/retry", {
      ingestion_override: { ocr: true },
    });
  });
});

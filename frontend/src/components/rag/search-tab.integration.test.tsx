import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { KBSearchTab } from "./search-tab";
import { searchDocuments, type RAGSearchResponse } from "@/lib/rag-api";

/**
 * Search inside one knowledge base: the question goes to that base's collection
 * only, and each result names the document it came from.
 */

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  ApiError: class ApiError extends Error {},
}));
vi.mock("@/lib/rag-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/rag-api")>()),
  searchDocuments: vi.fn(),
}));
vi.mock("next-intl", async () => ({
  useTranslations: (await import("@/test-utils/intl")).keyTranslations((ns, key) => `${ns}.${key}`),
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function show(kbId = "kb-1", collectionName = "handbook") {
  const view = render(<KBSearchTab kbId={kbId} collectionName={collectionName} />, { wrapper });
  return { user: userEvent.setup(), ...view };
}

async function ask(user: ReturnType<typeof userEvent.setup>, question: string) {
  await user.type(screen.getByPlaceholderText("rag.search.placeholder"), question);
  await user.click(screen.getByRole("button", { name: "rag.search.button" }));
}

beforeEach(() => vi.clearAllMocks());

describe("searching one knowledge base", () => {
  it("asks that base's collection only, for as many passages as an agent", async () => {
    vi.mocked(searchDocuments).mockResolvedValue({ results: [] });
    const { user } = show();

    expect(screen.getByRole("button", { name: "rag.search.button" })).toHaveClass("h-10");
    await ask(user, "onboarding");

    await waitFor(() =>
      expect(searchDocuments).toHaveBeenCalledWith(
        { query: "onboarding", collection_names: ["handbook"], limit: 5 },
        expect.any(AbortSignal),
      ),
    );
  });

  it("holding Enter does not fire a second search over the first", async () => {
    let release: (v: { results: [] }) => void = () => {};
    vi.mocked(searchDocuments).mockReturnValue(
      new Promise((resolve) => {
        release = resolve;
      }),
    );
    const { user } = show();

    const input = screen.getByPlaceholderText("rag.search.placeholder");
    await user.type(input, "onboarding");
    // The button disables itself while a search is in flight; Enter did not, so
    // a second press raced the first and the slower answer painted last.
    await user.type(input, "{Enter}{Enter}");

    expect(searchDocuments).toHaveBeenCalledTimes(1);
    release({ results: [] });
  });

  it("a failed search renders the error state, not the no-results state", async () => {
    vi.mocked(searchDocuments).mockRejectedValue(new Error("Bad gateway"));
    const { user } = show();

    await ask(user, "onboarding");

    await waitFor(() => expect(screen.getByText("rag.search.failedTitle")).toBeInTheDocument());
    expect(screen.queryByText("rag.search.noResults")).not.toBeInTheDocument();
    expect(screen.queryByText("rag.search.resultCount")).not.toBeInTheDocument();
  });

  it("an empty answer renders the no-results state with the result count", async () => {
    vi.mocked(searchDocuments).mockResolvedValue({ results: [] });
    const { user } = show();

    await ask(user, "onboarding");

    await waitFor(() => expect(screen.getByText("rag.search.noResults")).toBeInTheDocument());
    expect(screen.getByText("rag.search.resultCount")).toBeInTheDocument();
    expect(screen.queryByText("rag.search.failedTitle")).not.toBeInTheDocument();
  });

  it("cancels a changed question and ignores its late answer after a newer search", async () => {
    let release: (value: RAGSearchResponse) => void = () => {};
    let signal: AbortSignal | undefined;
    vi.mocked(searchDocuments)
      .mockImplementationOnce((_request, cancel) => {
        signal = cancel;
        return new Promise((resolve) => {
          release = resolve;
        });
      })
      .mockResolvedValueOnce({ results: [] });
    const { user } = show();
    const input = screen.getByPlaceholderText("rag.search.placeholder");

    await ask(user, "old question");
    await user.clear(input);
    expect(signal?.aborted).toBe(true);
    await ask(user, "new question");
    await screen.findByText("rag.search.noResults");
    await act(async () =>
      release({
        results: [
          {
            content: "Old policy answer",
            score: 1,
            metadata: { filename: "old.txt", collection: "handbook" },
            parent_doc_id: "previous-source",
            older_editions: null,
            page: null,
          },
        ],
      }),
    );

    expect(screen.queryByText("Old policy answer")).not.toBeInTheDocument();
    expect(screen.getByText("rag.search.noResults")).toBeInTheDocument();
    expect(searchDocuments).toHaveBeenCalledTimes(2);
  });

  it("starts over on another knowledge base", async () => {
    vi.mocked(searchDocuments).mockResolvedValue({
      results: [
        {
          content: "Handbook answer",
          score: 1,
          metadata: { filename: "handbook.txt", collection: "handbook" },
          parent_doc_id: "vec-1",
          older_editions: null,
          page: null,
        },
      ],
    });
    const { user, rerender } = show();
    await ask(user, "policy");
    await screen.findByText("Handbook answer");

    rerender(<KBSearchTab kbId="kb-2" collectionName="contracts" />);

    expect(screen.queryByText("Handbook answer")).not.toBeInTheDocument();
    expect(screen.getByText("rag.search.idleTitle")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("rag.search.placeholder")).toHaveValue("");
  });

  it("asks the same question in an older version, as an agent would, and goes back", async () => {
    const result = {
      content: "Handbook answer",
      score: 1,
      metadata: { filename: "rules D.pdf" },
      parent_doc_id: "d",
      older_editions: { document: "House rules", editions: ["C", "B"] },
      page: null,
    };
    vi.mocked(searchDocuments).mockResolvedValue({ results: [result] });
    const { user } = show();
    await ask(user, "policy");
    await user.click(await screen.findByRole("button", { name: "editions.olderCount" }));
    await user.click(screen.getByRole("menuitem", { name: "C" }));

    const asked = { query: "policy", collection_names: ["handbook"], limit: 5 };
    await waitFor(() =>
      expect(searchDocuments).toHaveBeenLastCalledWith(
        { ...asked, document: "House rules", edition: "C" },
        expect.any(AbortSignal),
      ),
    );
    expect(screen.getByText("editions.searchingVersion")).toBeInTheDocument();

    // It stays in that version for the next search too.
    const passages = screen.getByLabelText("editions.passages");
    await user.clear(passages);
    await user.type(passages, "20{Enter}");
    await waitFor(() =>
      expect(searchDocuments).toHaveBeenLastCalledWith(
        { ...asked, limit: 20, document: "House rules", edition: "C" },
        expect.any(AbortSignal),
      ),
    );
    await user.click(screen.getByRole("button", { name: "editions.backToCurrent" }));
    await waitFor(() =>
      expect(searchDocuments).toHaveBeenLastCalledWith(
        { ...asked, limit: 20 },
        expect.any(AbortSignal),
      ),
    );
    expect(screen.queryByText("editions.searchingVersion")).not.toBeInTheDocument();
    expect(searchDocuments).toHaveBeenCalledTimes(4);
  });

  it.each([
    ["400", 50],
    ["0", 1],
    ["-3", 1],
    ["7.9", 7],
    ["{Backspace}", 5],
  ])("puts %s passages right", async (typed, asked) => {
    vi.mocked(searchDocuments).mockResolvedValue({ results: [] });
    const { user } = show();
    const passages = screen.getByLabelText("editions.passages");
    await user.clear(passages);
    await user.type(passages, typed);
    expect(searchDocuments).not.toHaveBeenCalled();
    await ask(user, "policy");
    expect(passages).toHaveValue(asked);
    expect(searchDocuments).toHaveBeenCalledWith(
      expect.objectContaining({ limit: asked }),
      expect.any(AbortSignal),
    );
  });

  it("a result shows its source document, page and score", async () => {
    vi.mocked(searchDocuments).mockResolvedValue({
      results: [
        {
          content: "Vacations are requested through the portal.",
          score: 0.874,
          metadata: { filename: "handbook.pdf", page_num: 12, collection: "handbook" },
          parent_doc_id: "vec-1",
          older_editions: { document: "House rules", editions: ["C", "B"] },
          page: 12,
        },
      ],
    });
    const { user } = show();

    await ask(user, "vacation");

    await waitFor(() => expect(screen.getByText("handbook.pdf")).toBeInTheDocument());
    expect(screen.getByText("editions.olderCount")).toBeInTheDocument();
    expect(screen.getByText("0.874")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /handbook\.pdf/ })).toBeInTheDocument();
    // The base is the page the search sits on, so a result links to no base.
    expect(screen.queryByRole("link")).toBeNull();
    // The query's word is marked inside the chunk, and the chunk still reads whole.
    const marked = screen.getByText("Vacation", { selector: "mark" });
    expect(marked.parentElement).toHaveTextContent("Vacations are requested through the portal.");
    expect(screen.getByText("rag.search.page")).toBeInTheDocument();
  });

  it("shows no page for a result whose format has none, whatever page_num says (#2489)", async () => {
    // Every Markdown chunk is stored with page_num 1; the API's `page` is null
    // for it, and that is what the badge follows.
    vi.mocked(searchDocuments).mockResolvedValue({
      results: [
        {
          content: "Capabilities are listed per agent.",
          score: 0.81,
          metadata: { filename: "capabilities.pl.md", page_num: 1, collection: "handbook" },
          parent_doc_id: "vec-2",
          older_editions: null,
          page: null,
        },
      ],
    });
    const { user } = show();

    await ask(user, "capabilities");

    await waitFor(() => expect(screen.getByText("capabilities.pl.md")).toBeInTheDocument());
    expect(screen.queryByText("rag.search.page")).not.toBeInTheDocument();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RAGPage from "./page";
import { apiClient } from "@/lib/api-client";
import { searchDocuments, type RAGSearchResponse } from "@/lib/rag-api";
import { DEFAULT_INGESTION_CONFIG } from "@/lib/ingestion-config";
import { useOrgStore } from "@/stores";
import type { KnowledgeBase } from "@/types";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  ApiError: class ApiError extends Error {},
}));
vi.mock("@/lib/rag-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/rag-api")>()),
  searchDocuments: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// Key-returning translator, the same convention as the sidebar tests: the
// assertions below name message keys, not English copy.
vi.mock("next-intl", async () => ({
  useTranslations: (await import("@/test-utils/intl")).keyTranslations((ns, key) => `${ns}.${key}`),
  useLocale: () => "en",
}));

const router = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => router }));

const perms = new Set<string>();
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (p: string) => perms.has(p) }),
}));

const ORG_ID = "org-1";

function kb(id: string, name: string, collection: string, isDefault = false): KnowledgeBase {
  return {
    id,
    name,
    description: null,
    collection_name: collection,
    scope: "org",
    organization_id: ORG_ID,
    owner_user_id: null,
    is_default: isDefault,
    ingestion_config: DEFAULT_INGESTION_CONFIG,
    embedding_model: "text-embedding-3-large",
    embedding_provider: "openrouter",
    embedding_secret_id: null,
    embedding_endpoint_id: null,
    embedding_dim: 3072,
    created_at: "2026-07-01T00:00:00Z",
    updated_at: null,
    document_count: 0,
    indexed_count: 0,
    chunk_count: 0,
  };
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

/** Routes the barrel of queries the page fans out to; `/kb` is the one under test. */
function mockApi(kbList: KnowledgeBase[] | Error) {
  vi.mocked(apiClient.get).mockImplementation((endpoint: string) => {
    if (endpoint === "/kb") {
      return kbList instanceof Error
        ? Promise.reject(kbList)
        : Promise.resolve({ items: kbList, total: kbList.length });
    }
    // The create dialog picks a provider and then a model, and renders straight
    // from the answer - an `{ items: [] }` shaped reply has no `providers` to
    // read a model list out of.
    if (endpoint === "/rag/embedding-models") {
      return Promise.resolve({
        providers: [
          {
            provider: "openrouter",
            name: "OpenRouter",
            keyless: false,
            any_model: false,
            models: [{ model: "text-embedding-3-large", dim: 3072 }],
          },
        ],
      });
    }
    return Promise.resolve({ items: [], total: 0 });
  });
}

async function openSearchTab() {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("tab", { name: "pages.kb.search" }));
  return user;
}

beforeEach(() => {
  vi.clearAllMocks();
  perms.clear();
  perms.add("collections:view");
  useOrgStore.setState({ activeOrgId: ORG_ID });
  window.history.replaceState({}, "", "/rag");
});

// Deleting a collection is not on this page: it lives on the collection's own
// page, where the document count is on screen, and `delete-collection.integration
// .test.tsx` covers who is offered it there.
describe("write controls are gated on collections:edit (#31)", () => {
  it("a viewer sees no create button", async () => {
    mockApi([kb("kb-1", "Handbook", "handbook")]);

    render(<RAGPage />, { wrapper });

    await waitFor(() => expect(screen.getByText("Handbook")).toBeInTheDocument());
    expect(
      screen.queryByRole("button", { name: "pages.kb.newKnowledgeBase" }),
    ).not.toBeInTheDocument();
  });

  it("an editor sees it, so the viewer assertion is not passing vacuously", async () => {
    perms.add("collections:edit");
    mockApi([kb("kb-1", "Handbook", "handbook")]);

    render(<RAGPage />, { wrapper });

    await waitFor(() => expect(screen.getByText("Handbook")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "pages.kb.newKnowledgeBase" })).toBeInTheDocument();
  });

  it("a viewer's empty state offers no create call-to-action", async () => {
    mockApi([]);

    render(<RAGPage />, { wrapper });

    await waitFor(() =>
      expect(screen.getByText("pages.kb.noKnowledgeBasesYet")).toBeInTheDocument(),
    );
    expect(screen.getByText("pages.kb.nothingHasBeenShared")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "pages.kb.createKnowledgeBase" }),
    ).not.toBeInTheDocument();
  });
});

describe("archived knowledge bases", () => {
  it("are left out of the list", async () => {
    mockApi([
      kb("kb-1", "Handbook", "handbook"),
      { ...kb("kb-2", "Old policies", "old_policies"), archived_at: "2026-11-30T00:00:00Z" },
    ]);

    render(<RAGPage />, { wrapper });

    await waitFor(() => expect(screen.getByText("Handbook")).toBeInTheDocument());
    expect(screen.queryByText("Old policies")).not.toBeInTheDocument();
  });

  it.each([
    [true, true],
    [false, false],
  ])(
    "are shown under Archived, with Restore where the base may be written (%s)",
    async (canEdit, offered) => {
      // A grant on this one base, not the role, decides it: the role here lacks
      // collections:edit.
      mockApi([
        kb("kb-1", "Handbook", "handbook"),
        { ...kb("kb-2", "Old policies", "old_policies"), archived_at: "2026-11-30T00:00:00Z" },
      ]);
      const listed = vi.mocked(apiClient.get).getMockImplementation();
      vi.mocked(apiClient.get).mockImplementation(((endpoint: string, options?: unknown) =>
        endpoint === "/kb/kb-2"
          ? Promise.resolve({ id: "kb-2", can_edit: canEdit })
          : listed?.(endpoint, options as never)) as typeof apiClient.get);
      vi.mocked(apiClient.post).mockResolvedValue({});
      const user = userEvent.setup();

      render(<RAGPage />, { wrapper });
      await user.click(await screen.findByRole("combobox", { name: "pages.kb.viewFilterLabel" }));
      await user.click(await screen.findByRole("option", { name: "pages.kb.viewFilterArchived" }));

      await waitFor(() => expect(screen.getByText("Old policies")).toBeInTheDocument());
      expect(screen.queryByText("Handbook")).not.toBeInTheDocument();
      expect(screen.getByText("pages.kb.archivedBadge")).toBeInTheDocument();
      if (!offered) {
        await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/kb/kb-2"));
        expect(screen.queryByRole("button", { name: "pages.kb.restore" })).toBeNull();
        return;
      }
      await user.click(await screen.findByRole("button", { name: "pages.kb.restore" }));

      expect(apiClient.post).toHaveBeenCalledWith("/kb/kb-2/unarchive");
    },
  );
});

describe("knowledge bases housekeeping suggests reviewing", () => {
  const SUGGESTION = {
    id: "f1",
    resource_type: "knowledge_base",
    resource_id: "kb-2",
    rule: "knowledge_unsearched",
    reason_key: "not_searched",
    params: { days: 75 },
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-12T00:00:00Z",
    snoozed_until: null,
  };

  function withSuggestions(
    findings: unknown[] | Error,
    bases = [kb("kb-1", "Handbook", "handbook"), kb("kb-2", "Old policies", "old_policies")],
  ) {
    mockApi(bases);
    const listed = vi.mocked(apiClient.get).getMockImplementation();
    vi.mocked(apiClient.get).mockImplementation(((endpoint: string, options?: unknown) => {
      if (endpoint === "/housekeeping/findings") {
        return findings instanceof Error
          ? Promise.reject(findings)
          : Promise.resolve({ items: findings, total: findings.length, as_of: null });
      }
      if (endpoint === "/housekeeping/summary") {
        return Promise.resolve({
          as_of: "2026-12-01T00:00:00Z",
          money_visible: false,
          items: [
            {
              resource_type: "knowledge_base",
              count: findings instanceof Error ? 0 : findings.length,
              oldest_since: "2026-11-12T00:00:00Z",
              newest_since: "2026-11-12T00:00:00Z",
              estimated_monthly_usd: null,
            },
          ],
        });
      }
      return listed?.(endpoint, options as never);
    }) as typeof apiClient.get);
  }

  it("keeps an archived base a suggestion names in All, as the banner counts it", async () => {
    withSuggestions(
      [{ ...SUGGESTION, rule: "knowledge_archived_long", reason_key: "archived_long" }],
      [
        kb("kb-1", "Handbook", "handbook"),
        { ...kb("kb-2", "Old policies", "old_policies"), archived_at: "2026-06-30T00:00:00Z" },
        { ...kb("kb-3", "Older drafts", "older_drafts"), archived_at: "2026-11-30T00:00:00Z" },
      ],
    );
    render(<RAGPage />, { wrapper });

    expect(await screen.findByText("Old policies")).toBeInTheDocument();
    expect(screen.getByText("Handbook")).toBeInTheDocument();
    expect(screen.queryByText("Older drafts")).toBeNull();
    expect(screen.getByText("housekeeping.reasons.archived_long")).toBeInTheDocument();
    expect(screen.queryByText("pages.kb.archivedBadge")).toBeNull();
  });

  it("lists only the bases to review, from the banner, and opens one to review it", async () => {
    withSuggestions([SUGGESTION]);
    const user = userEvent.setup();
    render(<RAGPage />, { wrapper });

    await user.click(await screen.findByRole("button", { name: "housekeeping.banner.review" }));

    await waitFor(() => expect(screen.queryByText("Handbook")).not.toBeInTheDocument());
    expect(screen.getByText("Old policies")).toBeInTheDocument();
    expect(screen.getByText("housekeeping.reasons.not_searched")).toBeInTheDocument();
    const url = new URLSearchParams(window.location.search);
    expect(url.get("show")).toBe("review");
    expect(url.get("view")).toBeNull();

    await user.click(screen.getByRole("button", { name: "housekeeping.review" }));
    await user.click(
      await screen.findByRole("menuitem", { name: "housekeeping.actions.openToReview" }),
    );
    expect(router.push).toHaveBeenCalledWith("/rag/kb-2");
  });

  it("shows a pause housekeeping plans for a base on its card, and none once it is made", async () => {
    withSuggestions([SUGGESTION]);
    const listed = vi.mocked(apiClient.get).getMockImplementation();
    const pause = (resourceId: string, doneAt: string | null) => ({
      id: `p-${resourceId}`,
      resource_type: "knowledge_base",
      resource_id: resourceId,
      warned_at: "2026-12-10T00:00:00Z",
      due_at: "2026-12-17T00:00:00Z",
      done_at: doneAt,
      source_ids: [],
    });
    vi.mocked(apiClient.get).mockImplementation(((endpoint: string, options?: unknown) =>
      endpoint === "/housekeeping/planned-actions"
        ? Promise.resolve({ items: [pause("kb-2", null), pause("kb-1", "2026-12-09T00:00:00Z")] })
        : listed?.(endpoint, options as never)) as typeof apiClient.get);
    render(<RAGPage />, { wrapper });

    const card = (await screen.findByText("Old policies")).closest("[data-slot=resource-card]");
    await waitFor(() =>
      expect(within(card as HTMLElement).getByTestId("planned-pause")).toBeInTheDocument(),
    );
    const other = screen.getByText("Handbook").closest("[data-slot=resource-card]");
    expect(within(other as HTMLElement).queryByTestId("planned-pause")).toBeNull();
    expect(screen.getAllByTestId("planned-pause")).toHaveLength(1);
  });

  it("says there is nothing to review rather than that every base is archived", async () => {
    withSuggestions([]);
    const user = userEvent.setup();
    render(<RAGPage />, { wrapper });

    await user.click(await screen.findByRole("combobox", { name: "pages.kb.viewFilterLabel" }));
    await user.click(
      await screen.findByRole("option", { name: /^housekeeping\.filter\.toReview/ }),
    );

    expect(await screen.findByText("pages.kb.noBasesToReview")).toBeInTheDocument();
    await user.click(screen.getByRole("combobox", { name: "pages.kb.viewFilterLabel" }));
    await user.click(await screen.findByRole("option", { name: "pages.kb.viewFilterArchived" }));
    expect(new URLSearchParams(window.location.search).get("show")).toBeNull();
    expect(new URLSearchParams(window.location.search).get("view")).toBe("archived");
  });

  it("shows a failed read of the suggestions as an error, and reads them again", async () => {
    withSuggestions(new Error("Bad gateway"));
    const user = userEvent.setup();
    render(<RAGPage />, { wrapper });

    expect(await screen.findByText("Handbook")).toBeInTheDocument();
    await user.click(screen.getByRole("combobox", { name: "pages.kb.viewFilterLabel" }));
    await user.click(
      await screen.findByRole("option", { name: /^housekeeping\.filter\.toReview/ }),
    );

    expect(await screen.findByText("pages.kb.listFailedTitle")).toBeInTheDocument();
    const reads = () =>
      vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === "/housekeeping/findings")
        .length;
    const before = reads();
    await user.click(screen.getByRole("button", { name: "pages.kb.retry" }));
    await waitFor(() => expect(reads()).toBeGreaterThan(before));
  });
});

describe("a failed list renders an error, not an empty state (#32)", () => {
  it("a 502 on /kb shows the error state instead of 'no knowledge bases yet'", async () => {
    mockApi(new Error("Bad gateway"));

    render(<RAGPage />, { wrapper });

    await waitFor(() => expect(screen.getByText("pages.kb.listFailedTitle")).toBeInTheDocument());
    expect(screen.queryByText("pages.kb.noKnowledgeBasesYet")).not.toBeInTheDocument();
  });

  it("the search tab says the list failed rather than that there is nothing to search", async () => {
    mockApi(new Error("Bad gateway"));
    window.history.replaceState({}, "", "/rag?tab=search");

    render(<RAGPage />, { wrapper });

    // The scope selector is built from the bases, so an empty array reads as
    // "you have none" - a claim the failed request never made.
    await waitFor(() => expect(screen.getByText("pages.kb.listFailedTitle")).toBeInTheDocument());
    expect(screen.queryByText("rag.search.noBases")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "pages.kb.retry" })).toBeInTheDocument();
  });
});

describe("search", () => {
  it("offers creation from an empty search only to an editor", async () => {
    mockApi([]);
    perms.add("collections:edit");
    render(<RAGPage />, { wrapper });
    await openSearchTab();

    const empty = await screen.findByText("rag.search.noBasesTitle");
    const region = empty.parentElement!;
    await userEvent.click(
      within(region).getByRole("button", { name: "pages.kb.newKnowledgeBase" }),
    );
    expect(await screen.findByRole("dialog")).toBeVisible();
  });

  it("keeps the empty search readable without offering creation to a viewer", async () => {
    mockApi([]);
    render(<RAGPage />, { wrapper });
    await openSearchTab();

    expect(await screen.findByText("rag.search.noBasesTitle")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "pages.kb.newKnowledgeBase" }),
    ).not.toBeInTheDocument();
  });

  it("searches every readable base by default, deduplicating shared collections", async () => {
    mockApi([
      kb("kb-1", "Handbook", "handbook", true),
      kb("kb-2", "Contracts", "contracts"),
      kb("kb-3", "Handbook mirror", "handbook"),
    ]);
    vi.mocked(searchDocuments).mockResolvedValue({ results: [] });

    render(<RAGPage />, { wrapper });
    await waitFor(() => expect(screen.getByText("Handbook")).toBeInTheDocument());
    const user = await openSearchTab();

    await user.type(screen.getByPlaceholderText("rag.search.placeholder"), "onboarding");
    await user.click(screen.getByRole("button", { name: "rag.search.button" }));

    await waitFor(() =>
      expect(searchDocuments).toHaveBeenCalledWith(
        {
          query: "onboarding",
          collection_names: ["handbook", "contracts"],
          limit: 10,
        },
        expect.any(AbortSignal),
      ),
    );
  });

  it("holding Enter does not fire a second search over the first", async () => {
    mockApi([kb("kb-1", "Handbook", "handbook")]);
    let release: (v: { results: [] }) => void = () => {};
    vi.mocked(searchDocuments).mockReturnValue(
      new Promise((resolve) => {
        release = resolve;
      }),
    );

    render(<RAGPage />, { wrapper });
    await waitFor(() => expect(screen.getByText("Handbook")).toBeInTheDocument());
    const user = await openSearchTab();

    const input = screen.getByPlaceholderText("rag.search.placeholder");
    await user.type(input, "onboarding");
    // The button disables itself while a search is in flight; Enter did not, so
    // a second press raced the first and the slower answer painted last.
    await user.type(input, "{Enter}{Enter}");

    expect(searchDocuments).toHaveBeenCalledTimes(1);
    release({ results: [] });
  });

  it("a failed search renders the error state, not the no-results state", async () => {
    mockApi([kb("kb-1", "Handbook", "handbook")]);
    vi.mocked(searchDocuments).mockRejectedValue(new Error("Bad gateway"));

    render(<RAGPage />, { wrapper });
    await waitFor(() => expect(screen.getByText("Handbook")).toBeInTheDocument());
    const user = await openSearchTab();

    await user.type(screen.getByPlaceholderText("rag.search.placeholder"), "onboarding");
    await user.click(screen.getByRole("button", { name: "rag.search.button" }));

    await waitFor(() => expect(screen.getByText("rag.search.failedTitle")).toBeInTheDocument());
    expect(screen.queryByText("rag.search.noResults")).not.toBeInTheDocument();
    expect(screen.queryByText("rag.search.resultCount")).not.toBeInTheDocument();
  });

  it("an empty answer renders the no-results state with the result count", async () => {
    mockApi([kb("kb-1", "Handbook", "handbook")]);
    vi.mocked(searchDocuments).mockResolvedValue({ results: [] });

    render(<RAGPage />, { wrapper });
    await waitFor(() => expect(screen.getByText("Handbook")).toBeInTheDocument());
    const user = await openSearchTab();

    await user.type(screen.getByPlaceholderText("rag.search.placeholder"), "onboarding");
    await user.click(screen.getByRole("button", { name: "rag.search.button" }));

    await waitFor(() => expect(screen.getByText("rag.search.noResults")).toBeInTheDocument());
    expect(screen.getByText("rag.search.resultCount")).toBeInTheDocument();
    expect(screen.queryByText("rag.search.failedTitle")).not.toBeInTheDocument();
  });

  it("cancels a changed question and ignores its late answer after a newer search", async () => {
    mockApi([kb("kb-1", "Handbook", "handbook")]);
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
    render(<RAGPage />, { wrapper });
    const user = await openSearchTab();
    const input = screen.getByPlaceholderText("rag.search.placeholder");
    await user.type(input, "old question");
    await user.click(screen.getByRole("button", { name: "rag.search.button" }));
    await user.clear(input);
    expect(signal?.aborted).toBe(true);
    await user.type(input, "new question");
    await user.click(screen.getByRole("button", { name: "rag.search.button" }));
    await screen.findByText("rag.search.noResults");
    await act(async () =>
      release({
        results: [
          {
            content: "Old policy answer",
            score: 1,
            metadata: { filename: "old.txt", collection: "handbook" },
            parent_doc_id: "previous-source",
            page: null,
          },
        ],
      }),
    );
    expect(screen.queryByText("Old policy answer")).not.toBeInTheDocument();
    expect(screen.getByText("rag.search.noResults")).toBeInTheDocument();
    expect(searchDocuments).toHaveBeenCalledTimes(2);
  });

  it("clears finished results when the search scope changes", async () => {
    mockApi([kb("kb-1", "Handbook", "handbook"), kb("kb-2", "Contracts", "contracts")]);
    vi.mocked(searchDocuments).mockResolvedValue({
      results: [
        {
          content: "Old scope answer",
          score: 1,
          metadata: { filename: "handbook.txt", collection: "handbook" },
          parent_doc_id: "previous-source",
          page: null,
        },
      ],
    });
    render(<RAGPage />, { wrapper });
    const user = await openSearchTab();
    await user.type(screen.getByPlaceholderText("rag.search.placeholder"), "policy");
    await user.click(screen.getByRole("button", { name: "rag.search.button" }));
    await screen.findByText("Old scope answer");
    await user.click(screen.getByRole("combobox", { name: "rag.search.scopeLabel" }));
    await user.click(screen.getByRole("option", { name: "Contracts" }));
    expect(screen.queryByText("Old scope answer")).not.toBeInTheDocument();
    expect(screen.getByText("rag.search.idleTitle")).toBeInTheDocument();
  });

  it("a result shows its source document, score and the base it came from", async () => {
    mockApi([kb("kb-1", "Handbook", "handbook")]);
    vi.mocked(searchDocuments).mockResolvedValue({
      results: [
        {
          content: "Vacations are requested through the portal.",
          score: 0.874,
          metadata: { filename: "handbook.pdf", page_num: 12, collection: "handbook" },
          parent_doc_id: "vec-1",
          page: 12,
        },
      ],
    });

    render(<RAGPage />, { wrapper });
    await waitFor(() => expect(screen.getByText("Handbook")).toBeInTheDocument());
    const user = await openSearchTab();

    await user.type(screen.getByPlaceholderText("rag.search.placeholder"), "vacation");
    await user.click(screen.getByRole("button", { name: "rag.search.button" }));

    await waitFor(() => expect(screen.getByText("handbook.pdf")).toBeInTheDocument());
    expect(screen.getByText("0.874")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Handbook/ })).toHaveAttribute("href", "/rag/kb-1");
    // The query's word is marked inside the chunk, and the chunk still reads whole.
    const marked = screen.getByText("Vacation", { selector: "mark" });
    expect(marked.parentElement).toHaveTextContent("Vacations are requested through the portal.");
    expect(screen.getByText("rag.search.page")).toBeInTheDocument();
  });

  it("shows no page for a result whose format has none, whatever page_num says (#2489)", async () => {
    // Every Markdown chunk is stored with page_num 1; the API's `page` is null
    // for it, and that is what the badge follows.
    mockApi([kb("kb-1", "Handbook", "handbook")]);
    vi.mocked(searchDocuments).mockResolvedValue({
      results: [
        {
          content: "Capabilities are listed per agent.",
          score: 0.81,
          metadata: { filename: "capabilities.pl.md", page_num: 1, collection: "handbook" },
          parent_doc_id: "vec-2",
          page: null,
        },
      ],
    });

    render(<RAGPage />, { wrapper });
    await waitFor(() => expect(screen.getByText("Handbook")).toBeInTheDocument());
    const user = await openSearchTab();

    await user.type(screen.getByPlaceholderText("rag.search.placeholder"), "capabilities");
    await user.click(screen.getByRole("button", { name: "rag.search.button" }));

    await waitFor(() => expect(screen.getByText("capabilities.pl.md")).toBeInTheDocument());
    expect(screen.queryByText("rag.search.page")).not.toBeInTheDocument();
  });
});

describe("the three tabs each show only their own section (#939)", () => {
  it("shows the integrations panel instead of the base grid, not below it", async () => {
    // The defect this covers: the base list used to render for *every* value
    // that was not `search`, so choosing Integrations appended the panel under a
    // grid three rows deep - which is the placement the tab exists to fix.
    // The panel is gated on `connections:manage` - without it the section
    // returns null and there would be nothing to tell apart from the grid.
    perms.add("connections:manage");
    mockApi([kb("kb-1", "Handbook", "handbook")]);
    render(<RAGPage />, { wrapper });
    const user = userEvent.setup();

    await user.click(await screen.findByRole("tab", { name: "pages.kb.integrations" }));

    expect(await screen.findByText("kb.reusableIntegrations")).toBeInTheDocument();
    expect(screen.queryByText("pages.kb.bases")).not.toBeInTheDocument();
  });

  it("names the chosen tab in the URL, and leaves the default unnamed", async () => {
    // The write half. `useUrlState` rewrites the query string through
    // `setUrlParam`, so this reads the URL the page actually left behind.
    mockApi([kb("kb-1", "Handbook", "handbook")]);
    render(<RAGPage />, { wrapper });
    const user = userEvent.setup();

    await user.click(await screen.findByRole("tab", { name: "pages.kb.search" }));
    expect(new URLSearchParams(window.location.search).get("tab")).toBe("search");

    await user.click(screen.getByRole("tab", { name: "pages.kb.knowledgeBases" }));
    expect(new URLSearchParams(window.location.search).get("tab")).toBeNull();
  });

  // The read half - a pasted `?tab=` opening that section - belongs to
  // `useUrlState`, and `src/hooks/use-url-state.test.tsx` covers it. Asserting it
  // here would mean substituting `useSearchParams`, which the global mock in
  // `vitest.setup.ts` answers empty and wins: a test written that way passed
  // while the page rendered its default, which is worse than not having it.
});

it("keeps semantic search editable and preserves its draft while bases load", async () => {
  mockApi([]);
  const fallback = vi.mocked(apiClient.get).getMockImplementation();
  let finish!: (value: { items: KnowledgeBase[]; total: number }) => void;
  const pending = new Promise<{ items: KnowledgeBase[]; total: number }>((resolve) => {
    finish = resolve;
  });
  vi.mocked(apiClient.get).mockImplementation((path) => {
    if (path === "/kb") return pending;
    if (!fallback) throw new Error("Missing mock transport");
    return fallback(path);
  });
  window.history.replaceState({}, "", "/rag?tab=search");
  render(<RAGPage />, { wrapper });
  await openSearchTab();
  const input = await screen.findByRole("textbox", { name: "rag.search.queryLabel" });
  await userEvent.type(input, "vacation");
  expect(screen.getByRole("button", { name: "rag.search.button" })).toBeDisabled();
  expect(screen.queryByText("rag.search.noBasesTitle")).not.toBeInTheDocument();
  await act(async () => finish({ items: [kb("kb-1", "Handbook", "handbook")], total: 1 }));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "rag.search.button" })).toBeEnabled(),
  );
  expect(screen.getByRole("textbox", { name: "rag.search.queryLabel" })).toBe(input);
  expect(input).toHaveValue("vacation");
});

it("keeps the tab row free of a count the grid already shows", async () => {
  mockApi([kb("kb-1", "Handbook", "handbook")]);
  render(<RAGPage />, { wrapper });
  await screen.findByText("Handbook");
  expect(screen.queryByText("pages.kb.storedCount")).toBeNull();
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RAGPage from "./page";
import { apiClient } from "@/lib/api-client";
import { DEFAULT_INGESTION_CONFIG } from "@/lib/ingestion-config";
import { useOrgStore } from "@/stores";
import type { KnowledgeBase } from "@/types";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  ApiError: class ApiError extends Error {},
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// Key-returning translator, the same convention as the sidebar tests: the
// assertions below name message keys, not English copy.
vi.mock("next-intl", async () => ({
  useLocale: () => "en",
  useTranslations: (await import("@/test-utils/intl")).keyTranslations((ns, key) => `${ns}.${key}`),
}));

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
    editions_enabled: true,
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
    perms.add("collections:create");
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

describe("a failed list renders an error, not an empty state (#32)", () => {
  it("a 502 on /kb shows the error state instead of 'no knowledge bases yet'", async () => {
    mockApi(new Error("Bad gateway"));

    render(<RAGPage />, { wrapper });

    await waitFor(() => expect(screen.getByText("pages.kb.listFailedTitle")).toBeInTheDocument());
    expect(screen.queryByText("pages.kb.noKnowledgeBasesYet")).not.toBeInTheDocument();
  });
});

describe("the two tabs each show only their own section (#939)", () => {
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

    await user.click(await screen.findByRole("tab", { name: "pages.kb.integrations" }));
    expect(new URLSearchParams(window.location.search).get("tab")).toBe("integrations");

    await user.click(screen.getByRole("tab", { name: "pages.kb.knowledgeBases" }));
    expect(new URLSearchParams(window.location.search).get("tab")).toBeNull();
  });

  // The read half - a pasted `?tab=` opening that section - belongs to
  // `useUrlState`, and `src/hooks/use-url-state.test.tsx` covers it. Asserting it
  // here would mean substituting `useSearchParams`, which the global mock in
  // `vitest.setup.ts` answers empty and wins: a test written that way passed
  // while the page rendered its default, which is worse than not having it.
});

it("keeps the tab row free of a count the grid already shows", async () => {
  mockApi([kb("kb-1", "Handbook", "handbook")]);
  render(<RAGPage />, { wrapper });
  await screen.findByText("Handbook");
  expect(screen.queryByText("pages.kb.storedCount")).toBeNull();
});

it("leaves search to each knowledge base's own page", async () => {
  mockApi([kb("kb-1", "Handbook", "handbook")]);
  render(<RAGPage />, { wrapper });
  await screen.findByText("Handbook");

  expect(screen.queryByRole("tab", { name: "pages.kb.search" })).toBeNull();
  expect(screen.queryByPlaceholderText("rag.search.placeholder")).toBeNull();
});

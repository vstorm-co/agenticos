import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import catalog from "../../../../../messages/en.json";
import KBPage from "./page";
import KBDetailPage from "./[id]/page";
import { apiClient } from "@/lib/api-client";
import { NO_EDITIONS } from "@/test-utils/editions";
import { DEFAULT_INGESTION_CONFIG } from "@/lib/ingestion-config";
import type { KBDocument, KnowledgeBase } from "@/types";
import { Perm } from "@/types/permissions";

/**
 * That the KB pages say nothing they wrote themselves.
 *
 * The guard could not see any of the strings pinned here - a one-word label, a
 * template literal, a text node alone on its line, copy behind an `&&` - so
 * `make lint` was clean while the scope labels, the status badges, the drop overlay
 * and the table footer all rendered in English under every locale. #395 reads all
 * four shapes now, which makes this file the second lock rather than the only one.
 *
 * Asserting the English words would prove nothing: a hardcoded "Personal"
 * renders "Personal" too. So this file replaces the global `next-intl` mock
 * with one whose `pages.kb` messages are all marked, exactly as a translated
 * locale would differ from the source. A string the component still owns comes
 * out unmarked and fails.
 */

/** The prefix a "translation" carries. Repeated inside the hoisted factory
 *  below, which cannot reach anything declared out here. */
const MARK = "PL·";

vi.mock("next-intl", async (importOriginal) => {
  const actual = await importOriginal<typeof import("next-intl")>();
  const en = (await import("../../../../../messages/en.json")).default;
  const mark = (message: string) => `PL·${message}`;
  const messages = {
    ...en,
    // The status badge reads the shared `ragStatus` namespace rather than
    // `pages.kb`, so marking only the page's own messages would leave its word
    // indistinguishable from one the component wrote itself.
    audience: { ...en.audience, everyone: mark(en.audience.everyone) },
    ragStatus: Object.fromEntries(Object.entries(en.ragStatus).map(([key, m]) => [key, mark(m)])),
    pages: {
      ...en.pages,
      kb: Object.fromEntries(Object.entries(en.pages.kb).map(([key, m]) => [key, mark(m)])),
    },
  };
  return {
    ...actual,
    useLocale: () => "pl",
    useMessages: () => messages,
    useFormatter: () => actual.createFormatter({ locale: "pl" }),
    useTranslations: (namespace?: string) =>
      actual.createTranslator({
        locale: "pl",
        messages: messages as Parameters<typeof actual.createTranslator>[0]["messages"],
        namespace: namespace as never,
      }),
  };
});

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn(), back: vi.fn() }),
  usePathname: () => "/rag",
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({ id: "kb-1" }),
}));

/** What the caller holds, per test. `vi.hoisted` because the factory below runs
 *  before this module's body does and cannot see a plain `let`. */
const caller = vi.hoisted(() => ({ holds: [] as string[] }));

vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (permission: string) => caller.holds.includes(permission) }),
}));

const COLLECTION: KnowledgeBase = {
  id: "kb-1",
  organization_id: "org-1",
  owner_user_id: null,
  name: "Handbook",
  description: "Everything HR keeps",
  collection_name: "org_handbook",
  scope: "org",
  visibility: "org",
  is_default: true,
  editions_enabled: true,
  ingestion_config: DEFAULT_INGESTION_CONFIG,
  embedding_model: "text-embedding-3-small",
  embedding_provider: "openrouter",
  embedding_secret_id: null,
  embedding_endpoint_id: null,
  embedding_dim: 1536,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: null,
  document_count: 0,
  indexed_count: 0,
  chunk_count: 0,
};

const DOCUMENT: KBDocument = {
  id: "doc-1",
  collection_name: "org_handbook",
  filename: "handbook.pdf",
  filetype: "pdf",
  filesize: 1024,
  // `done`, which is what `app/services/rag_document.py` writes. This said
  // `completed` - a word the badge mapped and the backend has never written, so
  // the fixture agreed with the bug rather than with the server (#356).
  status: "done",
  error_message: null,
  vector_document_id: "vec-1",
  chunk_count: 12,
  has_file: true,
  has_parsed_content: true,
  created_at: "2026-01-02T00:00:00Z",
  completed_at: "2026-01-02T00:01:00Z",
  parser: "pymupdf",
  image_description_model: null,
  embedding_model: "text-embedding-3-small",
  was_overridden: false,
  organizational_unit: null,
};

const SOURCE = {
  id: "src-1",
  name: "Drive",
  connector_type: "gdrive",
  schedule_minutes: 30,
  last_sync_at: null,
  last_sync_status: null,
  last_error: null,
};

function serve() {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    // Not a list, and the create dialog builds its two selects straight off
    // `providers` rather than tolerating whatever arrives - so the catch-all
    // below would hand it `{items, total}` and it would throw on mount.
    if (path === "/rag/embedding-models") {
      return {
        providers: [
          {
            provider: "openrouter",
            name: "OpenRouter",
            keyless: false,
            any_model: false,
            models: [{ model: "text-embedding-3-large", dim: 3072 }],
          },
        ],
      };
    }
    if (path.includes("/editions")) return NO_EDITIONS;
    if (path.includes("/documents")) return { items: [DOCUMENT], total: 57 };
    if (path.endsWith("/connectors")) return { items: [] };
    if (path.endsWith("/sync-sources")) return { items: [SOURCE], total: 1 };
    if (path.includes("/sync-sources")) return { items: [], total: 0 };
    if (path === "/kb") return { items: [COLLECTION], total: 1 };
    if (path.endsWith("/ingestion")) {
      return {
        indexing_status: "complete",
        processing_count: 0,
        indexed_count: 1,
        failed_count: 0,
      };
    }
    if (!path.startsWith("/kb/kb-1")) return { items: [], total: 0 };
    return { ...COLLECTION, can_edit: caller.holds.includes(Perm.collectionsEdit) };
  });
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <Suspense fallback={null}>{children}</Suspense>
    </QueryClientProvider>
  );
}

/**
 * Select a section's tab.
 *
 * The three sections are tabs since #939, so a test asserting on the sync
 * sources has to choose that tab first - previously they were all stacked and
 * everything was on screen at once.
 */
async function openTab(name: string) {
  // `find`, not `get`: the page draws a skeleton until its collection arrives, so
  // a `get` here races the first render rather than the tab being absent.
  await userEvent.click(await screen.findByRole("tab", { name }));
}

async function mountDetail() {
  await act(async () => {
    render(<KBDetailPage params={Promise.resolve({ id: "kb-1" })} />, { wrapper });
  });
  await screen.findByRole("heading", { name: "Handbook", level: 1 });
}

beforeEach(() => {
  // The page writes its tab into the URL, and jsdom's location persists across
  // tests in a file - so without this a test that opened Sync sources leaves the
  // next one mounting on that tab. A browser gets a fresh URL per navigation.
  window.history.replaceState({}, "", "/");
  vi.clearAllMocks();
  caller.holds = [Perm.collectionsView, Perm.collectionsEdit];
  serve();
});

describe("what a collection's own page says", () => {
  it("labels the collection audience using the shared catalog", async () => {
    await mountDetail();

    expect(screen.getByLabelText(`${MARK}Everyone`)).toBeVisible();
  });

  it("takes a document's status badge from the catalog", async () => {
    await mountDetail();

    expect(screen.getByText(`${MARK}Done`)).toBeVisible();
  });

  it("counts a document's chunks through a plural message", async () => {
    // `· ${doc.chunk_count} chunks` was a template literal, which the guard's
    // two-word threshold reads past - and a trailing `s` is a plural only
    // English builds that way.
    await mountDetail();

    expect(screen.getByText(new RegExp(`${MARK}12 chunks`))).toBeVisible();
  });

  it("gives the documents tab a localized count for a screen reader alone", async () => {
    await mountDetail();

    const documents = screen.getByRole("tab", { name: `${MARK}Documents` });
    expect(documents).toHaveAttribute("aria-description", `${MARK}57 documents`);
    expect(documents).not.toHaveTextContent("57");
  });

  it("offers localized file actions to a caller who may upload", async () => {
    await mountDetail();
    expect(screen.getByRole("button", { name: `${MARK}Upload options` })).toBeVisible();
  });

  it("tells a viewer the count without inviting uploads", async () => {
    caller.holds = [Perm.collectionsView];
    await mountDetail();
    expect(screen.getByText("1–20 of 57")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Upload/ })).toBeNull();
    fireEvent.dragEnter(screen.getByRole("heading", { name: "Handbook", level: 1 }), {
      dataTransfer: { types: ["Files"], items: [{ kind: "file", type: "text/plain" }] },
    });
    expect(screen.queryByTestId("project-file-drop-overlay")).toBeNull();
  });

  it("takes a sync source's schedule from the catalog", async () => {
    await mountDetail();
    await openTab(`${MARK}Sync sources`);

    expect(screen.getByText(`${MARK}every 30m`)).toBeVisible();
  });

  it("names the collection in the drop overlay, in words a translator can reach", async () => {
    // Also what pins the drag detection itself: the `DataTransfer` type is the
    // literal "Files", which used to be read out of the catalog as `files2`.
    // Translated, it would never match and this overlay would never appear.
    await mountDetail();

    fireEvent.dragEnter(screen.getByRole("heading", { name: "Handbook", level: 1 }), {
      dataTransfer: { types: ["Files"], items: [{ kind: "file", type: "text/plain" }] },
    });

    const overlay = await screen.findByTestId("project-file-drop-overlay");
    expect(overlay).toHaveTextContent(`${MARK}Drop to upload · Handbook`);
  });
});

describe("what the list of collections says", () => {
  it("takes a card's scope word from the catalog", async () => {
    // Only a deployment-wide collection names its scope on the card: the
    // audience chip already says personal or organization.
    const served = vi.mocked(apiClient.get).getMockImplementation();
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path === "/kb" ? { items: [{ ...COLLECTION, scope: "app" }], total: 1 } : served?.(path),
    );
    await act(async () => {
      render(<KBPage />, { wrapper });
    });

    expect(await screen.findByText(new RegExp(`${MARK}App-wide`))).toBeVisible();
  });

  it("draws the card's own class list rather than reading one out of the catalog", async () => {
    await act(async () => {
      render(<KBPage />, { wrapper });
    });

    const card = (await screen.findByRole("link", { name: `${MARK}Open Handbook` })).parentElement;
    expect(card).toHaveClass("bg-card");
    // Marked, had it come through `t()` - `cn()` would have been handed
    // "PL·group border-border …" and the card would have lost every style.
    expect(card?.className).not.toContain(MARK);
    // The `group-hover` that needed it was on the delete button #303 removed.
    expect(card?.className.split(/\s+/)).not.toContain("group");
  });
});

describe("the catalog itself", () => {
  it("holds no Tailwind and no DataTransfer type under pages.kb", () => {
    // `groupBorderBorderBg2`, `files2` and `files3` were all in here: a class
    // list and, twice, the DOM's own name for a dragged file. Neither is
    // something a person reads, and both break when somebody translates them.
    const kb: Record<string, string> = catalog.pages.kb;

    expect(Object.keys(kb)).not.toContain("groupBorderBorderBg2");
    expect(Object.keys(kb)).not.toContain("files2");
    expect(Object.keys(kb)).not.toContain("files3");
    for (const [key, message] of Object.entries(kb)) {
      expect(message, key).not.toMatch(/(?:^|\s)(?:flex|rounded-xl|bg-card|border-border)(?:\s|$)/);
    }
  });
});

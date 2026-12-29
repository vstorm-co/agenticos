import { chooseRowAction, openRowActions } from "@/test-utils/row-actions";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { KnowledgeIntegrations } from "./reusable-integrations";
import { apiClient } from "@/lib/api-client";
import { useOrgStore } from "@/stores";
import { DEFAULT_INGESTION_CONFIG } from "@/lib/ingestion-config";
import type { SyncSourceRead } from "@/lib/rag-api";
import type { KnowledgeBase } from "@/types";
import type { OrgRole } from "@/types/organization";
import type {
  ServiceConnectionKind,
  ServiceConnectionRecord,
  ServiceConnectionStyle,
} from "@/lib/service-connections-api";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const ORG_ID = "org-1";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const UNASSIGNED: SyncSourceRead = {
  id: "s1",
  organization_id: ORG_ID,
  name: "Handbook drive",
  connector_type: "gdrive",
  collection_name: null,
  knowledge_base_id: null,
  config: { folder_id: "abc" },
  secret_id: null,
  organizational_unit: null,
  sync_mode: "full",
  schedule_minutes: null,
  is_active: true,
  last_sync_at: null,
  last_sync_status: null,
  last_error: null,
  created_at: "2026-07-01T00:00:00Z",
};

function kb(id: string, name: string, collection: string): KnowledgeBase {
  return {
    id,
    name,
    description: null,
    collection_name: collection,
    scope: "org",
    organization_id: ORG_ID,
    owner_user_id: null,
    is_default: false,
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

const TARGETS = [kb("kb-1", "Handbook", "handbook_a1"), kb("kb-2", "Runbooks", "runbooks_b2")];

function serve(
  role: OrgRole,
  sources: SyncSourceRead[],
  connectorsAvailable = true,
  serviceConnections: boolean | ServiceConnectionRecord[] = false,
) {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path === "/me/permissions")
      return {
        organization_id: ORG_ID,
        role,
        is_app_admin: false,
        // The section keys on the permission the endpoints gate on, so the
        // fake answers the way the server would for each role.
        permissions:
          role === "owner" || role === "admin" || role === "builder"
            ? [{ permission: "connections:manage", scope: "all" }]
            : [],
      };
    if (path === "/service-connections")
      return {
        items: Array.isArray(serviceConnections)
          ? serviceConnections
          : serviceConnections
            ? [
                {
                  id: "local-1",
                  organization_id: ORG_ID,
                  kind: "embedding",
                  provider: "ollama",
                  name: "Office embeddings",
                  base_url: "http://ollama:11434/v1",
                  is_active: true,
                  secret_id: null,
                  requires_key: false,
                  model: null,
                  price_per_million_tokens: null,
                  created_at: "2026-07-01T00:00:00Z",
                  updated_at: null,
                },
              ]
            : [],
        total: Array.isArray(serviceConnections)
          ? serviceConnections.length
          : serviceConnections
            ? 1
            : 0,
      };
    if (path === `/orgs/${ORG_ID}/integrations`) return { items: sources, total: sources.length };
    if (path === `/orgs/${ORG_ID}/integrations/connectors`)
      return {
        items: connectorsAvailable
          ? [{ type: "gdrive", name: "Google Drive", config_schema: {}, enabled: true }]
          : [],
      };
    throw new Error(`unexpected GET ${path}`);
  });
}

describe("KnowledgeIntegrations", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useOrgStore.setState({ activeOrgId: ORG_ID });
  });

  it("explains unavailable connectors instead of asking for an impossible action", async () => {
    serve("owner", [], false);
    render(<KnowledgeIntegrations targets={TARGETS} />, { wrapper });

    expect(
      await screen.findByText(
        "No source connectors are available. An administrator can enable a connector for this deployment.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Add integration" })).not.toBeInTheDocument();
    expect(
      screen.queryByText(
        "Nothing here yet. Add one to connect a source before you know which knowledge bases will need it.",
      ),
    ).not.toBeInTheDocument();
  });

  it.each([
    ["embedding", "ollama", "Embedding server"],
    ["ocr", "liteparse", "OCR server (LiteParse)"],
    ["document_parser", "docling", "Document parser"],
  ] satisfies [ServiceConnectionKind, ServiceConnectionStyle, string][])(
    "labels %s by its own service kind",
    async (kind, provider, label) => {
      const service: ServiceConnectionRecord = {
        id: "kind-fixture",
        name: "Review service",
        kind,
        provider,
        organization_id: ORG_ID,
        base_url: "http://service:5001",
        secret_id: null,
        requires_key: false,
        model: null,
        price_per_million_tokens: null,
        is_active: true,
        created_at: "2026-11-26T12:00:00Z",
        updated_at: null,
      };
      serve("owner", [], true, [service]);
      render(<KnowledgeIntegrations targets={TARGETS} />, { wrapper });
      const name = await screen.findByText("Review service");
      const row = name.closest("tr");
      if (!row) throw new Error("Missing service row");
      expect(within(row).getByText(label)).toBeVisible();
      if (kind === "document_parser") {
        expect(within(row).queryByText("OCR server (LiteParse)")).not.toBeInTheDocument();
      }
    },
  );

  it("leaves out a transcription server, which no collection uses", async () => {
    const server = {
      id: "speech-1",
      name: "Whisper",
      kind: "speech",
      provider: "openai_compatible",
      organization_id: ORG_ID,
      base_url: "http://whisper:8000/v1",
      secret_id: null,
      requires_key: false,
      model: null,
      price_per_million_tokens: null,
      is_active: true,
      created_at: "2026-12-24T12:00:00Z",
      updated_at: null,
      // A kind the API lists and the console does not type: it registers none.
    } as unknown as ServiceConnectionRecord;
    serve("owner", [UNASSIGNED], true, [server]);
    render(<KnowledgeIntegrations targets={TARGETS} />, { wrapper });

    // Counted once both lists are read: the source alone.
    expect(await screen.findByText("1 integration")).toBeVisible();
    expect(screen.getByText("Handbook drive")).toBeVisible();
    expect(screen.queryByText("Whisper")).not.toBeInTheDocument();
  });

  it("shows sources and local services in one table with distinct actions", async () => {
    serve("owner", [UNASSIGNED], true, true);
    render(<KnowledgeIntegrations targets={TARGETS} />, { wrapper });
    await screen.findByText("Office embeddings");
    const table = screen.getByRole("table");
    expect(screen.getAllByRole("table")).toHaveLength(1);
    expect(within(table).getByText("Handbook drive")).toBeVisible();
    expect(within(table).getByText("Google Drive")).toBeVisible();
    expect(within(table).getByText("Embedding server")).toBeVisible();
    const serviceRow = screen.getByText("Office embeddings").closest("tr");
    if (!serviceRow) throw new Error("Missing service connection row");
    const service = await openRowActions("Office embeddings", serviceRow);
    expect(service.queryByRole("menuitem", { name: "Use in knowledge base" })).toBeNull();
    await userEvent.keyboard("{Escape}");
    const source = await openRowActions("Handbook drive");
    expect(source.getByRole("menuitem", { name: "Use in knowledge base" })).toBeVisible();
    expect(screen.getByText("2 integrations")).toBeVisible();
  });

  it("lets one integration be used in a second knowledge base", async () => {
    // The journey the deleted organization page owned, and the reason this
    // section exists: configure a connector once, then feed two collections
    // from it without retyping the credentials - which are masked and could not
    // be retyped anyway.
    serve("owner", [UNASSIGNED]);
    vi.mocked(apiClient.post).mockResolvedValue({ ...UNASSIGNED, id: "s2" });
    render(<KnowledgeIntegrations targets={TARGETS} />, { wrapper });

    await chooseRowAction("Handbook drive", "Use in knowledge base");
    await userEvent.click(screen.getByRole("combobox", { name: "Knowledge base" }));
    await userEvent.click(screen.getByRole("option", { name: "Runbooks" }));
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Use in knowledge base" }),
    );

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/kb/kb-2/sync-sources/s1/clone", {
        collection_name: "runbooks_b2",
        name: "Handbook drive (Runbooks)",
      }),
    );
    // Still listed: the next collection needs it too.
    expect(screen.getByText("Handbook drive")).toBeInTheDocument();
  });

  it("shows a member nothing, and asks the endpoint nothing", async () => {
    // The routes behind this section are owner/admin-only. A section that could
    // only report a refusal is worse than no section, and a request that can
    // only 403 is worse than no request.
    serve("member", [UNASSIGNED]);
    render(<KnowledgeIntegrations targets={TARGETS} />, { wrapper });

    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/me/permissions"));
    expect(screen.queryByText("Integrations")).not.toBeInTheDocument();
    expect(apiClient.get).not.toHaveBeenCalledWith(`/orgs/${ORG_ID}/integrations`);
  });
});

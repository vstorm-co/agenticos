import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CreateKBDialog } from "./create-kb-dialog";
import { apiClient } from "@/lib/api-client";
import type { ServiceConnectionRecord } from "@/lib/service-connections-api";
import { ApiError } from "@/lib/api-error";
import { INGESTION_LIMITS } from "@/lib/ingestion-config";
import { Perm } from "@/types/permissions";
import type { Permission } from "@/types/permissions";
import type { ModelProfile } from "@/types/providers";
import { providerMarkIn } from "@/test-utils/brand-marks";

/**
 * The Embeddings section of Create knowledge base, as somebody reading it sees it.
 *
 * Both selects here choose something billed to an OpenRouter key, and both used
 * to say so in bare text: "Deployment key", "OpenRouter", `text-embedding-3-large`.
 * The rest of the product draws that choice with the service's own mark, three
 * clicks away in the Builder. `create-kb-dialog.test.tsx` covers what the form
 * posts; this covers what it shows.
 */

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const SECRETS = {
  items: [
    { id: "s-1", name: "OpenRouter prod", hint: "3123", purpose: "openrouter", kind: "api_key" },
    // A key for something else entirely: it must not be offered as one that can
    // pay for embeddings, and its mark must not appear in this select either.
    { id: "s-2", name: "Tavily", hint: "9999", purpose: "tavily", kind: "api_key" },
  ],
  total: 2,
};

/**
 * The same vault plus a key for the *other* embedding provider.
 *
 * Only the provider tests hold it: an OpenAI key in the vault is also what the
 * image-description form reads, and holding one is exactly when that form stops
 * offering to store one - so serving it everywhere would answer a question two
 * tests below are asking.
 */
const SECRETS_WITH_OPENAI = {
  items: [
    ...SECRETS.items,
    { id: "s-3", name: "OpenAI prod", hint: "7777", purpose: "openai", kind: "api_key" },
  ],
  total: 3,
};

const EMBEDDING_MODELS = {
  providers: [
    {
      provider: "openrouter",
      name: "OpenRouter",
      keyless: false,
      any_model: false,
      models: [
        { model: "text-embedding-3-large", dim: 3072 },
        { model: "text-embedding-3-small", dim: 1536 },
      ],
    },
    {
      provider: "openai",
      name: "OpenAI",
      keyless: false,
      any_model: false,
      models: [{ model: "text-embedding-3-small", dim: 1536 }],
    },
    {
      provider: "bedrock",
      name: "Amazon Bedrock",
      keyless: false,
      any_model: false,
      secret_kind: "aws_credentials",
      models: [{ model: "amazon.titan-embed-text-v2:0", dim: 1024 }],
    },
    // An Ollama on the deployment's own network: offered only where the
    // deployment named its address, and paid by nobody.
    {
      provider: "ollama",
      name: "Ollama",
      keyless: true,
      any_model: false,
      models: [{ model: "nomic-embed-text", dim: 768 }],
    },
    // A gateway that serves any model it is asked for: no list, a typed model,
    // and a service connection that holds the key.
    {
      provider: "openai_compatible",
      name: "Custom (OpenAI-compatible)",
      keyless: false,
      any_model: true,
      models: [],
    },
  ],
};

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

/** Wait for the Embeddings section to have its models: it is open, but they load. */
async function embeddingsShown() {
  // By its id: the model that reads pictures has a "Model" field of its own.
  await screen.findByLabelText("Model", { selector: "#kb-embedding-model" });
}

/**
 * The deployment-wide switch, a deployment admin's rare choice, folded under
 * More options; unfolded here the first time it is asked for.
 */
async function deploymentWide() {
  const name = "Every organization (deployment-wide)";
  const shown = screen.queryByRole("switch", { name });
  if (shown) return shown;
  await userEvent.click(screen.getByRole("button", { name: "More options" }));
  return screen.getByRole("switch", { name });
}

/** Unfold what the parser cards leave folded: chunking, OCR and the images model. */
async function openParsing() {
  await userEvent.click(screen.getByRole("button", { name: "Chunking and parsing details" }));
}

/** What the caller may do, and what their vault holds, per test. */
/** The servers a keyless provider can be pointed at: the organization's own and a deployment-wide one. */
const LOCAL_SERVICES: ServiceConnectionRecord[] = [
  {
    id: "ls-1",
    organization_id: "org-1",
    kind: "embedding",
    provider: "ollama",
    name: "GPU box",
    base_url: "http://ollama:11434/v1",
    is_active: true,
    secret_id: null,
    requires_key: false,
    model: null,
    price_per_million_tokens: null,
    created_at: "2026-09-01T00:00:00Z",
    updated_at: null,
  },
  {
    id: "ls-2",
    organization_id: null,
    kind: "embedding",
    provider: "ollama",
    name: "Shared Ollama",
    base_url: "http://ollama.shared:11434/v1",
    is_active: true,
    secret_id: null,
    requires_key: false,
    model: null,
    price_per_million_tokens: null,
    created_at: "2026-09-01T00:00:00Z",
    updated_at: null,
  },
  {
    id: "conn-1",
    organization_id: "org-1",
    kind: "embedding",
    provider: "openai_compatible",
    name: "Corp gateway",
    base_url: "https://gw.example/v1",
    is_active: true,
    secret_id: "s-9",
    requires_key: true,
    model: null,
    price_per_million_tokens: null,
    created_at: "2026-09-01T00:00:00Z",
    updated_at: null,
  },
  // An OCR sidecar is not somewhere to embed, so it must not be offered here.
  {
    id: "ls-3",
    organization_id: "org-1",
    kind: "ocr",
    provider: "liteparse",
    name: "OCR box",
    base_url: "http://ocr:8000",
    is_active: true,
    secret_id: null,
    requires_key: false,
    model: null,
    price_per_million_tokens: null,
    created_at: "2026-09-01T00:00:00Z",
    updated_at: null,
  },
];

const state = {
  appAdmin: false,
  profiles: [] as ModelProfile[],
  services: LOCAL_SERVICES,
  permissions: [] as Permission[],
  secrets: SECRETS,
  // What `GET /rag/embedding-models/openrouter?base_url=` answers, per test.
  endpointModels: undefined as
    { provider: string; models: { model: string; dim: number }[]; source: string } | undefined,
};

/**
 * Answer every request the dialog makes.
 *
 * `embeddingModels: "refused"` is the third state the Embeddings section has to
 * draw: with `staleTime: Infinity` the rejection is cached for as long as the
 * dialog lives, so it is not a slow success that eventually arrives.
 */
function serve(embeddingModels: typeof EMBEDDING_MODELS | "refused" = EMBEDDING_MODELS) {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path === "/secrets") return state.secrets;
    if (path === "/service-connections")
      return { items: state.services, total: state.services.length };
    if (path.startsWith("/rag/embedding-models/openrouter?base_url=")) {
      if (state.endpointModels === undefined) throw new Error("not asked in this test");
      return state.endpointModels;
    }
    if (path === "/rag/embedding-models") {
      if (embeddingModels === "refused") throw new Error("502 Bad Gateway");
      return embeddingModels;
    }
    // The images section reads the caller's permissions, the provider catalog
    // and what each provider publishes. Answering a list shape at
    // `/me/permissions` is not "no permissions", it is a `TypeError`.
    if (path === "/me/permissions")
      return {
        organization_id: "org-1",
        role: "builder",
        is_app_admin: state.appAdmin,
        permissions: state.permissions.map((permission) => ({ permission, scope: "all" })),
      };
    if (path === "/providers/model-profiles")
      return { items: state.profiles, total: state.profiles.length };
    if (path === "/providers/catalog")
      return {
        items: [
          {
            id: "openai",
            name: "OpenAI",
            secret_kind: "api_key",
            supports_base_url: false,
            keyless: false,
            any_model: false,
            apis: ["responses", "chat"],
            native_api: "responses",
          },
        ],
        total: 1,
      };
    if (path === "/secrets/purposes")
      return {
        items: [
          {
            id: "openai",
            label: "OpenAI",
            category: "model_provider",
            kind: "api_key",
            help_url: null,
            description: "OpenAI keys",
          },
        ],
        total: 1,
      };
    if (path === "/providers/openai/models") return { items: [], total: 0, source: null };
    return { items: [], total: 0 };
  });
}

/**
 * Turn off what a new base starts with on: pictures and scans read by a model,
 * which wait for a model to be chosen. Most tests are about something else.
 */
async function readWithoutModel() {
  await userEvent.click(screen.getByRole("switch", { name: "Describe images" }));
  await userEvent.click(screen.getByRole("switch", { name: "Read scanned pages (OCR)" }));
}

/**
 * Mount the dialog. Called by each test, so a test can set the caller up first.
 * `modelReading` keeps the starting configuration instead of turning it off.
 */
async function show({ modelReading = false } = {}) {
  render(<CreateKBDialog open onOpenChange={vi.fn()} />, { wrapper });
  if (!modelReading) await readWithoutModel();
}

beforeEach(() => {
  vi.clearAllMocks();
  state.permissions = [
    Perm.connectionsManage,
    Perm.modelsManage,
    Perm.secretsEdit,
    Perm.secretsCreate,
  ];
  state.services = LOCAL_SERVICES;
  state.appAdmin = false;
  state.profiles = [];
  state.secrets = SECRETS;
  state.endpointModels = undefined;
  serve();
});

describe("who can search it", () => {
  it("offers the whole organization by default, and only me as a personal base", async () => {
    // The organization by default (#2072); "only me" is what a personal base was.
    await show();

    expect(screen.getByRole("radio", { name: /Everyone/ })).toHaveAttribute("aria-checked", "true");
    await userEvent.click(screen.getByRole("radio", { name: /Only me/ }));
    expect(screen.getByRole("radio", { name: /Only me/ })).toHaveAttribute("aria-checked", "true");
  });
});

describe("deployment-wide resource boundaries", () => {
  it("clears the organization embedding key and offers only deployment connections", async () => {
    state.appAdmin = true;
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(await screen.findByRole("option", { name: /OpenRouter prod/ }));
    await userEvent.click(await deploymentWide());
    expect(screen.queryByLabelText("Key")).toBeNull();
    expect(screen.queryByRole("radio", { name: /LlamaParse/ })).toBeNull();
    await userEvent.click(screen.getByLabelText("Embedding provider"));
    expect(screen.queryByRole("option", { name: "OpenRouter" })).toBeNull();
    expect(screen.queryByRole("option", { name: "OpenAI" })).toBeNull();
    expect(screen.queryByRole("option", { name: "Amazon Bedrock" })).toBeNull();
    await userEvent.click(screen.getByRole("option", { name: "Ollama" }));
    await userEvent.click(screen.getByLabelText("Server"));
    expect(screen.queryByRole("option", { name: /GPU box/ })).toBeNull();
    await userEvent.click(await screen.findByRole("option", { name: /Shared Ollama/ }));
    await userEvent.type(screen.getByLabelText("Name"), "Shared knowledge");
    vi.mocked(apiClient.post).mockResolvedValue({ id: "created" });
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/kb",
        expect.objectContaining({
          scope: "app",
          embedding_provider: "ollama",
          embedding_endpoint_id: "ls-2",
        }),
      ),
    );
    expect(vi.mocked(apiClient.post).mock.calls[0]?.[1]).not.toHaveProperty("embedding_secret_id");
  });

  it.each(["llamaparse", "liteparse", "docling"] as const)(
    "clears incompatible %s settings before app creation",
    async (parser) => {
      state.appAdmin = true;
      state.secrets = {
        items: [
          ...SECRETS.items,
          {
            id: "llama-key",
            name: "Llama account",
            hint: "1111",
            purpose: "llamaparse",
            kind: "api_key",
          },
        ],
        total: 3,
      };
      state.services = [
        ...LOCAL_SERVICES,
        ...["org-1", null].map<ServiceConnectionRecord>((organization_id, index) => ({
          id: `docling-${index}`,
          organization_id,
          kind: "document_parser",
          provider: "docling",
          name: index === 0 ? "Org Docling" : "Shared Docling",
          base_url: "http://docling:5001",
          is_active: true,
          secret_id: null,
          requires_key: false,
          model: null,
          price_per_million_tokens: null,
          created_at: "2026-09-01T00:00:00Z",
          updated_at: null,
        })),
      ];
      await show();
      await embeddingsShown();
      const name =
        parser === "llamaparse" ? /LlamaParse/ : parser === "docling" ? /Docling/ : /LiteParse/;
      await userEvent.click(screen.getByRole("radio", { name }));
      await openParsing();
      if (parser === "llamaparse") {
        await userEvent.click(screen.getByLabelText("LlamaParse key"));
        await userEvent.click(await screen.findByRole("option", { name: /Llama account/ }));
      } else if (parser === "liteparse") {
        await userEvent.click(screen.getByRole("switch", { name: "Read scanned pages (OCR)" }));
        await userEvent.click(screen.getByLabelText("OCR server"));
        await userEvent.click(await screen.findByRole("option", { name: "OCR box" }));
      } else {
        await userEvent.click(screen.getByLabelText("Parser server"));
        await userEvent.click(await screen.findByRole("option", { name: "Org Docling" }));
      }
      await userEvent.click(await deploymentWide());
      if (parser === "docling") {
        expect(screen.getByLabelText("Parser server")).toHaveTextContent("Choose a server");
        await userEvent.click(screen.getByLabelText("Parser server"));
        expect(screen.queryByRole("option", { name: "Org Docling" })).toBeNull();
        await userEvent.click(await screen.findByRole("option", { name: /Shared Docling/ }));
      }
      await userEvent.click(screen.getByLabelText("Server"));
      await userEvent.click(await screen.findByRole("option", { name: /Shared Ollama/ }));
      await userEvent.type(screen.getByLabelText("Name"), "App parser");
      vi.mocked(apiClient.post).mockResolvedValue({ id: "created" });
      await userEvent.click(screen.getByRole("button", { name: "Create" }));
      await waitFor(() =>
        expect(apiClient.post).toHaveBeenCalledWith(
          "/kb",
          expect.objectContaining({
            scope: "app",
            ...(parser === "llamaparse"
              ? {}
              : {
                  ingestion_config: expect.objectContaining({
                    pdf_parser: parser,
                    llamaparse_secret_id: null,
                    ocr_endpoint_id: null,
                    parser_connection_id: parser === "docling" ? "docling-1" : null,
                  }),
                }),
          }),
        ),
      );
      if (parser === "llamaparse") {
        expect(vi.mocked(apiClient.post).mock.calls[0]?.[1]).not.toHaveProperty("ingestion_config");
      }
    },
  );

  it("clears an organization server and does not restore it when returning to organization scope", async () => {
    state.appAdmin = true;
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Embedding provider"));
    await userEvent.click(await screen.findByRole("option", { name: "Ollama" }));
    await userEvent.click(screen.getByLabelText("Server"));
    await userEvent.click(await screen.findByRole("option", { name: /GPU box/ }));
    await userEvent.click(await deploymentWide());
    expect(screen.getByLabelText("Server")).toHaveTextContent("Choose a server");
    await userEvent.click(await deploymentWide());
    expect(screen.getByLabelText("Server")).toHaveTextContent("Choose a server");
    await userEvent.click(screen.getByLabelText("Server"));
    expect(await screen.findByRole("option", { name: /GPU box/ })).toBeVisible();
  });
});

describe("the embedding key picker", () => {
  it("draws the mark for every key it offers, and its masked tail", async () => {
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Key"));

    const key = await screen.findByRole("option", { name: /OpenRouter prod/ });
    expect(providerMarkIn(key)).toBe("openrouter");
    expect(key).toHaveTextContent("····3123");
  });

  it("offers no deployment key, because there is none", async () => {
    // Every collection pays with a vault key of its own. The row that used to
    // read "Deployment key" offered a collection that embedded on a variable
    // the operator set once for everybody, which is what this removed.
    await show();
    await embeddingsShown();
    expect(screen.getByLabelText("Key")).toHaveTextContent("Choose a key");
    await userEvent.click(screen.getByLabelText("Key"));

    expect(screen.queryByRole("option", { name: /Deployment key/ })).toBeNull();
  });

  it("offers no key that cannot pay for embeddings", async () => {
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Key"));

    expect(screen.queryByRole("option", { name: /Tavily/ })).toBeNull();
  });

  it("shows the selected key's mark on the closed trigger", async () => {
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(await screen.findByRole("option", { name: /OpenRouter prod/ }));

    expect(providerMarkIn(screen.getByLabelText("Key"))).toBe("openrouter");
  });
});

describe("the embedding model picker", () => {
  it("names the model the collection would be created with", async () => {
    // The one choice in this dialog that cannot be revisited - the vector column
    // is created at the model's width - and the trigger used to sit on its
    // placeholder for as long as the dialog was open. Mounting a controlled
    // Radix select before its options exist writes the value onto a hidden
    // native `<select>` with no matching `<option>`, reads `""` back out of the
    // change event, and hands that to `onValueChange`, which is `setState`.
    await show();
    await embeddingsShown();

    expect(await screen.findByLabelText("Model")).toHaveTextContent("text-embedding-3-large");
    expect(screen.queryByText("Loading models…")).toBeNull();
  });

  it("says the list is still loading rather than offering an empty picker", async () => {
    // Asserted before the query resolves, which is the state the placeholder is
    // for: no select at all, because one whose value arrives after its options
    // is the bug above. Nothing else is touched, so the query is still in flight.
    await show({ modelReading: true });

    expect(screen.getByText("Loading models…")).toBeInTheDocument();
    expect(screen.queryByLabelText("Model", { selector: "#kb-embedding-model" })).toBeNull();
  });

  it("draws the mark of the key that pays, beside every model id", async () => {
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Model"));

    expect(
      providerMarkIn(await screen.findByRole("option", { name: /text-embedding-3-small/ })),
    ).toBe("openrouter");
  });

  it("says every model's width in the list, and calls none of them a default", async () => {
    // There is no deployment default any more: the first model the provider
    // serves is preselected, and what tells the rows apart is the width the
    // vector column would be created at.
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Model"));

    const preselected = await screen.findByRole("option", { name: /text-embedding-3-large/ });
    expect(preselected).toHaveTextContent(/3,?072 dimensions/);
    expect(preselected).not.toHaveTextContent(/default/);
  });
});

/**
 * Whose endpoint serves the model, which used to be nobody's choice: every
 * request went to openrouter.ai, hardcoded, whatever key the collection had.
 */
describe("choosing the provider", () => {
  beforeEach(() => {
    state.secrets = SECRETS_WITH_OPENAI;
  });

  it("offers only the models the chosen provider serves", async () => {
    await show();
    await embeddingsShown();
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    await userEvent.click(await screen.findByRole("option", { name: "OpenAI" }));
    await userEvent.click(screen.getByLabelText("Model"));

    expect(await screen.findByRole("option", { name: /text-embedding-3-small/ })).toBeVisible();
    expect(screen.queryByRole("option", { name: /text-embedding-3-large/ })).toBeNull();
  });

  it("offers only the keys that provider will accept", async () => {
    await show();
    await embeddingsShown();
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    await userEvent.click(await screen.findByRole("option", { name: "OpenAI" }));
    await userEvent.click(screen.getByLabelText("Key"));

    expect(await screen.findByRole("option", { name: /OpenAI prod/ })).toBeVisible();
    expect(screen.queryByRole("option", { name: /OpenRouter prod/ })).toBeNull();
  });

  it("uses the organization's AWS credential for a Bedrock collection", async () => {
    state.secrets = {
      items: [
        ...SECRETS.items,
        {
          id: "aws",
          name: "AWS Frankfurt",
          hint: "1234",
          purpose: "bedrock",
          kind: "aws_credentials",
        },
        { id: "wrong", name: "Wrong kind", hint: "5678", purpose: "bedrock", kind: "api_key" },
      ],
      total: 4,
    };
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Embedding provider"));
    await userEvent.click(screen.getByRole("option", { name: "Amazon Bedrock" }));
    await userEvent.click(screen.getByLabelText("Key"));
    expect(screen.queryByRole("option", { name: /Wrong kind/ })).toBeNull();
    await userEvent.click(await screen.findByRole("option", { name: /AWS Frankfurt/ }));
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    vi.mocked(apiClient.post).mockResolvedValue({ id: "created" });
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/kb",
        expect.objectContaining({
          embedding_provider: "bedrock",
          embedding_model: "amazon.titan-embed-text-v2:0",
          embedding_secret_id: "aws",
        }),
      ),
    );
  });

  it("asks for a server rather than a key on a keyless provider", async () => {
    // The server refuses a key named for an Ollama, so the key select would offer
    // only a mistake. What such a provider needs is an address, and the picker
    // offers the servers registered for it - the organization's and the
    // deployment-wide one, marked - and nothing registered for OCR.
    await show();
    await embeddingsShown();
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    await userEvent.click(await screen.findByRole("option", { name: "Ollama" }));

    expect(screen.queryByLabelText("Key")).toBeNull();
    const server = screen.getByLabelText("Server");
    expect(server).toHaveTextContent("Choose a server");
    await userEvent.click(server);
    expect(await screen.findByRole("option", { name: /GPU box/ })).toBeVisible();
    expect(screen.getByRole("option", { name: /Shared Ollama \(deployment\)/ })).toBeVisible();
    expect(screen.queryByRole("option", { name: /OCR box/ })).toBeNull();
  });

  it("posts a keyless provider with its server and no key", async () => {
    await show();
    await embeddingsShown();
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    await userEvent.click(await screen.findByRole("option", { name: "Ollama" }));
    await userEvent.click(screen.getByLabelText("Server"));
    await userEvent.click(await screen.findByRole("option", { name: /GPU box/ }));
    await userEvent.type(screen.getByLabelText("Name"), "Local");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    const body = vi.mocked(apiClient.post).mock.calls[0]?.[1] as Record<string, unknown>;
    expect(body.embedding_provider).toBe("ollama");
    expect(body.embedding_model).toBe("nomic-embed-text");
    expect(body.embedding_endpoint_id).toBe("ls-1");
    expect(body).not.toHaveProperty("embedding_secret_id");
  });

  it("puts a refusal about the server under the picker", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(400, "Choose the server this collection embeds through", {
        error: {
          code: "BAD_REQUEST",
          message: "Choose the server this collection embeds through",
          details: {
            fields: [
              {
                field: "embedding_endpoint_id",
                message: "Choose the server this collection embeds through",
              },
            ],
          },
        },
      }),
    );
    await show();
    await embeddingsShown();
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    await userEvent.click(await screen.findByRole("option", { name: "Ollama" }));
    await userEvent.type(screen.getByLabelText("Name"), "Local");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(
      await screen.findByText("Choose the server this collection embeds through"),
    ).toBeInTheDocument();
  });

  it("forgets a server chosen for the provider being left behind", async () => {
    await show();
    await embeddingsShown();
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    await userEvent.click(await screen.findByRole("option", { name: "Ollama" }));
    await userEvent.click(screen.getByLabelText("Server"));
    await userEvent.click(await screen.findByRole("option", { name: /GPU box/ }));
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    await userEvent.click(await screen.findByRole("option", { name: "OpenAI" }));
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    await userEvent.click(await screen.findByRole("option", { name: "Ollama" }));

    expect(screen.getByLabelText("Server")).toHaveTextContent("Choose a server");
  });

  it("forgets a key chosen for the provider being left behind", async () => {
    // A key is a key for a provider: an OpenRouter key sent to OpenAI's address
    // is refused after it has already arrived. Moving the provider empties the
    // key select rather than carrying the wrong key over to be refused on save.
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(await screen.findByRole("option", { name: /OpenRouter prod/ }));
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    await userEvent.click(await screen.findByRole("option", { name: "OpenAI" }));

    expect(screen.getByLabelText("Key")).toHaveTextContent("Choose a key");
  });

  it("puts a refusal about the key under the picker rather than in a toast", async () => {
    // The server is the authority on whether a collection may be created without
    // a key - there is no deployment key to fall back to, so it refuses on the
    // field - and the refusal has to land where the empty select is.
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(400, "Choose the vault key that pays", {
        error: {
          code: "BAD_REQUEST",
          message: "Choose the vault key that pays",
          details: {
            fields: [{ field: "embedding_secret_id", message: "Choose the vault key that pays" }],
          },
        },
      }),
    );
    await show();
    await embeddingsShown();
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(await screen.findByText("Choose the vault key that pays")).toBeInTheDocument();
  });

  it("posts the provider, its key and the model the provider serves", async () => {
    await show();
    await embeddingsShown();
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    await userEvent.click(await screen.findByRole("option", { name: "OpenAI" }));
    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(await screen.findByRole("option", { name: /OpenAI prod/ }));
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    const body = vi.mocked(apiClient.post).mock.calls.at(-1)?.[1] as Record<string, unknown>;
    expect(body.embedding_provider).toBe("openai");
    expect(body.embedding_secret_id).toBe("s-3");
    // The deployment default is 3072-wide and OpenAI's entry here serves only the
    // 1536 one, so the model has to move with the provider - posting the default
    // would create a column the provider cannot fill.
    expect(body.embedding_model).toBe("text-embedding-3-small");
  });
});

/**
 * Three states, not two.
 *
 * The section said "Loading models…" whether the request was in flight or had
 * been refused. After the client's one retry the query is settled in error for
 * the life of the dialog, so that sentence described something that was not
 * going to happen - and the model is frozen at creation, the vector column
 * being made at its width, so it is the one choice here nobody can revisit.
 */
describe("when the embedding model list cannot be read", () => {
  beforeEach(async () => {
    // The same dialog against a refused list. `serve` is called again because
    // the suite-wide `beforeEach` has already answered everything; `show` is
    // called here rather than per test, since every test in this block wants
    // the same refused mount.
    cleanup();
    vi.clearAllMocks();
    state.permissions = [
      Perm.connectionsManage,
      Perm.modelsManage,
      Perm.secretsEdit,
      Perm.secretsCreate,
    ];
    serve("refused");
    await show();
  });

  it("says the list was refused rather than that it is still coming", async () => {
    expect(await screen.findByText(/The list of providers could not be read/)).toBeInTheDocument();
    expect(screen.queryByText("Loading models…")).toBeNull();
  });

  it("says that creating will be refused, since no provider or key can be chosen", async () => {
    // There is no deployment default to fall back to: without the list nobody
    // can name a provider or a key, and the server refuses a collection that
    // names neither. Being told that is the difference between a choice not
    // offered and a refusal discovered on submit.

    expect(await screen.findByText(/will be refused until it can/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create" })).toBeInTheDocument();
  });

  it("offers no model picker to choose from a list it does not have", async () => {
    await screen.findByText(/could not be read/);

    expect(screen.queryByLabelText("Model")).toBeNull();
  });
});

describe("the two keys this dialog can store", () => {
  /**
   * On a fresh deployment both offers appear at once - an embedding key in the
   * Embeddings section and a model-provider key in the describing-model form,
   * four inches apart, writing different secrets under different purposes. Both
   * were labelled "Add a key", so a screen reader heard the same button twice
   * and a test could only tell them apart by DOM position.
   */

  it("names each of them, so neither of them is just 'a key'", async () => {
    await show();
    await embeddingsShown();
    await openParsing();
    await userEvent.click(screen.getByLabelText("Describe images"));
    await userEvent.click(await screen.findByLabelText("Provider"));
    await userEvent.click(screen.getByRole("option", { name: /OpenAI/ }));

    // Two offers, and the accessible name is what tells them apart - not the
    // section each happens to sit in.
    expect(
      screen.getByRole("button", { name: "Add a key: OpenRouter (embeddings)" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add a key: OpenAI" })).toBeInTheDocument();
  });

  it("offers neither to a caller who may not write to the vault", async () => {
    // `collections:edit` is what opens this dialog; storing the embedding key is
    // `secrets:edit`, and a member holding the first and not the second was shown
    // both forms and refused by `POST /secrets` after pasting a key in (#361).
    state.permissions = [Perm.connectionsManage, Perm.modelsManage];
    await show();
    await embeddingsShown();
    await openParsing();
    await userEvent.click(screen.getByLabelText("Describe images"));
    await userEvent.click(await screen.findByLabelText("Provider"));
    await userEvent.click(screen.getByRole("option", { name: /OpenAI/ }));

    expect(screen.queryByRole("button", { name: "Add a key: OpenRouter (embeddings)" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add a key: OpenAI" })).toBeNull();
    // Two sentences, not silence, one per offer: the inline form says it here,
    // and the model panel says it in its own words because a disabled Add model
    // with nothing beside it explains nothing.
    expect(screen.getAllByText(/permission you do not hold/)).toHaveLength(2);
  });
});

describe("pictures and scans read by a model", () => {
  const VISION: ModelProfile = {
    id: "p-vision",
    label: "Vision",
    provider: "openai",
    model: "gpt-4.1",
    secret_id: "s-1",
    params: {},
    fallback_profile_ids: [],
  };

  it("start on, and say what Create waits for until a model is chosen", async () => {
    // A base that skips them leaves a diagram's labels and a scan's words out of
    // the index; but no profile says it reads images, so the model is asked for.
    state.profiles = [VISION];
    await show({ modelReading: true });
    await embeddingsShown();
    await userEvent.type(screen.getByLabelText("Name"), "Manuals");

    expect(screen.getByRole("switch", { name: "Describe images" })).toBeChecked();
    expect(screen.getByRole("switch", { name: "Read scanned pages (OCR)" })).toBeChecked();
    expect(
      screen.getByText("Choose the model that reads pictures and scans, or turn both off."),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Create" })).toBeDisabled();
  });

  it("send both and the model once one is chosen", async () => {
    state.profiles = [VISION];
    await show({ modelReading: true });
    await embeddingsShown();
    await userEvent.type(screen.getByLabelText("Name"), "Manuals");
    await userEvent.click(await screen.findByText(/^Use a saved model/));
    await userEvent.click(
      within(await screen.findByRole("radiogroup", { name: "Model" })).getByRole("radio", {
        name: /Vision/,
      }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    const body = vi.mocked(apiClient.post).mock.calls[0]?.[1] as Record<string, unknown>;
    expect(body.ingestion_config).toMatchObject({
      ocr: true,
      describe_images: true,
      image_description: { model_profile_id: "p-vision" },
    });
  });

  it("send no configuration once both are turned off", async () => {
    // Off is what the API does with no configuration, so nothing was chosen.
    await show();
    await embeddingsShown();
    await userEvent.type(screen.getByLabelText("Name"), "Text only");

    expect(
      screen.queryByText("Choose the model that reads pictures and scans, or turn both off."),
    ).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    expect(vi.mocked(apiClient.post).mock.calls[0]?.[1]).not.toHaveProperty("ingestion_config");
  });
});

describe("the image-description prompt", () => {
  it("sits outside the parsing details, where a billed model call is seen", async () => {
    // Every picture described, and every scan PyMuPDF reads, is a call billed
    // to the model's key: that choice is on the dialog, not folded away.
    await show();
    await embeddingsShown();

    expect(screen.getByRole("button", { name: "Chunking and parsing details" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    await userEvent.click(screen.getByLabelText("Describe images"));
    expect(await screen.findByRole("button", { name: "Model settings" })).toBeVisible();
  });

  it("is a markdown editor in this dialog too, not a bare textarea", async () => {
    // The regression that matters: the field is easy to swap back, and it is a
    // model prompt several sentences long - the same control the Builder uses
    // for an agent's instructions (#940). `ModelReadingSettings` is shared, so
    // this dialog and the standalone one get it or neither does.
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Describe images"));
    await userEvent.click(await screen.findByRole("button", { name: "Model settings" }));

    const prompt = await screen.findByLabelText("Prompt");
    expect(prompt).toBeVisible();
    expect(screen.queryByRole("button", { name: "Source" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(screen.getByRole("region", { name: "Prompt preview" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Source" }));
    expect(screen.getByLabelText("Prompt")).toBeVisible();
  });

  it("still caps what can be typed at the length the API enforces", async () => {
    // Swapping the control must not drop the bound: a field the server refuses
    // should not let somebody write past it and find out on submit.
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Describe images"));
    await userEvent.click(await screen.findByRole("button", { name: "Model settings" }));

    expect(await screen.findByLabelText("Prompt")).toHaveAttribute(
      "maxlength",
      String(INGESTION_LIMITS.prompt.maxLength),
    );
  });
});

/**
 * A regional endpoint serves a subset of the catalog. OpenRouter's EU one has
 * none of OpenAI's models, so a collection created on the catalog's first model
 * failed every upload with "No endpoints found supporting your data region".
 */
describe("a custom OpenRouter endpoint", () => {
  const EU = "https://eu.openrouter.ai/api/v1";

  it("offers only the models the endpoint serves, and posts one of them", async () => {
    state.endpointModels = {
      provider: "openrouter",
      models: [{ model: "mistralai/mistral-embed-2312", dim: 1024 }],
      source: "live",
    };
    await show();
    await embeddingsShown();
    await userEvent.type(screen.getByLabelText("Endpoint"), EU);
    // The endpoint's answer replaces the catalog, so its one model is preselected.
    await waitFor(() =>
      expect(screen.getByLabelText("Model")).toHaveTextContent("mistralai/mistral-embed-2312"),
    );

    await userEvent.click(screen.getByLabelText("Model"));
    expect(
      await screen.findByRole("option", { name: /mistralai\/mistral-embed-2312/ }),
    ).toBeVisible();
    expect(screen.queryByRole("option", { name: /text-embedding-3-large/ })).toBeNull();
    await userEvent.keyboard("{Escape}");

    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(await screen.findByRole("option", { name: /OpenRouter prod/ }));
    await userEvent.type(screen.getByLabelText("Name"), "Regional");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    const body = vi.mocked(apiClient.post).mock.calls.at(-1)?.[1] as Record<string, unknown>;
    expect(body.embedding_model).toBe("mistralai/mistral-embed-2312");
    expect(body.embedding_base_url).toBe(EU);
    expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith(
      `/rag/embedding-models/openrouter?base_url=${encodeURIComponent(EU)}`,
    );
  });

  it("says when the endpoint serves none of the models on offer", async () => {
    state.endpointModels = { provider: "openrouter", models: [], source: "live" };
    await show();
    await embeddingsShown();
    await userEvent.type(screen.getByLabelText("Endpoint"), EU);

    expect(
      await screen.findByText(/This endpoint serves none of the embedding models/),
    ).toBeInTheDocument();
  });

  it("says the list is unconfirmed when the endpoint could not be asked", async () => {
    state.endpointModels = {
      provider: "openrouter",
      models: EMBEDDING_MODELS.providers[0]!.models,
      source: "curated",
    };
    await show();
    await embeddingsShown();
    await userEvent.type(screen.getByLabelText("Endpoint"), EU);

    expect(
      await screen.findByText(/This endpoint could not be asked which models it serves/),
    ).toBeInTheDocument();
  });

  it("does not ask an endpoint for a caller who may not set one", async () => {
    state.permissions = [Perm.secretsEdit];
    await show();
    await embeddingsShown();

    expect(screen.queryByLabelText("Endpoint")).toBeNull();
    expect(
      vi
        .mocked(apiClient.get)
        .mock.calls.some(([path]) => String(path).startsWith("/rag/embedding-models/")),
    ).toBe(false);
  });

  it("puts a refusal about the model under the model picker", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(400, "This endpoint does not serve the embedding model", {
        error: {
          code: "BAD_REQUEST",
          message: "This endpoint does not serve the embedding model",
          details: {
            fields: [
              {
                field: "embedding_model",
                message:
                  "This endpoint does not serve the embedding model 'text-embedding-3-large'.",
              },
            ],
          },
        },
      }),
    );
    await show();
    await embeddingsShown();
    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(await screen.findByRole("option", { name: /OpenRouter prod/ }));
    await userEvent.type(screen.getByLabelText("Name"), "Regional");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(
      await screen.findByText(
        "This endpoint does not serve the embedding model 'text-embedding-3-large'.",
      ),
    ).toBeInTheDocument();
  });
});

/**
 * A custom OpenAI-compatible endpoint serves whatever model it names, so nothing
 * here can be trusted until the exact endpoint and model have been tested.
 */
describe("a custom OpenAI-compatible provider", () => {
  const PASSED = {
    passed: true,
    outcome: "passed",
    dim: 1024,
    calls: 1,
    knowledge_bases: [],
    probe_token: "tok",
    expires_at: "2026-11-25T12:10:00Z",
  };

  async function chooseCustom() {
    await show();
    await embeddingsShown();
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    await userEvent.click(
      await screen.findByRole("option", { name: /Custom \(OpenAI-compatible\)/ }),
    );
  }

  async function fillTheForm() {
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await userEvent.click(screen.getByLabelText("Server"));
    await userEvent.click(await screen.findByRole("option", { name: /Corp gateway/ }));
    await userEvent.type(screen.getByLabelText("Model"), "corp-embed");
  }

  it("offers Custom (OpenAI-compatible) last with a free-text model", async () => {
    await show();
    await embeddingsShown();
    await userEvent.click(await screen.findByLabelText("Embedding provider"));
    const options = await screen.findAllByRole("option");
    expect(options.at(-1)).toHaveTextContent("Custom (OpenAI-compatible)");
    await userEvent.click(options.at(-1)!);

    expect(screen.getByLabelText("Model").tagName).toBe("INPUT");
    expect(screen.queryByLabelText("Key")).toBeNull();
    await userEvent.click(screen.getByLabelText("Server"));
    expect(await screen.findByRole("option", { name: /Corp gateway/ })).toBeVisible();
    expect(screen.queryByRole("option", { name: /GPU box/ })).toBeNull();
  });

  it("registers a gateway inline without letting the kind or style change", async () => {
    await chooseCustom();
    await userEvent.click(screen.getByRole("button", { name: "Add server" }));

    const dialogs = screen.getAllByRole("dialog");
    const inline = dialogs[dialogs.length - 1]!;
    expect(inline.querySelector("#service-connection-kind")).toBeDisabled();
    expect(inline.querySelector("#service-connection-style")).toBeDisabled();
  });

  it("creates a custom knowledge base only after a passing test, with its token", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce(PASSED);
    await chooseCustom();
    await fillTheForm();
    expect(screen.getByRole("button", { name: "Create" })).toBeDisabled();
    expect(screen.getByText(/Up to 1 embedding call.*keyed calls count toward/)).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Test" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Create" })).toBeEnabled());
    expect(apiClient.post).toHaveBeenCalledWith("/kb/embedding-probe", {
      embedding_endpoint_id: "conn-1",
      embedding_model: "corp-embed",
      scope: "org",
    });

    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledTimes(2));
    expect(vi.mocked(apiClient.post).mock.calls[1]?.[0]).toBe("/kb");
    expect(vi.mocked(apiClient.post).mock.calls[1]?.[1]).toEqual(
      expect.objectContaining({
        embedding_provider: "openai_compatible",
        embedding_endpoint_id: "conn-1",
        embedding_model: "corp-embed",
        probe_token: "tok",
      }),
    );
  });

  it("shows the measured width from the test", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce(PASSED);
    await chooseCustom();
    await fillTheForm();
    await userEvent.click(screen.getByRole("button", { name: "Test" }));

    expect(await screen.findByText("Measured width: 1,024 dimensions")).toBeVisible();
  });

  it("blocks Create again when the model text changes after the test", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce(PASSED);
    await chooseCustom();
    await fillTheForm();
    await userEvent.click(screen.getByRole("button", { name: "Test" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Create" })).toBeEnabled());

    await userEvent.type(screen.getByLabelText("Model"), "-v2");

    expect(screen.getByRole("button", { name: "Create" })).toBeDisabled();
  });
});

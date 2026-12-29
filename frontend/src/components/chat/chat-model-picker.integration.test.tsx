import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ChatModelPicker } from "./chat-model-picker";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { Perm } from "@/types/permissions";
import type { Permission } from "@/types/permissions";

/**
 * Who is offered the chat's model picker at all, against a mocked backend.
 *
 * `chat-model-picker.test.tsx` covers what the control does with the hooks
 * stubbed out; this covers the one thing a stubbed hook cannot answer - whether
 * the permission the API enforces is the permission this component reads. The
 * form creates an organization-wide model profile, which is `models:manage`,
 * and opening a conversation is not (#419).
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

/** A model somebody with `models:manage` already registered for the org. */
const PROFILE = {
  id: "p-1",
  label: "Team gpt-5",
  provider: "openai",
  model: "gpt-5",
  secret_id: "s-openai",
  params: {},
  fallback_profile_ids: [],
};

const PURPOSES = {
  items: [
    {
      id: "openai",
      label: "OpenAI",
      category: "model_provider",
      kind: "api_key",
      help_url: null,
      description: "",
    },
  ],
  total: 1,
};

const SECRETS = {
  items: [
    {
      id: "s-openai",
      name: "OpenAI",
      description: null,
      kind: "api_key",
      hint: "1234",
      purpose: "openai",
    },
    {
      id: "s-research",
      name: "Research account",
      description: null,
      kind: "api_key",
      hint: "5678",
      purpose: "openai",
    },
  ],
  total: 1,
};

/** The backend this picker reads, answering as it does for a member of one org. */
function serve(permissions: Permission[]) {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    // A list shape here is not "no permissions", it is a `TypeError` inside
    // `usePermissions`.
    if (path === "/me/permissions")
      return {
        organization_id: "org-1",
        role: "operator",
        is_app_admin: false,
        permissions: permissions.map((permission) => ({ permission, scope: "all" })),
      };
    // Readable on `agents:view`, so it is populated for both callers below.
    if (path === "/providers/model-profiles") return { items: [PROFILE], total: 1 };
    if (path === "/providers/catalog") return { items: [], total: 0 };
    if (path.startsWith("/providers/openai/models")) return { items: [], total: 0, source: "live" };
    if (path === "/secrets") return SECRETS;
    if (path === "/secrets/kinds") return { items: [], total: 0 };
    if (path === "/secrets/purposes") return PURPOSES;
    throw new Error(`unexpected GET ${path}`);
  });
}

async function mount(permissions: Permission[], onChange = vi.fn()) {
  serve(permissions);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <ChatModelPicker
        value={null}
        agentModel={{
          profile_id: "ap",
          provider: "anthropic",
          model: "claude-sonnet-4-5",
          label: "Claude Sonnet",
        }}
        onChange={onChange}
      />
    </QueryClientProvider>,
  );
  // Waited for, not assumed: `can()` answers false until the permission set
  // lands, so a form asserted absent before then is absent for the wrong reason
  // and the test would pass with the gate deleted.
  await waitFor(() =>
    expect(client.getQueryData(qk.organizations.permissions("current"))).toBeDefined(),
  );
  return onChange;
}

const submit = () => screen.queryByRole("button", { name: "Run on this model" });

beforeEach(() => {
  vi.clearAllMocks();
});

describe("who may move this conversation onto another model", () => {
  it("refreshes the legacy form catalog using the selected provider and Vault key", async () => {
    await mount([Perm.agentsView, Perm.modelsManage, Perm.secretsView]);
    await userEvent.click(screen.getByRole("button", { name: "Change model" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Provider" }));
    await userEvent.click(screen.getByRole("option", { name: /OpenAI/ }));
    await userEvent.click(await screen.findByRole("combobox", { name: "Key" }));
    await userEvent.click(screen.getByRole("option", { name: /Research account/ }));
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(await screen.findByRole("button", { name: "Refresh models" }));
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith(
        "/providers/openai/models?secret_id=s-research&refresh=true",
      ),
    );
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("reports a failed legacy refresh and retries without changing the chosen model", async () => {
    const onChange = await mount([Perm.agentsView, Perm.modelsManage, Perm.secretsView]);
    await userEvent.click(screen.getByRole("button", { name: "Change model" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Provider" }));
    await userEvent.click(screen.getByRole("option", { name: /OpenAI/ }));
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "gpt-5");
    await userEvent.click(screen.getByText("not in the list"));
    const get = vi.mocked(apiClient.get).getMockImplementation();
    if (!get) throw new Error("Expected provider fixture");
    let failed = true;
    vi.mocked(apiClient.get).mockImplementation(async (path) => {
      if (path.includes("refresh=true") && failed) throw new Error("provider offline");
      return get(path);
    });
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("button", { name: "Refresh models" }));
    // The model list is a modal popover: the rest of the form, the failure
    // included, is hidden from assistive technology until the list closes.
    await userEvent.keyboard("{Escape}");
    expect(await screen.findByRole("alert")).toHaveTextContent("catalog could not be refreshed");
    expect(screen.getByLabelText("Model")).toHaveTextContent("gpt-5");
    expect(onChange).not.toHaveBeenCalled();
    failed = false;
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("button", { name: "Refresh models" }));
    await waitFor(() =>
      expect(screen.queryByRole("alert", { hidden: true })).not.toBeInTheDocument(),
    );
    expect(screen.getByLabelText("Model")).toHaveTextContent("gpt-5");
  });

  it("offers the whole form to a caller holding models:manage", async () => {
    await mount([Perm.agentsView, Perm.modelsManage]);
    await userEvent.click(screen.getByRole("button", { name: "Change model" }));

    expect(screen.getByRole("combobox", { name: "Provider" })).toBeInTheDocument();
    expect(screen.getByLabelText("Model")).toBeInTheDocument();
    expect(submit()).toBeInTheDocument();
    expect(screen.queryByText(/can manage this organization’s models/)).toBeNull();
  });

  it("offers none of the fields without, but still says what it runs on", async () => {
    // An operator: they may run this agent, which is what opens the popover, and
    // may not define a model for the organization, which is what the form does.
    await mount([Perm.agentsView, Perm.agentsRun]);

    expect(screen.queryByRole("combobox", { name: "Provider" })).toBeNull();
    expect(screen.queryByLabelText("Model")).toBeNull();
    expect(submit()).toBeNull();
    expect(screen.getByText(/can manage this organization’s models/)).toBeInTheDocument();
    // Reading which model the conversation runs on is agents:view, not the
    // permission being refused - so the model is shown even here.
    expect(screen.getByText("Claude Sonnet")).toBeInTheDocument();
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("still reuses a model somebody else registered, and writes nothing to do it", async () => {
    // The gate covers the form rather than the submit, so this path is only
    // reachable by a caller who holds the permission. It is asserted because the
    // gate must not have turned a read into a write: a provider and model that
    // match an existing profile select it, and `POST /providers/model-profiles`
    // is never sent.
    const onChange = await mount([Perm.agentsView, Perm.modelsManage]);
    await userEvent.click(screen.getByRole("button", { name: "Change model" }));

    await userEvent.click(screen.getByRole("combobox", { name: "Provider" }));
    await userEvent.click(screen.getByRole("option", { name: /OpenAI/ }));
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "gpt-5");
    await userEvent.click(screen.getByText("not in the list"));
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));

    expect(onChange).toHaveBeenCalledWith("p-1");
    expect(apiClient.post).not.toHaveBeenCalled();
  });
});

it("opens the requested setup catalog without choosing or creating a model", async () => {
  serve([Perm.modelsManage]);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const changed = vi.fn();
  render(
    <QueryClientProvider client={client}>
      <ChatModelPicker
        presentation="library"
        defaultProviderId="openai"
        value={null}
        agentModel={null}
        onChange={changed}
      />
    </QueryClientProvider>,
  );
  const provider = await screen.findByRole("button", { name: "OpenAI" });
  expect(provider).toHaveAttribute("aria-pressed", "true");
  await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/providers/openai/models"));
  expect(changed).not.toHaveBeenCalled();
  expect(apiClient.post).not.toHaveBeenCalled();
});

describe("a Stav.ai model keeps the conversation's region (#3526)", () => {
  /** The agent runs on an EEA only Stav.ai profile. */
  const STAV_PROFILE = {
    id: "p-stav",
    label: "Stav · deepseek",
    provider: "stav",
    model: "deepseek-ai/deepseek-v4-flash-0731",
    secret_id: "s-stav",
    region: "eea",
    api: "chat",
    params: {},
    fallback_profile_ids: [],
  };

  function serveStav({
    baseUrl,
    secretId = "s-stav",
    showKey = true,
    manage = true,
  }: { baseUrl?: string; secretId?: string; showKey?: boolean; manage?: boolean } = {}) {
    const permissions: Permission[] = [Perm.agentsView, Perm.secretsView];
    if (manage) permissions.push(Perm.modelsManage);
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path === "/me/permissions")
        return {
          organization_id: "org-1",
          role: "operator",
          is_app_admin: false,
          permissions: permissions.map((permission) => ({ permission, scope: "all" })),
        };
      if (path === "/providers/model-profiles")
        return { items: [{ ...STAV_PROFILE, base_url: baseUrl, secret_id: secretId }], total: 1 };
      if (path === "/providers/catalog")
        return {
          items: [
            {
              id: "stav",
              name: "Stav.ai",
              supports_base_url: true,
              requires_base_url: false,
              apis: ["chat", "responses"],
              native_api: "chat",
              regions: ["eu", "eea", "global"],
              api_from_model: true,
            },
          ],
          total: 1,
        };
      if (path.startsWith("/providers/stav/models"))
        return {
          items: [{ id: "mistralai/mistral-small-4", name: "Mistral Small 4" }],
          total: 1,
          source: "live",
        };
      if (path === "/secrets" && !showKey) return { items: [], total: 0 };
      if (path === "/secrets")
        return {
          items: [
            {
              id: "s-stav",
              name: "Stav",
              description: null,
              kind: "api_key",
              hint: "1234",
              purpose: "stav",
            },
          ],
          total: 1,
        };
      if (path === "/secrets/kinds") return { items: [], total: 0 };
      if (path === "/secrets/purposes")
        return {
          items: [
            {
              id: "stav",
              label: "Stav.ai",
              category: "model_provider",
              kind: "api_key",
              help_url: null,
              description: "",
            },
          ],
          total: 1,
        };
      throw new Error(`unexpected GET ${path}`);
    });
  }

  function mountStav(value: string) {
    const onChange = vi.fn();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ChatModelPicker value={value} agentModel={null} onChange={onChange} />
      </QueryClientProvider>,
    );
    return onChange;
  }

  it("lists models and reuses a profile whose key is not shared with the builder", async () => {
    serveStav({ showKey: false });
    const onChange = mountStav(STAV_PROFILE.id);
    await userEvent.click(await screen.findByRole("button", { name: "Change model" }));
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/providers/stav/models?region=eea"),
    );
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));
    expect(onChange).toHaveBeenCalledWith(STAV_PROFILE.id);
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("lists the chosen gateway after the chat's saved profile was deleted", async () => {
    serveStav();
    mountStav("deleted-profile");
    await userEvent.click(await screen.findByRole("button", { name: "Change model" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Provider" }));
    await userEvent.click(await screen.findByRole("option", { name: /Stav.ai/ }));
    await userEvent.click(screen.getByLabelText("Model"));
    expect(await screen.findByRole("option", { name: /Mistral Small 4/ })).toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledWith("/providers/stav/models?region=eu&secret_id=s-stav");
  });

  it("shows the model without listing a custom endpoint for a non-manager", async () => {
    serveStav({ baseUrl: "https://regional.example/v1", manage: false });
    mountStav(STAV_PROFILE.id);
    expect(await screen.findByText(STAV_PROFILE.label)).toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledWith("/secrets");
    expect(apiClient.get).not.toHaveBeenCalledWith(
      expect.stringContaining("/providers/stav/models"),
    );
  });

  it.each([
    ["https://regional.example/v1", "s-stav"],
    ["https://regional.example/v1", "missing"],
    [undefined, "missing"],
  ] as const)(
    "keeps the listing on the profile's endpoint and key (%s, %s)",
    async (baseUrl, secretId) => {
      serveStav({ baseUrl, secretId });
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={client}>
          <ChatModelPicker
            value={null}
            agentModel={{ ...STAV_PROFILE, profile_id: STAV_PROFILE.id }}
            onChange={vi.fn()}
          />
        </QueryClientProvider>,
      );
      await userEvent.click(await screen.findByRole("button", { name: "Change model" }));
      await screen.findByLabelText("Model");
      const listings = () =>
        vi
          .mocked(apiClient.get)
          .mock.calls.filter(([url]) => url.startsWith("/providers/stav/models"));
      if (secretId === "missing") {
        expect(listings()).toEqual([]);
        const key = await screen.findByRole("combobox", { name: "Key" });
        expect(key).toHaveTextContent("Choose a key");
        await userEvent.click(key);
        await userEvent.click(await screen.findByRole("option", { name: /Stav/ }));
        expect(apiClient.post).not.toHaveBeenCalled();
      }
      const endpoint = baseUrl ? `&base_url=${encodeURIComponent(baseUrl)}` : "";
      await waitFor(() =>
        expect(listings()).toEqual([
          [`/providers/stav/models?region=eea${endpoint}&secret_id=s-stav`],
        ]),
      );
    },
  );

  it("lists and creates in the current profile's region", async () => {
    serveStav();
    vi.mocked(apiClient.post).mockResolvedValue({
      ...STAV_PROFILE,
      id: "p-new",
      model: "mistralai/mistral-small-4",
      chat_capable: true,
    });
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={client}>
        <ChatModelPicker
          value={null}
          agentModel={{
            profile_id: "p-stav",
            provider: "stav",
            model: STAV_PROFILE.model,
            label: STAV_PROFILE.label,
          }}
          onChange={vi.fn()}
        />
      </QueryClientProvider>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Change model" }));

    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith(
        "/providers/stav/models?region=eea&secret_id=s-stav",
      ),
    );

    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(await screen.findByRole("option", { name: /Mistral Small 4/ }));
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/providers/model-profiles",
        expect.objectContaining({ provider: "stav", region: "eea" }),
      ),
    );
  });
});

import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ChatModelPicker } from "./chat-model-picker";
import type { ProviderModel, ProfilesStatus } from "@/hooks/use-model-providers";
import { Perm } from "@/types/permissions";
import type { Permission } from "@/types/permissions";
import type { SecretPurpose } from "@/types/secrets";
import type { ProviderInfo, ModelProfile } from "@/types/providers";
import { providerMarkIn } from "@/test-utils/brand-marks";

const providerCatalog: ProviderInfo[] = [];
const personalAccounts: import("@/lib/subscription-accounts-api").SubscriptionAccount[] = [];
vi.mock("@/hooks/use-subscription-accounts", async () => ({
  ...(await vi.importActual<typeof import("@/hooks/use-subscription-accounts")>(
    "@/hooks/use-subscription-accounts",
  )),
  useSubscriptionAccounts: () => ({ accounts: { data: { items: personalAccounts } } }),
}));
const secretRead = { isLoading: false, listError: null as Error | null };
const listedProfiles = vi.fn<() => ModelProfile[]>(() => []);
const listedSecrets = vi.fn<() => { id: string; purpose: string; name?: string }[]>(() => []);
const listedModels = vi.fn<() => ProviderModel[]>(() => []);
const refusedModels = vi.fn<() => string[]>(() => []);
const loadingModels = vi.fn(() => false);
const modelCatalog = vi.fn<(provider: string, endpoint?: string, key?: string) => void>();
const mutateAsync = vi.fn();
const refetchProfiles = vi.fn();
const refetchSecrets = vi.fn();
const profileRead: { isLoading: boolean; profilesStatus: ProfilesStatus } = {
  isLoading: false,
  profilesStatus: "loaded",
};
/**
 * Two permissions, and this picker needs both. Choosing a model creates an
 * organization-wide profile (`models:manage`), which is the gate on the form
 * itself; the key it runs on is a vault write (`secrets:create`), which is the gate
 * inside `InlineSecret`. Everything below describes the form, so it holds both.
 * `chat-model-picker.integration.test.tsx` covers the outer gate against the real
 * hook.
 */
const held: { permissions: Permission[] } = { permissions: [] };

vi.mock("@/hooks", () => ({
  useModelProviders: () => ({
    profiles: listedProfiles(),
    catalog: providerCatalog,
    ...profileRead,
    refetchProfiles,
    createProfile: { mutateAsync, isPending: false },
  }),
  usePermissions: () => ({
    can: (permission: Permission) => held.permissions.includes(permission),
  }),
  useProviderModels: (provider: string, endpoint?: string, key?: string) => {
    modelCatalog(provider, endpoint, key);
    return {
      models: listedModels(),
      refused: refusedModels(),
      source: "curated",
      isLoading: loadingModels(),
      canRefresh: provider !== "",
      refetch: vi.fn(),
    };
  },
  useSecretPurposes: () => ({ purposes: PURPOSES, isLoading: false }),
  useSecrets: () => ({
    secrets: listedSecrets(),
    ...secretRead,
    refetch: refetchSecrets,
    create: { mutate: vi.fn(), isPending: false },
  }),
}));

// The real one signs in with ChatGPT through the vault. What is asserted here is
// only that the picker renders it in place of a key field.
vi.mock("@/components/vault/chatgpt-sign-in", () => ({
  InlineChatGPTSignIn: () => <p>ChatGPT sign-in form</p>,
}));

vi.mock("@/components/agents/add-model", async () => {
  const actual = await vi.importActual<typeof import("@/components/agents/add-model")>(
    "@/components/agents/add-model",
  );
  return {
    ...actual,
    AddModel: ({ fixedProviderId }: { fixedProviderId?: string }) => (
      <div data-testid="connection-form">{fixedProviderId}</div>
    ),
  };
});

vi.mock("@/components/agents/subscription-model-form", () => ({
  SubscriptionModelForm: ({
    provider,
    initialModel,
    onCreated,
    libraryPane: LibraryPane,
  }: {
    provider: string;
    initialModel?: string;
    onCreated: (profile: ModelProfile) => void;
    libraryPane: import("react").ComponentType<import("./chat-model-library").ChatModelPaneProps>;
  }) => {
    const paneProps: import("./chat-model-library").ChatModelPaneProps = {
      providerId: "subscription_accounts",
      model: initialModel ?? "",
      models: [],
      profiles: listedProfiles().filter((entry) =>
        personalAccounts.some(
          (account) => account.model_prefix && entry.model.startsWith(account.model_prefix + "/"),
        ),
      ),
      loading: false,
      applying: false,
      disabled: false,
      onModelChange: (model) => {
        const found = listedProfiles().find((entry) => entry.model === model);
        if (found) onCreated(found);
      },
      credentialForm: null,
      failure: null,
      configurationForm: initialModel ? undefined : (
        <div data-testid="connection-form">{`subscription:${provider}`}</div>
      ),
    };
    return <LibraryPane {...paneProps} />;
  },
}));

const purpose = (
  id: string,
  label: string,
  category: SecretPurpose["category"],
): SecretPurpose => ({
  id,
  label,
  category,
  kind: "api_key",
  help_url: null,
  description: "",
  icon: "",
});

const PURPOSES: SecretPurpose[] = [
  purpose("openai", "OpenAI", "model_provider"),
  purpose("openrouter", "OpenRouter", "model_provider"),
  purpose("tavily", "Tavily", "search"),
];

const profile = (id: string, provider: string, model: string): ModelProfile => ({
  id,
  label: `Team ${model}`,
  provider,
  model,
  secret_id: "s1",
  params: {},
  fallback_profile_ids: [],
});

function renderExpandedPicker(...args: Parameters<typeof render>) {
  const view = render(...args);
  const toggle = screen.queryByRole("button", { name: "Change model" });
  if (toggle) fireEvent.click(toggle);
  return view;
}

async function pickProvider(label: string) {
  await userEvent.click(screen.getByRole("combobox", { name: "Provider" }));
  await userEvent.click(screen.getByRole("option", { name: new RegExp(label) }));
}

/** An id the provider's catalog does not list, through the Builder's own picker. */
async function typeModel(id: string) {
  await userEvent.click(screen.getByLabelText("Model"));
  await userEvent.type(screen.getByPlaceholderText("Search models…"), id);
  await userEvent.click(screen.getByText("not in the list"));
}

beforeEach(() => {
  providerCatalog.length = 0;
  personalAccounts.length = 0;
  secretRead.isLoading = false;
  secretRead.listError = null;
  profileRead.isLoading = false;
  profileRead.profilesStatus = "loaded";
  refetchProfiles.mockReset();
  vi.clearAllMocks();
  listedProfiles.mockReturnValue([]);
  listedSecrets.mockReturnValue([]);
  listedModels.mockReturnValue([]);
  refusedModels.mockReturnValue([]);
  loadingModels.mockReturnValue(false);
  held.permissions = [Perm.modelsManage, Perm.secretsEdit, Perm.secretsCreate];
});

describe("the chat's two-step model picker", () => {
  it.each(["loading", "failed"])(
    "waits for a successful credential read before selecting a saved model (%s)",
    async (state) => {
      secretRead.isLoading = state === "loading";
      secretRead.listError = state === "failed" ? new Error("offline") : null;
      listedProfiles.mockReturnValue([profile("saved", "openai", "gpt-5")]);
      const onChange = vi.fn();
      const props = { value: null, agentModel: null, onChange };
      const { rerender } = renderExpandedPicker(<ChatModelPicker {...props} />);
      await pickProvider("OpenAI");
      await typeModel("gpt-5");
      const apply = screen.getByRole("button", { name: "Run on this model" });
      expect(apply).toBeDisabled();
      await userEvent.click(apply);
      expect(onChange).not.toHaveBeenCalled();
      expect(mutateAsync).not.toHaveBeenCalled();
      if (state === "failed") {
        expect(screen.getByRole("alert")).toHaveTextContent("Model settings could not be read");
        await userEvent.click(screen.getByRole("button", { name: "Retry" }));
        expect(refetchProfiles).toHaveBeenCalledOnce();
        expect(refetchSecrets).toHaveBeenCalledOnce();
      }

      secretRead.isLoading = false;
      secretRead.listError = null;
      listedSecrets.mockReturnValue([{ id: "s1", purpose: "openai" }]);
      rerender(<ChatModelPicker {...props} />);
      await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));
      expect(onChange).toHaveBeenCalledWith("saved");
    },
  );

  it("offers only model providers in step one, not every vault purpose", async () => {
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />);

    await userEvent.click(screen.getByRole("combobox", { name: "Provider" }));

    expect(screen.getByRole("option", { name: /OpenAI/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /OpenRouter/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Tavily/ })).not.toBeInTheDocument();
  });

  it("draws every provider's brand mark, and carries the chosen one's into the trigger", async () => {
    // The same row the Builder draws. Radix mirrors the selected item's text
    // into the trigger, which is what makes the second half free.
    listedSecrets.mockReturnValue([{ id: "s1", purpose: "openai" }]);
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />);

    await pickProvider("OpenRouter");

    const trigger = screen.getByRole("combobox", { name: "Provider" });
    expect(providerMarkIn(trigger)).toBe("openrouter");
    // The tick means "this provider already has a key". Mirrored into the
    // trigger it would read as "selected", so it is not part of the row.
    expect(trigger.querySelector(".lucide-check")).toBeNull();
  });

  it("prefills the agent's provider and model without creating an override", async () => {
    const onChange = vi.fn();
    renderExpandedPicker(
      <ChatModelPicker
        value={null}
        agentModel={{
          profile_id: "agent-profile",
          label: "OpenRouter · demo/model",
          provider: "openrouter",
          model: "demo/model",
        }}
        onChange={onChange}
      />,
    );
    expect(screen.getByRole("combobox", { name: "Provider" })).toHaveTextContent("OpenRouter");
    expect(screen.getByLabelText("Model")).toHaveTextContent("demo/model");
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));
    expect(onChange).toHaveBeenCalledWith(null);
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it("prefills a conversation override that arrives after the panel mounts", () => {
    const props = { value: "selected", agentModel: null, onChange: vi.fn() };
    const { rerender } = renderExpandedPicker(<ChatModelPicker {...props} />);
    listedProfiles.mockReturnValue([profile("selected", "openai", "gpt-demo")]);
    rerender(<ChatModelPicker {...props} />);
    expect(screen.getByRole("combobox", { name: "Provider" })).toHaveTextContent("OpenAI");
    expect(screen.getByLabelText("Model")).toHaveTextContent("gpt-demo");
  });

  it("keeps a manually selected provider when the agent model arrives late", async () => {
    const { rerender } = renderExpandedPicker(
      <ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />,
    );
    await pickProvider("OpenAI");
    rerender(
      <ChatModelPicker
        value={null}
        agentModel={{
          profile_id: "agent-profile",
          label: "Agent",
          provider: "openrouter",
          model: "demo/model",
        }}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole("combobox", { name: "Provider" })).toHaveTextContent("OpenAI");
    expect(screen.getByLabelText("Model")).not.toHaveTextContent("demo/model");
  });

  it("keeps the model field closed until a provider is chosen", () => {
    // Step two depends on step one: a model id means nothing without knowing
    // whose catalog it names.
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />);

    expect(screen.getByLabelText("Model")).toBeDisabled();
  });

  it("reuses the organization's existing profile for the same provider and model", async () => {
    // The backend runs a model profile; minting a duplicate row per
    // conversation would fill the vault with copies of one fact.
    listedProfiles.mockReturnValue([profile("p1", "openai", "gpt-5")]);
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);

    await pickProvider("OpenAI");
    await typeModel("gpt-5");
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));

    expect(onChange).toHaveBeenCalledWith("p1");
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it("will not run the conversation on a saved model whose key was deleted", async () => {
    // A second profile under the same name is refused, and reusing this one
    // fails on the first turn - the answer is a key for it (#2478).
    listedProfiles.mockReturnValue([
      { ...profile("p1", "openai", "gpt-5"), secret_id: null, missing_key: true },
    ]);
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);

    await pickProvider("OpenAI");
    await typeModel("gpt-5");
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));

    expect(screen.getByText(/gpt-5 is saved without a key/)).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it("waits for provider metadata before reusing an unknown native profile", async () => {
    listedProfiles.mockReturnValue([profile("saved", "openrouter", "acme/painter")]);
    loadingModels.mockReturnValue(true);
    const onChange = vi.fn();
    const { rerender } = renderExpandedPicker(
      <ChatModelPicker value={null} agentModel={null} onChange={onChange} />,
    );
    await pickProvider("OpenRouter");
    await typeModel("acme/painter");
    expect(screen.getByRole("button", { name: "Run on this model" })).toBeDisabled();
    loadingModels.mockReturnValue(false);
    refusedModels.mockReturnValue(["acme/painter"]);
    rerender(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByText(/acme\/painter is not a chat model/)).toBeInTheDocument();
  });

  it("does not wait for vendor metadata for an existing custom endpoint", async () => {
    listedProfiles.mockReturnValue([
      { ...profile("local", "openai", "whisper-1"), base_url: "http://local/v1" },
    ]);
    loadingModels.mockReturnValue(true);
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);
    await pickProvider("OpenAI");
    await typeModel("whisper-1");
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));
    expect(onChange).toHaveBeenCalledWith("local");
  });

  it.each([true, false])(
    "reuses only a custom duplicate while provider metadata is pending: native first %s",
    async (nativeFirst) => {
      const native = profile("native", "openrouter", "acme/painter");
      const custom = {
        ...profile("custom", "openrouter", "acme/painter"),
        base_url: "http://local/v1",
      };
      listedProfiles.mockReturnValue(nativeFirst ? [native, custom] : [custom, native]);
      loadingModels.mockReturnValue(true);
      const onChange = vi.fn();
      renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);
      await pickProvider("OpenRouter");
      await typeModel("acme/painter");
      await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));
      expect(onChange).toHaveBeenCalledWith("custom");
      expect(mutateAsync).not.toHaveBeenCalled();
    },
  );

  it("will not run the conversation on a speech model the organization keeps", async () => {
    // The profile exists for text to speech; reusing it would point the chat at a
    // model that cannot answer, and minting another collides on its label (#2487).
    listedProfiles.mockReturnValue([
      { ...profile("tts", "openai", "gpt-4o-mini-tts"), chat_capable: false },
    ]);
    listedSecrets.mockReturnValue([{ id: "s1", purpose: "openai" }]);
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);

    await pickProvider("OpenAI");
    await typeModel("gpt-4o-mini-tts");
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));

    expect(
      screen.getByText(
        "gpt-4o-mini-tts is not a chat model, so this conversation cannot run on it. Choose another model.",
      ),
    ).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it("refuses a saved profile the listing marks after the profiles loaded", async () => {
    // The profiles can arrive before the provider listing, and a profile the
    // server marked then reads as unknown; the listing that follows decides.
    listedProfiles.mockReturnValue([profile("painter", "openrouter", "acme/painter")]);
    refusedModels.mockReturnValue(["acme/painter"]);
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);

    await pickProvider("OpenRouter");
    await typeModel("acme/painter");
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));

    expect(
      screen.getByText(
        "acme/painter is not a chat model, so this conversation cannot run on it. Choose another model.",
      ),
    ).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("reuses a saved profile on a custom endpoint whatever the vendor listing says", async () => {
    // The listing is the provider's own API; somebody's own server is not it.
    listedProfiles.mockReturnValue([
      { ...profile("local", "openai", "whisper-1"), base_url: "http://vllm:8000/v1" },
    ]);
    refusedModels.mockReturnValue(["whisper-1"]);
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);

    await pickProvider("OpenAI");
    await typeModel("whisper-1");
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));

    expect(onChange).toHaveBeenCalledWith("local");
  });

  it.each([false, true])(
    "prefers a compatible duplicate regardless of label order: %s",
    async (localFirst) => {
      const publicProfile = { ...profile("public", "openai", "whisper-1"), chat_capable: false };
      const local = { ...profile("local", "openai", "whisper-1"), base_url: "http://vllm:8000/v1" };
      listedProfiles.mockReturnValue(localFirst ? [local, publicProfile] : [publicProfile, local]);
      refusedModels.mockReturnValue(["whisper-1"]);
      const onChange = vi.fn();
      renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);
      await pickProvider("OpenAI");
      await typeModel("whisper-1");
      await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));
      expect(onChange).toHaveBeenCalledWith("local");
      expect(mutateAsync).not.toHaveBeenCalled();
    },
  );

  it("refuses a speech model the listing names before creating a profile for it", async () => {
    refusedModels.mockReturnValue(["gpt-4o-mini-tts"]);
    listedSecrets.mockReturnValue([{ id: "s1", purpose: "openai" }]);
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);

    await pickProvider("OpenAI");
    await typeModel("gpt-4o-mini-tts");
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));

    expect(
      screen.getByText(
        "gpt-4o-mini-tts is not a chat model, so this conversation cannot run on it. Choose another model.",
      ),
    ).toBeInTheDocument();
    expect(mutateAsync).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("will not run the conversation on a speech model it has just added either", async () => {
    // The suggestions leave it out, but the field is free text: the server
    // classifies the profile it creates, and that answer is checked too.
    listedSecrets.mockReturnValue([{ id: "s1", purpose: "openai" }]);
    mutateAsync.mockResolvedValue({
      ...profile("tts", "openai", "gpt-4o-mini-tts"),
      chat_capable: false,
    });
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);

    await pickProvider("OpenAI");
    await typeModel("gpt-4o-mini-tts");
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));

    expect(
      await screen.findByText(
        "gpt-4o-mini-tts is not a chat model, so this conversation cannot run on it. Choose another model.",
      ),
    ).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("creates a profile on the provider's vault key for a new model id", async () => {
    listedSecrets.mockReturnValue([{ id: "s-openai", purpose: "openai" }]);
    mutateAsync.mockResolvedValue(profile("p-new", "openai", "gpt-6"));
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);

    await pickProvider("OpenAI");
    await typeModel("gpt-6");
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));

    expect(mutateAsync).toHaveBeenCalledWith({
      label: "OpenAI · gpt-6",
      provider: "openai",
      model: "gpt-6",
      secret_id: "s-openai",
    });
    expect(onChange).toHaveBeenCalledWith("p-new");
  });

  it("refuses a provider with no key in the vault, and says where to add one", async () => {
    // A model with no key is a model that cannot answer; the refusal belongs
    // here, not after the first message fails.
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={onChange} />);

    await pickProvider("OpenAI");
    await typeModel("gpt-6");
    await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));

    expect(screen.getByText(/No OpenAI key in the vault yet/)).toBeInTheDocument();
    expect(mutateAsync).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("offers to add the missing key here rather than on another page", async () => {
    // A picker that can only offer what is already stored, and answers "add one in
    // the Vault" when nothing is, is a dead end - and the provider is chosen, so the
    // purpose the key needs is known.
    listedSecrets.mockReturnValue([]);
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />);

    await pickProvider("OpenAI");

    expect(screen.getByRole("button", { name: "Add a key: OpenAI" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open the Vault/ })).toBeInTheDocument();
  });

  it("offers a ChatGPT sign-in, not a key field, for a subscription", async () => {
    // There is no key to paste: the credential is an OAuth grant.
    PURPOSES.push({
      ...purpose("openai_codex", "ChatGPT (Codex subscription)", "model_provider"),
      kind: "openai_codex",
    });
    try {
      renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />);

      await pickProvider("ChatGPT");

      expect(screen.getByText("ChatGPT sign-in form")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /Add a key/ })).toBeNull();
    } finally {
      PURPOSES.pop();
    }
  });

  it("offers nothing once the provider has a key", async () => {
    listedSecrets.mockReturnValue([{ id: "s-1", purpose: "openai" }]);
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />);

    await pickProvider("OpenAI");

    expect(screen.queryByRole("button", { name: "Add a key: OpenAI" })).toBeNull();
  });

  it("will not apply a bare OpenRouter id, same rule as the Builder", async () => {
    // OpenRouter ids carry the origin - openai/gpt-5 - and the backend refuses
    // a bare one; the button says no before the server does.
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />);

    await pickProvider("OpenRouter");
    await typeModel("gpt-5");

    expect(screen.getByRole("button", { name: "Run on this model" })).toBeDisabled();
  });

  it("offers the provider's published models, and still takes one it does not list", async () => {
    listedModels.mockReturnValue([{ id: "gpt-5", name: "GPT-5" }]);
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />);

    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    expect(screen.getByText("GPT-5")).toBeInTheDocument();

    // Free text still allowed - the list is suggestions, not a constraint.
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "gpt-6-preview");
    await userEvent.click(screen.getByText("not in the list"));
    expect(screen.getByLabelText("Model")).toHaveTextContent("gpt-6-preview");
  });

  it("names the profile the conversation currently runs on", () => {
    listedProfiles.mockReturnValue([profile("p1", "openai", "gpt-5")]);
    renderExpandedPicker(
      <ChatModelPicker
        value="p1"
        agentModel={{ profile_id: "ap", provider: "anthropic", model: "claude", label: "Agent" }}
        onChange={vi.fn()}
      />,
    );

    expect(screen.getByText("Team gpt-5")).toBeInTheDocument();
    expect(screen.queryByText("openai · gpt-5")).not.toBeInTheDocument();
    expect(screen.getByText("Just this chat")).toBeInTheDocument();
    expect(screen.queryByText("Agent")).not.toBeInTheDocument();
  });

  it("shows the agent's own model when there is no override", () => {
    renderExpandedPicker(
      <ChatModelPicker
        value={null}
        agentModel={{
          profile_id: "ap",
          provider: "anthropic",
          model: "claude-sonnet-4-5",
          label: "Claude Sonnet",
        }}
        onChange={vi.fn()}
      />,
    );

    expect(screen.getByText("Claude Sonnet")).toBeInTheDocument();
    expect(screen.queryByText("anthropic · claude-sonnet-4-5")).not.toBeInTheDocument();
    expect(screen.getByText("Agent's model")).toBeInTheDocument();
  });

  it("shows the model to a caller who may not change it, and withholds only the fields", () => {
    // Reading which model the conversation runs on is agents:view, not
    // models:manage - the person who may not change it most wants to know.
    held.permissions = [];
    renderExpandedPicker(
      <ChatModelPicker
        value={null}
        agentModel={{
          profile_id: "ap",
          provider: "anthropic",
          model: "claude-sonnet-4-5",
          label: "Claude Sonnet",
        }}
        onChange={vi.fn()}
      />,
    );

    expect(screen.getByText("Claude Sonnet")).toBeInTheDocument();
    expect(screen.getByText(/Only people who can manage this organization’s models/)).toBeVisible();
    expect(screen.queryByRole("combobox", { name: "Provider" })).toBeNull();
  });
});

describe("storing the key the chosen model runs on", () => {
  /**
   * `POST /secrets` is `secrets:create`, which is not what lets somebody open this
   * popover - so a member who may run an agent was offered the form and refused
   * after pasting a key in (#361).
   */

  it("offers the key form with secrets:create even without secrets:edit", async () => {
    held.permissions = [Perm.modelsManage, Perm.secretsCreate];
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />);
    await pickProvider("OpenAI");

    expect(screen.getByRole("button", { name: "Add a key: OpenAI" })).toBeInTheDocument();
  });

  it("keeps the model form and drops only the key form without secrets:create", async () => {
    // The two are separable: `models:manage` really does allow defining a
    // profile on a key somebody else stored, and taking the whole picker away
    // for want of `secrets:create` would refuse something they hold.
    held.permissions = [Perm.modelsManage, Perm.secretsEdit];
    renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />);
    await pickProvider("OpenAI");

    expect(screen.getByRole("button", { name: "Run on this model" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add a key: OpenAI" })).toBeNull();
    expect(screen.getByText(/permission you do not hold/)).toBeInTheDocument();
  });
});

it("shows only the current model name and keeps changes collapsed until requested", async () => {
  render(
    <ChatModelPicker
      value={null}
      agentModel={{
        profile_id: "agent-profile",
        label: "OpenRouter · demo/model",
        provider: "openrouter",
        model: "demo/model",
      }}
      onChange={vi.fn()}
    />,
  );
  expect(screen.queryByText("OpenRouter · demo/model")).not.toBeInTheDocument();
  const toggle = screen.getByRole("button", { name: "Change model" });
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(toggle).toHaveTextContent("model");
  expect(toggle).toHaveAttribute("data-tour", "chat-model-picker");
  expect(screen.queryByRole("combobox", { name: "Provider" })).not.toBeInTheDocument();
  await userEvent.click(toggle);
  expect(screen.getByRole("combobox", { name: "Provider" })).toHaveTextContent("OpenRouter");
  await userEvent.click(toggle);
  expect(screen.queryByLabelText("Model")).not.toBeInTheDocument();
  expect(within(toggle).getByText("model")).toBeInTheDocument();
});

it("keeps the current regional endpoint and key when another model is selected", async () => {
  const regional = {
    ...profile("regional", "openrouter", "vendor/original"),
    base_url: "https://eu.openrouter.ai/api/v1",
    secret_id: "eu-key",
  };
  listedProfiles.mockReturnValue([profile("global", "openrouter", "vendor/next"), regional]);
  listedSecrets.mockReturnValue([
    { id: "global-key", purpose: "openrouter" },
    { id: "eu-key", purpose: "openrouter" },
  ]);
  mutateAsync.mockResolvedValue({ ...regional, id: "regional-next", model: "vendor/next" });
  const onChange = vi.fn();
  renderExpandedPicker(<ChatModelPicker value="regional" agentModel={null} onChange={onChange} />);
  await typeModel("vendor/next");
  await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));
  expect(mutateAsync).toHaveBeenCalledWith(
    expect.objectContaining({
      provider: "openrouter",
      model: "vendor/next",
      base_url: regional.base_url,
      secret_id: "eu-key",
    }),
  );
  expect(onChange).toHaveBeenCalledWith("regional-next");
});

it("requires a successful profile read before creating a replacement model", async () => {
  profileRead.profilesStatus = "failed";
  renderExpandedPicker(<ChatModelPicker value={null} agentModel={null} onChange={vi.fn()} />);
  expect(screen.getByRole("alert")).toHaveTextContent("Model settings could not be read");
  expect(screen.queryByText("Not connected")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(refetchProfiles).toHaveBeenCalledOnce();
  expect(screen.getByRole("button", { name: "Run on this model" })).toBeDisabled();
});

it("does not bypass missing-key checks for the prefilled current model", async () => {
  listedProfiles.mockReturnValue([
    { ...profile("missing", "openrouter", "vendor/model"), secret_id: null, missing_key: true },
  ]);
  const onChange = vi.fn();
  renderExpandedPicker(<ChatModelPicker value="missing" agentModel={null} onChange={onChange} />);
  await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));
  expect(screen.getByText(/vendor\/model is saved without a key/)).toBeInTheDocument();
  expect(onChange).not.toHaveBeenCalled();
});

it("offers inline key creation for a provider selected in the library", async () => {
  listedSecrets.mockReturnValue([{ id: "key", purpose: "openai" }]);
  render(
    <ChatModelPicker presentation="library" value={null} agentModel={null} onChange={vi.fn()} />,
  );
  const providers = screen.getByRole("group", { name: "Provider" });
  expect(within(providers).getAllByRole("button")[0]).toHaveTextContent("OpenAI");
  await userEvent.click(within(providers).getByRole("button", { name: /OpenRouter/ }));
  expect(screen.getByRole("button", { name: "Add a key: OpenRouter" })).toBeVisible();
});
it("reuses the active endpoint profile when another region names the same model", async () => {
  const one = {
    ...profile("one", "openrouter", "demo/model"),
    label: "Gateway EU",
    base_url: "https://eu.example.test/v1",
  };
  const two = {
    ...profile("two", "openrouter", "demo/model"),
    label: "Gateway US",
    base_url: "https://us.example.test/v1",
  };
  listedProfiles.mockReturnValue([one, two]);
  listedSecrets.mockReturnValue([{ id: "s1", purpose: "openrouter" }]);
  const changed = vi.fn();
  render(
    <ChatModelPicker presentation="library" value="one" agentModel={null} onChange={changed} />,
  );
  await userEvent.click(screen.getByRole("option", { name: /Gateway EU/ }));
  expect(changed).toHaveBeenCalledWith("one");
  expect(mutateAsync).not.toHaveBeenCalled();
});

it("applies a catalog selection directly with its chosen model ID", async () => {
  listedSecrets.mockReturnValue([{ id: "s1", purpose: "openrouter" }]);
  listedModels.mockReturnValue([
    { id: "demo/one", name: "One" },
    { id: "demo/two", name: "Two" },
  ]);
  mutateAsync.mockResolvedValue(profile("new-profile", "openrouter", "demo/two"));
  const changed = vi.fn();
  render(
    <ChatModelPicker
      presentation="library"
      value={null}
      agentModel={{
        profile_id: "agent-profile",
        provider: "openrouter",
        model: "demo/one",
        label: "One",
      }}
      onChange={changed}
    />,
  );
  await userEvent.click(screen.getByRole("option", { name: /Two/ }));
  expect(mutateAsync).toHaveBeenCalledWith(
    expect.objectContaining({ model: "demo/two", provider: "openrouter", secret_id: "s1" }),
  );
  expect(changed).toHaveBeenCalledWith("new-profile");
  expect(screen.queryByRole("button", { name: "Run on this model" })).not.toBeInTheDocument();
});

it("loads and applies catalog models on the key inherited from the current profile", async () => {
  const current = { ...profile("current", "openrouter", "demo/one"), secret_id: "s2" };
  listedSecrets.mockReturnValue([
    { id: "s1", purpose: "openrouter" },
    { id: "s2", purpose: "openrouter" },
  ]);
  listedProfiles.mockReturnValue([
    current,
    profile("other-key", "openrouter", "demo/two"),
    { ...profile("same-key", "openrouter", "demo/two"), secret_id: "s2" },
  ]);
  listedModels.mockReturnValue([{ id: "demo/two", name: "Second catalog model" }]);
  const onChange = vi.fn();
  render(
    <ChatModelPicker
      presentation="library"
      value="current"
      agentModel={null}
      onChange={onChange}
    />,
  );

  await userEvent.click(screen.getByRole("option", { name: /Second catalog model/ }));

  expect(modelCatalog).toHaveBeenLastCalledWith("openrouter", undefined, "s2");
  expect(onChange).toHaveBeenCalledWith("same-key");
  expect(mutateAsync).not.toHaveBeenCalled();
});

it("keeps the current selection when applying another catalog model fails", async () => {
  listedSecrets.mockReturnValue([{ id: "s1", purpose: "openrouter" }]);
  listedModels.mockReturnValue([
    { id: "demo/one", name: "One" },
    { id: "demo/two", name: "Two" },
  ]);
  mutateAsync.mockRejectedValue(new Error("Unavailable"));
  const changed = vi.fn();
  render(
    <ChatModelPicker
      presentation="library"
      value={null}
      agentModel={{
        profile_id: "agent-profile",
        provider: "openrouter",
        model: "demo/one",
        label: "One",
      }}
      onChange={changed}
    />,
  );
  await userEvent.click(screen.getByRole("option", { name: /Two/ }));
  await screen.findByRole("alert");
  expect(changed).not.toHaveBeenCalled();
  expect(
    within(screen.getByRole("option", { name: /One/ })).getByLabelText("Selected"),
  ).toBeInTheDocument();
  expect(
    within(screen.getByRole("option", { name: /Two/ })).queryByLabelText("Selected"),
  ).not.toBeInTheDocument();
});

it("does not claim that provider keys are missing when their read failed", () => {
  secretRead.listError = new Error("offline");
  render(
    <ChatModelPicker
      presentation="library"
      value={null}
      agentModel={{
        profile_id: "agent-profile",
        provider: "openrouter",
        model: "demo/one",
        label: "One",
      }}
      onChange={vi.fn()}
    />,
  );
  expect(screen.getByRole("alert")).toHaveTextContent("Model settings could not be read");
  expect(screen.queryByRole("button", { name: /Add a key/ })).not.toBeInTheDocument();
});

it("leaves non-chat models and profiles without keys out of the model list", async () => {
  listedProfiles.mockReturnValue([
    profile("chat", "openrouter", "demo/chat"),
    { ...profile("image", "openrouter", "demo/image"), chat_capable: false },
    { ...profile("missing", "openrouter", "demo/missing"), missing_key: true },
  ]);
  listedSecrets.mockReturnValue([{ id: "s1", purpose: "openrouter" }]);
  render(
    <ChatModelPicker presentation="library" value="chat" agentModel={null} onChange={vi.fn()} />,
  );
  expect(screen.getByRole("option", { name: /Team demo\/chat/ })).toBeVisible();
  expect(
    screen.queryByRole("option", { name: /demo\/image|demo\/missing/ }),
  ).not.toBeInTheDocument();
});

it("applies a catalog model with the explicitly selected provider key", async () => {
  const keys = [
    { id: "s1", purpose: "openrouter", name: "Workspace key", hint: "1111" },
    { id: "s2", purpose: "openrouter", name: "Team key", hint: "2222" },
  ];
  listedSecrets.mockReturnValue(keys);
  listedModels.mockReturnValue([{ id: "demo/other", name: "Other model" }]);
  mutateAsync.mockResolvedValue({
    ...profile("new-profile", "openrouter", "demo/other"),
    secret_id: "s2",
  });
  const onChange = vi.fn();
  render(
    <ChatModelPicker
      presentation="library"
      value={null}
      agentModel={{
        profile_id: "current",
        provider: "openrouter",
        model: "demo/current",
        label: "Current",
      }}
      onChange={onChange}
    />,
  );
  await userEvent.click(screen.getByRole("tab", { name: "Advanced" }));
  await userEvent.click(screen.getByRole("combobox", { name: "Key" }));
  await userEvent.click(screen.getByRole("option", { name: /Team key/ }));
  await userEvent.click(screen.getByRole("tab", { name: "Models" }));
  await userEvent.click(screen.getByRole("option", { name: /Other model/ }));
  expect(mutateAsync).toHaveBeenCalledWith(
    expect.objectContaining({ model: "demo/other", secret_id: "s2" }),
  );
  expect(onChange).toHaveBeenCalledWith("new-profile");
});

it.each(["form", "library"] as const)(
  "keeps personal subscription setup independent of vault failures in %s mode",
  async (presentation) => {
    providerCatalog.push({
      id: "subscription_accounts",
      name: "Subscription accounts",
      personal_gateway: true,
      secret_kind: "api_key",
      supports_base_url: false,
      keyless: true,
      apis: [],
      native_api: null,
    });
    secretRead.listError = new Error("vault offline");
    renderExpandedPicker(
      <ChatModelPicker
        presentation={presentation}
        value={null}
        agentModel={null}
        onChange={vi.fn()}
      />,
    );
    if (presentation === "form") {
      await userEvent.click(screen.getByRole("combobox", { name: "Provider" }));
      await userEvent.click(screen.getByRole("option", { name: "Claude Code (Pro, Max)" }));
    } else await userEvent.click(screen.getByRole("button", { name: "Claude Code (Pro, Max)" }));
    expect(screen.getByTestId("connection-form")).toHaveTextContent("subscription:claude");
    expect(screen.queryByText(/could not be loaded/)).toBeNull();
  },
);

it.each([
  ["ChatGPT (Codex)", "codex", "gpt-6-sol"],
  ["Google Antigravity", "antigravity", "claude-sonnet-4-6"],
])("opens the active %s subscription instead of the aggregate gateway", (label, source, model) => {
  const active = {
    ...profile("personal", "subscription_accounts", model),
    label: `${label} · ${model}`,
    secret_id: null,
  };
  listedProfiles.mockReturnValue([active]);
  providerCatalog.push({
    id: "subscription_accounts",
    name: "Subscriptions",
    personal_gateway: true,
    secret_kind: "api_key",
    supports_base_url: false,
    keyless: true,
    apis: [],
    native_api: null,
  });
  render(
    <ChatModelPicker
      presentation="library"
      value="personal"
      agentModel={null}
      onChange={vi.fn()}
    />,
  );
  expect(screen.getByRole("button", { name: label })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("tab", { name: "Models" })).toBeVisible();
  expect(screen.queryByRole("tab", { name: "Saved models" })).not.toBeInTheDocument();
});

it("changes the OpenRouter region deliberately without reusing the previous regional profile", async () => {
  const regional = {
    ...profile("regional", "openrouter", "vendor/original"),
    base_url: "https://eu.openrouter.ai/api/v1",
  };
  listedProfiles.mockReturnValue([regional]);
  listedSecrets.mockReturnValue([{ id: "s1", purpose: "openrouter" }]);
  mutateAsync.mockResolvedValue({ ...regional, id: "global-new", base_url: null });
  const changed = vi.fn();
  renderExpandedPicker(<ChatModelPicker value="regional" agentModel={null} onChange={changed} />);
  expect(screen.getByRole("combobox", { name: "Catalog region" })).toHaveTextContent(
    "European Union",
  );
  await userEvent.click(screen.getByRole("combobox", { name: "Catalog region" }));
  await userEvent.click(await screen.findByRole("option", { name: "Global" }));
  expect(modelCatalog).toHaveBeenLastCalledWith("openrouter", undefined, "s1");
  await userEvent.click(screen.getByRole("button", { name: "Run on this model" }));
  expect(mutateAsync).toHaveBeenCalledWith(
    expect.objectContaining({ provider: "openrouter", model: "vendor/original" }),
  );
  expect(mutateAsync.mock.calls[0]?.[0]).not.toHaveProperty("base_url");
  expect(changed).toHaveBeenCalledWith("global-new");
});

it("restores a subscription source from its account route even when the model label was renamed", () => {
  const prefix = "account-" + "a".repeat(24);
  personalAccounts.push({
    name: "google.json",
    provider: "antigravity",
    model_prefix: prefix,
    label: null,
    email: null,
    status: "active",
    disabled: false,
    unavailable: false,
  });
  listedProfiles.mockReturnValue([
    {
      ...profile("personal", "subscription_accounts", `${prefix}/claude-sonnet`),
      label: "My renamed model",
    },
  ]);
  providerCatalog.push({
    id: "subscription_accounts",
    name: "Subscriptions",
    personal_gateway: true,
    secret_kind: "api_key",
    supports_base_url: false,
    keyless: true,
    apis: [],
    native_api: null,
  });
  render(
    <ChatModelPicker
      presentation="library"
      value="personal"
      agentModel={null}
      onChange={vi.fn()}
    />,
  );
  expect(screen.getByRole("button", { name: "Google Antigravity" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

it("keeps saved subscription models selectable and excludes another person's account routes", async () => {
  const prefix = "account-" + "a".repeat(24);
  const other = "account-" + "b".repeat(24);
  personalAccounts.push({
    name: "google.json",
    provider: "antigravity",
    model_prefix: prefix,
    label: null,
    email: null,
    status: "active",
    disabled: false,
    unavailable: false,
  });
  listedProfiles.mockReturnValue([
    {
      ...profile("mine", "subscription_accounts", `${prefix}/claude-sonnet`),
      label: "My renamed model",
    },
    {
      ...profile("other", "subscription_accounts", `${other}/claude-sonnet`),
      label: "Someone else's model",
    },
  ]);
  providerCatalog.push({
    id: "subscription_accounts",
    name: "Subscriptions",
    personal_gateway: true,
    secret_kind: "api_key",
    supports_base_url: false,
    keyless: true,
    apis: [],
    native_api: null,
  });
  const changed = vi.fn();
  render(
    <ChatModelPicker presentation="library" value="mine" agentModel={null} onChange={changed} />,
  );
  const mine = screen.getByRole("option", { name: /My renamed model/ });
  expect(within(mine).getByLabelText("Selected")).toBeInTheDocument();
  expect(screen.queryByRole("option", { name: /Someone else's/ })).not.toBeInTheDocument();
  await userEvent.click(mine);
  expect(changed).toHaveBeenCalledWith("mine");
});

it("keeps profiles from other regions out of the active catalog", async () => {
  const regional = {
    ...profile("eu", "openrouter", "vendor/eu"),
    base_url: "https://eu.openrouter.ai/api/v1",
  };
  listedProfiles.mockReturnValue([
    regional,
    { ...profile("global", "openrouter", "vendor/global"), label: "Global only" },
  ]);
  listedSecrets.mockReturnValue([{ id: "s1", purpose: "openrouter" }]);
  listedModels.mockReturnValue([{ id: "vendor/eu", name: "EU model" }]);
  render(
    <ChatModelPicker presentation="library" value="eu" agentModel={null} onChange={vi.fn()} />,
  );
  expect(screen.queryByRole("option", { name: /Global only/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "Saved models" })).not.toBeInTheDocument();
});

it("brands API provider connection screens like subscription screens", async () => {
  listedSecrets.mockReturnValue([]);
  render(
    <ChatModelPicker
      presentation="library"
      value={null}
      agentModel={{
        profile_id: "agent-model",
        provider: "openai",
        model: "gpt-test",
        label: "GPT",
      }}
      onChange={vi.fn()}
    />,
  );
  expect(screen.getByRole("heading", { name: "OpenAI" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Add a key: OpenAI" })).toBeVisible();
});

describe("picking another key for the chat's model", () => {
  const onFirstKey = { ...profile("on-k1", "openrouter", "demo/model"), secret_id: "k1" };
  beforeEach(() => {
    listedSecrets.mockReturnValue([
      { id: "k1", purpose: "openrouter", name: "OpenRouter" },
      { id: "k2", purpose: "openrouter", name: "OpenRouter-1" },
    ]);
  });
  const pickSecondKey = async () => {
    await userEvent.click(screen.getByRole("combobox", { name: "Key" }));
    await userEvent.click(screen.getByRole("option", { name: /OpenRouter-1/ }));
  };

  it("moves the chat to the same model on a profile that already uses that key", async () => {
    const onSecondKey = { ...profile("on-k2", "openrouter", "demo/model"), secret_id: "k2" };
    listedProfiles.mockReturnValue([onFirstKey, onSecondKey]);
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value="on-k1" agentModel={null} onChange={onChange} />);
    await pickSecondKey();
    expect(onChange).toHaveBeenCalledWith("on-k2");
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it("creates the model's profile on that key when the organization has none", async () => {
    listedProfiles.mockReturnValue([onFirstKey]);
    mutateAsync.mockResolvedValue({ ...onFirstKey, id: "created-k2", secret_id: "k2" });
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value="on-k1" agentModel={null} onChange={onChange} />);
    await pickSecondKey();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ provider: "openrouter", model: "demo/model", secret_id: "k2" }),
    );
    expect(onChange).toHaveBeenCalledWith("created-k2");
  });

  it("only narrows the listing while the chat runs on another provider", async () => {
    listedProfiles.mockReturnValue([{ ...profile("gpt", "openai", "gpt-5"), secret_id: "o1" }]);
    const onChange = vi.fn();
    renderExpandedPicker(<ChatModelPicker value="gpt" agentModel={null} onChange={onChange} />);
    await pickProvider("OpenRouter");
    await pickSecondKey();
    expect(modelCatalog).toHaveBeenLastCalledWith("openrouter", undefined, "k2");
    expect(onChange).not.toHaveBeenCalled();
    expect(mutateAsync).not.toHaveBeenCalled();
  });
});

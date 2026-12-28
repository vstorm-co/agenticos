import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AddModel } from "./add-model";
import { ApiError } from "@/lib/api-error";
import { Perm } from "@/types/permissions";
import type { Permission } from "@/types/permissions";
import type { SecretPurpose } from "@/types/secrets";
import { providerMarkIn } from "@/test-utils/brand-marks";
import type { ReactNode } from "react";
import type { SubscriptionAccount } from "@/lib/subscription-accounts-api";

/**
 * Adding a model: a provider, a model id, and which stored key pays for it.
 *
 * The pure helpers - `modelPlaceholder`, `modelHint`, `modelIdIsWellFormed` -
 * already have unit tests in `add-model.test.tsx`. What is asserted here is the
 * form around them, where the rules that matter live: no key means no model, one
 * key stays selectable, and the key is chosen from the vault rather than typed.
 */

interface Secret {
  id: string;
  name: string;
  hint: string;
  purpose: string | null;
  kind: string;
}

/** One entry of the provider catalog, which is where the two capability flags live. */
interface ProviderCapabilities {
  id: string;
  name: string;
  secret_kind: string;
  supports_base_url: boolean;
  requires_base_url?: boolean;
  keyless: boolean;
  apis: ("chat" | "responses" | "decisions" | "interactions")[];
  native_api: "chat" | "responses" | null;
  regions?: ("eu" | "eea" | "global")[];
  api_from_model?: boolean;
  personal_gateway?: boolean;
}

const state = {
  accounts: [] as SubscriptionAccount[],
  purposes: [] as SecretPurpose[],
  catalog: [] as ProviderCapabilities[],
  secrets: [] as Secret[],
  listError: null as Error | null,
  loadingKeys: false,
  refreshKeys: vi.fn(),
  profiles: [] as { label: string }[],
  models: [] as {
    id: string;
    name: string;
    context_length?: number | null;
    apis?: ("chat" | "responses")[];
  }[],
  refused: [] as string[],
  source: "live" as "live" | "curated" | null,
  loadingModels: false,
  canRefresh: true,
  listingError: null as Error | null,
  createProfile: { mutateAsync: vi.fn(), isPending: false },
  updateProfile: { mutateAsync: vi.fn(), isPending: false },
  permissions: [] as Permission[],
};

vi.mock("@/hooks/use-currencies", () => ({
  useCurrencies: () => ({ data: { rates: { USD: "1", EUR: "0.9" } } }),
}));

vi.mock("./subscription-model-form", () => ({
  SubscriptionModelForm: ({
    provider,
    initialModel,
    providerField,
  }: {
    provider: string;
    initialModel?: string;
    providerField?: ReactNode;
  }) => (
    <>
      {providerField}
      <div data-testid="subscription-form" data-model={initialModel}>
        {provider}
      </div>
    </>
  ),
}));
vi.mock("@/hooks/use-subscription-accounts", () => ({
  useSubscriptionAccounts: () => ({ accounts: { data: { items: state.accounts } } }),
}));

const listingRequests = vi.fn();
const listingRegions = vi.fn();
const refreshModels = vi.fn();
const onCreatedSecret = { handler: undefined as ((id: string) => void) | undefined };

vi.mock("@/hooks", () => ({
  useModelProviders: () => ({
    createProfile: state.createProfile,
    updateProfile: state.updateProfile,
    catalog: state.catalog,
    profiles: state.profiles,
  }),
  useSecretPurposes: () => ({ purposes: state.purposes }),
  useSecrets: () => ({
    secrets: state.secrets,
    refetch: state.refreshKeys,
    listError: state.listError,
    isLoading: state.loadingKeys,
  }),
  useProviderModels: (
    providerId: string,
    baseUrl?: string,
    secretId?: string,
    decision?: boolean,
    region?: string | null,
  ) => {
    listingRequests(providerId, baseUrl, secretId, decision);
    listingRegions(region ?? null);
    return {
      models: state.models,
      refused: state.refused,
      source: state.source,
      isLoading: state.loadingModels,
      canRefresh: state.canRefresh,
      error: state.listingError,
      refetch: refreshModels,
    };
  },
  usePermissions: () => ({
    can: (permission: Permission) => state.permissions.includes(permission),
  }),
}));

// The real one posts to the vault. What this form needs from it is the callback
// that hands back a new secret id.
vi.mock("@/components/vault/inline-secret", () => ({
  InlineSecret: ({
    onCreated,
    disabled,
  }: {
    onCreated: (id: string) => void;
    disabled?: boolean;
  }) => {
    onCreatedSecret.handler = onCreated;
    return (
      <button
        type="button"
        disabled={disabled}
        onClick={() => {
          state.secrets = [secret({ id: "s-new" })];
          onCreated("s-new");
        }}
      >
        Store a key
      </button>
    );
  },
}));

// The real one signs in with ChatGPT. What this form needs from it is the same
// callback, under a label that says which of the two it rendered.
vi.mock("@/components/vault/chatgpt-sign-in", () => ({
  InlineChatGPTSignIn: ({ onCreated }: { onCreated: (id: string) => void }) => (
    <button
      type="button"
      onClick={() => {
        state.secrets = [secret({ id: "s-chatgpt", purpose: "openai_codex" })];
        onCreated("s-chatgpt");
      }}
    >
      Sign in instead
    </button>
  ),
}));

/** Pricing is folded until custom prices are set; open it, then flip its switch. */
async function toggleCustomPrices(user: ReturnType<typeof userEvent.setup>) {
  const fold = screen.getByRole("button", { name: /^(Profile settings|Pricing)$/ });
  if (fold.getAttribute("aria-expanded") !== "true") await user.click(fold);
  await user.click(screen.getByRole("switch"));
}

function purpose(id: string, label: string): SecretPurpose {
  return {
    id,
    label,
    category: "model_provider",
    kind: "api_key",
    help_url: null,
    icon: "",
    description: `${label} keys`,
  };
}

function secret(overrides: Partial<Secret> = {}): Secret {
  return {
    id: "s-1",
    name: "OpenAI prod",
    hint: "3123",
    purpose: "openai",
    kind: "api_key",
    ...overrides,
  };
}

function capabilities(
  id: string,
  name: string,
  overrides: Partial<ProviderCapabilities> = {},
): ProviderCapabilities {
  return {
    id,
    name,
    secret_kind: "api_key",
    supports_base_url: false,
    keyless: false,
    apis: [],
    native_api: null,
    ...overrides,
  };
}

const OPENAI_CAPABILITIES: Partial<ProviderCapabilities> = {
  supports_base_url: true,
  keyless: true,
  apis: ["responses", "chat"],
  native_api: "responses",
};

beforeEach(() => {
  state.accounts = [];
  state.purposes = [purpose("openai", "OpenAI"), purpose("openrouter", "OpenRouter")];
  // What each provider's SDK actually reads. `openai` takes an endpoint, is
  // keyless because OpenAI-compatible servers exist, and serves both of its
  // APIs; OpenRouter keeps its native API at a configurable endpoint.
  state.catalog = [
    capabilities("openai", "OpenAI", OPENAI_CAPABILITIES),
    capabilities("openrouter", "OpenRouter", { supports_base_url: true }),
  ];
  state.secrets = [];
  state.profiles = [];
  state.models = [{ id: "gpt-5", name: "GPT-5", context_length: 400_000 }];
  state.refused = [];
  state.source = "live";
  state.loadingModels = false;
  state.canRefresh = true;
  state.listingError = null;
  state.listError = null;
  state.loadingKeys = false;
  state.refreshKeys.mockReset();
  refreshModels.mockReset();
  state.createProfile = { mutateAsync: vi.fn().mockResolvedValue({ id: "p-1" }), isPending: false };
  state.updateProfile = { mutateAsync: vi.fn().mockResolvedValue({ id: "p-1" }), isPending: false };
  // The form only exists for a caller holding `connections:manage`, and most of
  // what is asserted below is about the form rather than about the vault - so
  // the default caller may also store a key, and the tests that care say so.
  state.permissions = [Perm.secretsEdit, Perm.secretsCreate, Perm.budgetsManage];
  onCreatedSecret.handler = undefined;
});

function mount(props: Partial<Parameters<typeof AddModel>[0]> = {}) {
  const onCreated = vi.fn();
  render(<AddModel onCreated={onCreated} {...props} />);
  return { onCreated };
}

async function pickProvider(label: string) {
  await userEvent.click(screen.getByLabelText("Provider"));
  await userEvent.click(screen.getByRole("option", { name: new RegExp(label) }));
}

describe("the add-model form", () => {
  it("keeps labels local when multiple model forms share a page", () => {
    render(
      <>
        <section aria-label="First model">
          <AddModel onCreated={vi.fn()} />
        </section>
        <section aria-label="Second model">
          <AddModel onCreated={vi.fn()} />
        </section>
      </>,
    );
    const first = within(screen.getByRole("region", { name: "First model" })).getByRole(
      "combobox",
      { name: "Provider" },
    );
    const second = within(screen.getByRole("region", { name: "Second model" })).getByRole(
      "combobox",
      { name: "Provider" },
    );
    expect(first.id).not.toBe(second.id);
    expect(first).toHaveAccessibleName("Provider");
    expect(second).toHaveAccessibleName("Provider");
  });

  it("offers only providers, not every purpose in the vault", () => {
    // A Tavily key is a key, but it is not a model provider and picking it here
    // would produce a profile that cannot answer.
    state.purposes = [
      purpose("openai", "OpenAI"),
      { ...purpose("tavily", "Tavily"), category: "search" },
    ];
    mount();

    return userEvent.click(screen.getByLabelText("Provider")).then(() => {
      expect(screen.getByRole("option", { name: /OpenAI/ })).toBeInTheDocument();
      expect(screen.queryByRole("option", { name: /Tavily/ })).toBeNull();
    });
  });

  it("offers every provider, including ones with no key yet", () => {
    // Being told "no key yet" and handed a field is the answer to "can we use
    // OpenRouter?" - sending somebody to another page is the flow this replaces.
    mount();

    return userEvent.click(screen.getByLabelText("Provider")).then(() => {
      expect(screen.getByRole("option", { name: /OpenRouter/ })).toBeInTheDocument();
    });
  });

  it("marks the providers a key is already stored for, and only those", async () => {
    // Which providers can answer today is the question this list is scanned
    // for, and the tick is the whole of the answer.
    state.secrets = [secret()];
    mount();

    await userEvent.click(screen.getByLabelText("Provider"));

    expect(
      screen.getByRole("option", { name: /OpenAI/ }).querySelector(".lucide-check"),
    ).not.toBeNull();
    expect(
      screen.getByRole("option", { name: /OpenRouter/ }).querySelector(".lucide-check"),
    ).toBeNull();
  });

  it("draws each provider's own brand mark", async () => {
    mount();

    await userEvent.click(screen.getByLabelText("Provider"));

    expect(providerMarkIn(screen.getByRole("option", { name: /OpenAI/ }))).toBe("openai");
    expect(providerMarkIn(screen.getByRole("option", { name: /OpenRouter/ }))).toBe("openrouter");
  });

  it("carries the chosen provider's mark on the closed trigger", async () => {
    // For nothing: Radix draws the selected item's own text in the trigger.
    mount();
    await pickProvider("OpenRouter");

    expect(providerMarkIn(screen.getByLabelText("Provider"))).toBe("openrouter");
  });

  it("leaves the has-a-key tick in the list rather than repeating it in the trigger", async () => {
    // In the trigger there is nothing to compare it against, so a tick there
    // reads as "selected" - which is a different claim, and a wrong one for a
    // provider whose key was deleted.
    state.secrets = [secret()];
    mount();
    await pickProvider("OpenAI");

    expect(screen.getByLabelText("Provider").querySelector(".lucide-check")).toBeNull();
  });

  it("draws the mark and the masked tail of every key it offers", async () => {
    state.secrets = [secret(), secret({ id: "s-2", name: "OpenAI staging", hint: "9999" })];
    mount();
    await pickProvider("OpenAI");

    await userEvent.click(screen.getByLabelText("Key"));

    const staging = screen.getByRole("option", { name: /OpenAI staging/ });
    expect(providerMarkIn(staging)).toBe("openai");
    expect(staging).toHaveTextContent("····9999");
  });

  it("cannot be submitted before a provider is chosen", () => {
    mount();

    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
    expect(screen.getByLabelText("Model")).toBeDisabled();
  });

  it("cannot be submitted with no key stored for the provider", async () => {
    mount();
    await pickProvider("OpenAI");

    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
    expect(screen.getByText(/No OpenAI key in the vault yet/)).toBeInTheDocument();
  });

  it("offers a single vault key directly and refreshes the choices on open", async () => {
    state.secrets = [secret()];
    mount();
    await pickProvider("OpenAI");
    const key = screen.getByLabelText("Key");
    expect(key).toHaveTextContent("OpenAI prod");
    expect(key).toHaveTextContent("····3123");
    expect(screen.getByRole("link", { name: "Open the Vault" })).toHaveAttribute(
      "target",
      "_blank",
    );
    await userEvent.click(key);
    expect(screen.getByRole("option", { name: /OpenAI prod/ })).toBeVisible();
    expect(state.refreshKeys).toHaveBeenCalledOnce();
  });

  it("distinguishes a failed vault read from an empty list", async () => {
    state.listError = new Error("offline");
    mount();
    await pickProvider("OpenAI");
    expect(screen.getByRole("alert")).toHaveTextContent("The vault could not be read");
    expect(screen.queryByText(/No OpenAI key/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(state.refreshKeys).toHaveBeenCalledOnce();
  });

  it("asks which key once there is more than one", async () => {
    state.secrets = [secret(), secret({ id: "s-2", name: "OpenAI staging", hint: "9999" })];
    mount();
    await pickProvider("OpenAI");

    expect(screen.getByLabelText("Key")).toBeInTheDocument();
  });

  it("uses the first key by default and the chosen one after that", async () => {
    state.secrets = [secret(), secret({ id: "s-2", name: "OpenAI staging", hint: "9999" })];
    mount();
    await pickProvider("OpenAI");

    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(screen.getByRole("option", { name: /OpenAI staging/ }));
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ secret_id: "s-2" }),
    );
  });

  it("only counts keys stored for the provider that was chosen", async () => {
    // A secret's purpose *is* the provider id, which is what makes this a lookup
    // rather than a convention.
    state.secrets = [secret({ purpose: "openrouter", name: "OpenRouter prod" })];
    mount();
    await pickProvider("OpenAI");

    expect(screen.getByText(/No OpenAI key in the vault yet/)).toBeInTheDocument();
  });

  it("takes a key stored inline and uses it", async () => {
    mount();
    await pickProvider("OpenAI");

    await userEvent.click(screen.getByRole("button", { name: "Store a key" }));
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    expect(screen.getByRole("button", { name: "Add model" })).toBeEnabled();
  });

  it("refuses a bare model id for a provider that namespaces them", async () => {
    // OpenRouter routes to other people's models, so its ids carry the origin.
    // The backend refuses a bare one; saying so before the request is the point.
    state.secrets = [secret({ purpose: "openrouter" })];
    state.models = [];
    mount();
    await pickProvider("OpenRouter");

    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "gpt-5");
    await userEvent.click(screen.getByText("not in the list"));

    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
  });

  it("accepts a namespaced id for that provider", async () => {
    state.secrets = [secret({ purpose: "openrouter" })];
    state.models = [];
    mount();
    await pickProvider("OpenRouter");

    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "openai/gpt-5");
    await userEvent.click(screen.getByText("not in the list"));

    expect(screen.getByRole("button", { name: "Add model" })).toBeEnabled();
  });

  it("derives a name so nobody has to invent one", async () => {
    state.secrets = [secret()];
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ label: "OpenAI · gpt-5", provider: "openai", model: "gpt-5" }),
    );
  });

  it("takes a name somebody typed instead", async () => {
    // What lets an organization run the same model twice under two keys and tell
    // them apart.
    state.secrets = [secret()];
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    expect(screen.queryByLabelText("Name")).toBeNull();
    const settings = screen.getByRole("button", { name: "Profile settings" });
    await userEvent.click(settings);
    await userEvent.type(screen.getByLabelText("Name"), "Cheap tier");
    await userEvent.click(settings);
    expect(settings).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ label: "Cheap tier" }),
    );
  });

  it("hands the new profile to the caller so it can be selected", async () => {
    state.secrets = [secret()];
    const { onCreated } = mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(onCreated).toHaveBeenCalledWith({ id: "p-1" });
  });

  it("saves a picked model by itself in a picker, with no Add model to press", async () => {
    state.secrets = [secret()];
    const { onCreated } = mount({ autoSave: true });
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    await waitFor(() => expect(onCreated).toHaveBeenCalledWith({ id: "p-1" }));
    expect(state.createProfile.mutateAsync).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: "Add model" })).toBeNull();
  });

  it("waits for the button when the picked model is to be named first", async () => {
    state.secrets = [secret()];
    const { onCreated } = mount({ autoSave: true });
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByRole("button", { name: "Profile settings" }));
    await userEvent.type(screen.getByLabelText("Name"), "My model");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    expect(onCreated).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(onCreated).toHaveBeenCalledWith({ id: "p-1" });
  });

  it("waits for provider metadata before adding a native model", async () => {
    state.secrets = [secret()];
    state.loadingModels = true;
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "unclassified-model");
    await userEvent.click(screen.getByText("not in the list"));
    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
    // A custom server's names are independent of the vendor listing.
    await userEvent.type(screen.getByLabelText("Endpoint"), "http://local/v1");
    expect(screen.getByRole("button", { name: "Add model" })).toBeEnabled();
  });

  it("refuses a model the listing says is not a chat model before creating it", async () => {
    // Hidden from the suggestions, but the field is free text, and what this
    // creates is selected as a model to talk to (#2487).
    state.secrets = [secret()];
    state.refused = ["gpt-4o-mini-tts"];
    const { onCreated } = mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "gpt-4o-mini-tts");
    await userEvent.click(screen.getByText("not in the list"));

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(
      screen.getByText(
        "gpt-4o-mini-tts is not a chat model - an agent cannot run on it. Choose a chat model.",
      ),
    ).toBeInTheDocument();
    expect(state.createProfile.mutateAsync).not.toHaveBeenCalled();
    expect(onCreated).not.toHaveBeenCalled();
  });

  it("does not select a profile the server says is not a chat model", async () => {
    state.secrets = [secret()];
    state.createProfile = {
      mutateAsync: vi.fn().mockResolvedValue({ id: "p-1", chat_capable: false }),
      isPending: false,
    };
    const { onCreated } = mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "gpt-4o-mini-tts");
    await userEvent.click(screen.getByText("not in the list"));

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(
      await screen.findByText(
        "gpt-4o-mini-tts is not a chat model - an agent cannot run on it. Choose a chat model.",
      ),
    ).toBeInTheDocument();
    expect(onCreated).not.toHaveBeenCalled();
  });

  it("puts a refusal under the field that caused it", async () => {
    // Every refusal this endpoint gives is about the model id, and an unhandled
    // rejection here is Next's full-screen overlay for what is a typo.
    state.secrets = [secret()];
    state.createProfile = {
      mutateAsync: vi.fn().mockRejectedValue(new Error("model not found")),
      isPending: false,
    };
    const { onCreated } = mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(screen.getByText("model not found")).toBeInTheDocument();
    expect(onCreated).not.toHaveBeenCalled();
  });

  it("clears the model and key when the provider changes", async () => {
    // A model id from another provider is a profile that cannot run.
    state.secrets = [secret(), secret({ id: "s-2", purpose: "openrouter" })];
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    await pickProvider("OpenRouter");

    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
  });

  it("stops a second submission while one is in flight", async () => {
    state.secrets = [secret()];
    state.createProfile = { mutateAsync: vi.fn(), isPending: true };
    mount();
    await pickProvider("OpenAI");

    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
  });

  it("offers a way out only when the caller gives one", async () => {
    const onCancel = vi.fn();
    mount({ onCancel });

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onCancel).toHaveBeenCalled();
  });

  it("shows no Cancel when the form is the panel rather than a state of it", () => {
    mount();

    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });

  it("cannot be used at all when the caller disables it", async () => {
    state.secrets = [secret()];
    mount({ disabled: true });
    expect(screen.getByLabelText("Provider")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
  });
});

describe("storing the key the model runs on", () => {
  /**
   * `POST /secrets` is `secrets:edit`, and this form exists for somebody holding
   * `connections:manage` - two different permissions, so a member may legitimately
   * be allowed to define a model profile and not to write the credential it runs
   * on. A control the caller may not use is not rendered, rather than rendered
   * and then refused with a 403.
   */

  it("offers the form to a caller who may write to the vault", async () => {
    mount();
    await pickProvider("OpenAI");

    expect(screen.getByRole("button", { name: "Store a key" })).toBeInTheDocument();
  });

  it("offers no such form without secrets:edit", async () => {
    state.permissions = [];
    mount();
    await pickProvider("OpenAI");

    // Paired with a positive assertion on purpose: the whole no-key block
    // rendering nothing would satisfy the `toBeNull` on its own, and that is a
    // different bug rather than this fix.
    expect(screen.getByText(/No OpenAI key in the vault yet/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Store a key" })).toBeNull();
  });

  it("still says why the model cannot be added, rather than going quiet", async () => {
    // Dropping the form and nothing else leaves a disabled submit with no
    // explanation anywhere on the panel.
    state.permissions = [];
    mount();
    await pickProvider("OpenAI");

    expect(screen.getByText(/No OpenAI key in the vault yet/)).toBeInTheDocument();
    expect(screen.getByText(/permission you do not hold/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
  });

  it("says nothing about permissions to somebody who has them", async () => {
    mount();
    await pickProvider("OpenAI");

    expect(screen.queryByText(/permission you do not hold/)).toBeNull();
  });

  it("leaves a keyless provider submittable without secrets:edit", async () => {
    // The gate is about writing to the vault, not about the form: an Ollama
    // profile needs no key at all, and refusing it here would take away
    // something `connections:manage` really does allow.
    state.permissions = [];
    state.purposes = [...state.purposes, purpose("ollama", "Ollama")];
    state.catalog = [
      ...state.catalog,
      capabilities("ollama", "Ollama", { supports_base_url: true, keyless: true }),
    ];
    mount();
    await pickProvider("Ollama");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
    await userEvent.type(screen.getByLabelText("Endpoint"), "http://localhost:11434/v1");

    expect(screen.getByRole("button", { name: "Add model" })).toBeEnabled();
  });
});

describe("a model server the organization runs itself", () => {
  it("asks Ollama for its endpoint and never for a key", async () => {
    state.purposes = [...state.purposes, purpose("ollama", "Ollama")];
    state.catalog = [
      ...state.catalog,
      capabilities("ollama", "Ollama", {
        supports_base_url: true,
        keyless: true,
        requires_base_url: true,
      }),
    ];
    mount();
    await pickProvider("Ollama");
    expect(screen.getByLabelText("Endpoint")).toHaveAttribute(
      "placeholder",
      "http://localhost:11434/v1",
    );
    expect(screen.queryByText(/No Ollama key in the vault yet/)).toBeNull();
    // Its model is typed by hand: a Load button that waits for a key Ollama
    // never has could not be pressed.
    await userEvent.type(screen.getByLabelText("Endpoint"), "http://ollama:11434/v1");
    expect(screen.queryByRole("button", { name: "Load models" })).toBeNull();
  });

  it("offers a LiteLLM proxy an optional key, for a proxy that checks one", async () => {
    state.purposes = [...state.purposes, purpose("litellm", "LiteLLM proxy")];
    state.catalog = [
      ...state.catalog,
      capabilities("litellm", "LiteLLM proxy", {
        supports_base_url: true,
        keyless: true,
        requires_base_url: true,
      }),
    ];
    mount();
    await pickProvider("LiteLLM proxy");
    expect(screen.getByText(/Only if your LiteLLM proxy checks a key/)).toBeVisible();
    expect(screen.queryByText(/No LiteLLM proxy key in the vault yet/)).toBeNull();
  });
});

describe("pointing a model somewhere other than the provider's own API", () => {
  /**
   * The feature existed in pieces and was reachable from nowhere: the catalog said
   * which providers accept an endpoint, the service validated one, the resolver
   * knew how to pass one to the SDK - and this form never asked. So Ollama and a
   * LiteLLM proxy were documented providers nobody could configure.
   *
   * Both rules below are the API's. A form that guesses differently offers a
   * submit the API refuses, which is the worst of both.
   */

  it("offers an endpoint only where the SDK reads one", async () => {
    mount();
    await pickProvider("OpenAI");
    expect(screen.getByLabelText("Endpoint")).toBeInTheDocument();
  });

  it("offers none for a provider that would ignore it", async () => {
    // Storing one would look configured and change nothing about where the
    // request went, which is worse than not offering it at all.
    state.purposes.push(purpose("groq", "Groq"));
    state.catalog.push(capabilities("groq", "Groq"));
    mount();
    await pickProvider("Groq");
    expect(screen.queryByLabelText("Endpoint")).toBeNull();
  });

  it("sends the endpoint with the profile", async () => {
    state.secrets = [secret()];
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
    await userEvent.type(screen.getByLabelText("Endpoint"), "https://gateway.acme/v1");
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ base_url: "https://gateway.acme/v1" }),
    );
  });

  it("leaves a listing-refused id alone on an endpoint of the reader's", async () => {
    // The listing is the provider's own API; an OpenAI-compatible server may
    // serve a chat model under the same id (#2487).
    state.secrets = [secret()];
    state.refused = ["whisper-1"];
    const { onCreated } = mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "whisper-1");
    await userEvent.click(screen.getByText("not in the list"));
    await userEvent.type(screen.getByLabelText("Endpoint"), "http://vllm:8000/v1");
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ model: "whisper-1", base_url: "http://vllm:8000/v1" }),
    );
    expect(onCreated).toHaveBeenCalledWith({ id: "p-1" });
  });

  it("sends null when it was left empty, not an empty string", async () => {
    // The API distinguishes "the provider's own API" from a field somebody
    // cleared, and "" is neither of those things.
    state.secrets = [secret()];
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ base_url: null }),
    );
  });

  it("lets a keyless provider be submitted with an endpoint and no key", async () => {
    // The case the whole feature is for. There is no Ollama key in the vault and
    // there should not need to be: a model server on this network authenticates
    // nothing.
    state.purposes = [...state.purposes, purpose("ollama", "Ollama")];
    state.catalog = [
      ...state.catalog,
      capabilities("ollama", "Ollama", { supports_base_url: true, keyless: true }),
    ];
    mount();
    await pickProvider("Ollama");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
    await userEvent.type(screen.getByLabelText("Endpoint"), "http://localhost:11434/v1");
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ secret_id: null, base_url: "http://localhost:11434/v1" }),
    );
  });

  it("refuses to submit a keyless provider with neither a key nor an endpoint", async () => {
    // `keyless` alone does not make a model runnable: without an endpoint there is
    // nowhere to send the request. The service refuses this, so the form must not
    // offer it.
    state.purposes = [...state.purposes, purpose("ollama", "Ollama")];
    state.catalog = [
      ...state.catalog,
      capabilities("ollama", "Ollama", { supports_base_url: true, keyless: true }),
    ];
    mount();
    await pickProvider("Ollama");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
  });

  it("says the key still authenticates, for a provider that needs one", async () => {
    // The other half of the endpoint field, and the more common one: Anthropic,
    // Google, xAI and four others accept a gateway URL and still require a key.
    // Both earlier cases here are keyless, so this branch went untested - the
    // coverage gate is what noticed.
    state.purposes = [...state.purposes, purpose("anthropic", "Anthropic")];
    state.catalog = [
      ...state.catalog,
      capabilities("anthropic", "Anthropic", { supports_base_url: true, keyless: false }),
    ];
    mount();
    await pickProvider("Anthropic");

    expect(screen.getByLabelText("Endpoint")).toHaveAttribute(
      "placeholder",
      expect.stringContaining("provider's own API"),
    );
    expect(screen.getByText(/key is still what authenticates/)).toBeInTheDocument();
  });

  it("keeps the key required for such a provider, endpoint or not", async () => {
    // `keyless` is what makes a key optional, not `supports_base_url`. Anthropic
    // behind a gateway still authenticates with a key, and the service refuses a
    // profile without one - so the form must not offer the submit.
    state.purposes = [...state.purposes, purpose("anthropic", "Anthropic")];
    state.catalog = [
      ...state.catalog,
      capabilities("anthropic", "Anthropic", { supports_base_url: true, keyless: false }),
    ];
    mount();
    await pickProvider("Anthropic");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
    await userEvent.type(screen.getByLabelText("Endpoint"), "https://gateway.acme/v1");

    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
  });

  /**
   * The half of the refusal that says *which box to fix*.
   *
   * `validate_endpoint_url` answers `details.fields` against `base_url` (#891),
   * and this is where that stops being a sentence floating under the model id -
   * an operator who mistyped a gateway address is looking at the field that
   * holds it.
   */
  function refusedEndpoint(message: string) {
    return new ApiError(400, message, {
      error: {
        code: "BAD_REQUEST",
        message,
        details: { fields: [{ field: "base_url", message }] },
      },
    });
  }

  async function submitWithEndpoint(url: string) {
    state.secrets = [secret()];
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
    await userEvent.type(screen.getByLabelText("Endpoint"), url);
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
  }

  it("marks the endpoint the server refused, and says why on it", async () => {
    const message = "A model endpoint must be an http or https URL";
    state.createProfile = {
      mutateAsync: vi.fn().mockRejectedValue(refusedEndpoint(message)),
      isPending: false,
    };

    await submitWithEndpoint("ftp://models.example");

    const endpoint = screen.getByLabelText("Endpoint");
    expect(endpoint).toHaveAttribute("aria-invalid", "true");
    expect(endpoint).toHaveAccessibleDescription(message);
  });

  it("clears the mark as soon as the endpoint changes", async () => {
    // The verdict was about the value that was sent; leaving it on a field
    // somebody has since corrected is a form arguing with itself.
    state.createProfile = {
      mutateAsync: vi
        .fn()
        .mockRejectedValue(refusedEndpoint("A model endpoint must include a host")),
      isPending: false,
    };

    await submitWithEndpoint("http://");
    await userEvent.type(screen.getByLabelText("Endpoint"), "gateway.acme/v1");

    expect(screen.getByLabelText("Endpoint")).not.toHaveAttribute("aria-invalid", "true");
  });

  it("leaves a refusal about no field of this form where it can still be read", async () => {
    // A permission is not a typo in a box. `submitFailure` hands back what it
    // could not place rather than guessing at one, and the line above the
    // button is where that lands.
    const message = "Missing required permission: connections:manage";
    state.createProfile = {
      mutateAsync: vi.fn().mockRejectedValue(
        new ApiError(403, message, {
          error: {
            code: "AUTHORIZATION_ERROR",
            message,
            details: { permission: "connections:manage" },
          },
        }),
      ),
      isPending: false,
    };

    await submitWithEndpoint("https://gateway.acme/v1");

    expect(screen.getByText(message)).toBeInTheDocument();
    expect(screen.getByLabelText("Endpoint")).not.toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Model")).not.toHaveAttribute("aria-invalid", "true");
  });
});

/**
 * The other two refusals this endpoint gives, and the one that used to post the
 * caller's own submission back.
 *
 * A bare OpenRouter id answered `details={"model": model}` - the rejected id in
 * a response body and in the log line beside it - and "this provider is keyless
 * so it needs an endpoint" and "this provider needs a key" both answered
 * `details={"provider": provider}`, which names neither of the fields they are
 * about. All three name one now, so all three mark something (#898).
 */
describe("the two refusals that named a provider and the one that named a value", () => {
  function refused(field: string, message: string): ApiError {
    return new ApiError(400, message, {
      error: { code: "BAD_REQUEST", message, details: { fields: [{ field, message }] } },
    });
  }

  function refusedWith(error: ApiError) {
    state.createProfile = { mutateAsync: vi.fn().mockRejectedValue(error), isPending: false };
  }

  /** OpenRouter, with a key stored and an id the form's own check allows. */
  async function submitOpenRouterId(id: string) {
    state.secrets = [secret({ purpose: "openrouter" })];
    state.models = [];
    mount();
    await pickProvider("OpenRouter");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), id);
    await userEvent.click(screen.getByText("not in the list"));
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
  }

  it("marks the model id, and says why on it", async () => {
    // The form's own check copies this rule and only catches the missing slash;
    // the server's is the one that decides. Where they disagree the answer still
    // has to reach the box somebody can fix - and a mark with no reason attached
    // announces "invalid" to a screen reader and nothing else.
    const message = "OpenRouter model ids are namespaced, e.g. 'openai/gpt-4.1'";
    refusedWith(refused("model", message));

    await submitOpenRouterId("openai/gpt-5");

    const field = screen.getByLabelText("Model");
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveAccessibleDescription(message);
  });

  it("clears that mark as soon as the id changes", async () => {
    refusedWith(refused("model", "OpenRouter model ids are namespaced, e.g. 'openai/gpt-4.1'"));

    await submitOpenRouterId("openai/gpt-5");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "anthropic/claude-opus-5");
    await userEvent.click(screen.getByText("not in the list"));

    expect(screen.getByLabelText("Model")).not.toHaveAttribute("aria-invalid", "true");
  });

  it("marks the endpoint when a keyless provider has nothing to reach", async () => {
    // `keyless` alone does not make a model runnable, and this is the refusal
    // that says so. Under the model id it reads as a problem with the model,
    // which is the one thing it is not.
    const message = "Ollama runs without a key, so it needs an endpoint to reach";
    state.purposes = [...state.purposes, purpose("ollama", "Ollama")];
    state.catalog = [
      ...state.catalog,
      capabilities("ollama", "Ollama", { supports_base_url: true, keyless: true }),
    ];
    refusedWith(refused("base_url", message));
    mount();
    await pickProvider("Ollama");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
    await userEvent.type(screen.getByLabelText("Endpoint"), "http://localhost:11434/v1");

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(screen.getByLabelText("Endpoint")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Model")).not.toHaveAttribute("aria-invalid", "true");
  });

  it("says the key is what is missing, beside the key", async () => {
    // There is no control to mark: the server refuses `secret_id` for being
    // null, which is the state in which that block is a sentence rather than a
    // select.
    const message = "OpenAI needs a key. Store one in the vault, then add the model";
    state.secrets = [secret()];
    refusedWith(refused("secret_id", message));
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(screen.getByText(message)).toBeInTheDocument();
    expect(screen.getByLabelText("Model")).not.toHaveAttribute("aria-invalid", "true");
  });

  it("forgets that refusal once another key is chosen", async () => {
    // A sentence saying the key is missing, still there under the key somebody
    // has just picked, accuses the current value. The key is chosen in two
    // places and both have to forget it.
    const message = "OpenAI needs a key. Store one in the vault, then add the model";
    state.secrets = [secret(), secret({ id: "s-2", name: "OpenAI staging", hint: "9999" })];
    refusedWith(refused("secret_id", message));
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(screen.getByText(message)).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(screen.getByRole("option", { name: /OpenAI staging/ }));

    expect(screen.queryByText(message)).toBeNull();
  });

  it("forgets it for a key stored inline, too", async () => {
    // The other way in, and the one the panel exists for: `InlineSecret` hands
    // back a new id and nothing else on the form changes, so a refusal cleared
    // only by the selector would survive storing the very key it asked for.
    // There is no selector here at all - the form offers one only once a key
    // exists, which is exactly when this refusal cannot happen.
    const message = "OpenAI needs a key. Store one in the vault, then add the model";
    state.secrets = [];
    refusedWith(refused("secret_id", message));
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
    await userEvent.type(screen.getByLabelText("Endpoint"), "http://localhost:11434/v1");
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(screen.getByText(message)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Store a key" }));

    expect(screen.queryByText(message)).toBeNull();
  });
});

describe("choosing which of OpenAI's APIs a model's requests go to", () => {
  /**
   * OpenAI's newest models are served on Responses only and answer Chat
   * Completions with a 400, while most OpenAI-compatible servers implement only
   * Chat Completions. Neither default is right everywhere, so the form shows the
   * one it would use and lets it be changed.
   */

  async function fillOpenAi() {
    state.secrets = [secret()];
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
  }

  async function pickApi(name: string) {
    await userEvent.click(screen.getByLabelText("API"));
    await userEvent.click(screen.getByRole("option", { name }));
  }

  function sent() {
    return state.createProfile.mutateAsync.mock.calls.at(-1)?.[0];
  }

  it("is offered only where the provider serves both", async () => {
    mount();
    await pickProvider("OpenRouter");
    expect(screen.queryByLabelText("API")).toBeNull();
  });

  it("sends none for a provider that serves one", async () => {
    state.secrets = [secret({ purpose: "openrouter" })];
    state.models = [];
    mount();
    await pickProvider("OpenRouter");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "openai/gpt-5");
    await userEvent.click(screen.getByText("not in the list"));
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(sent()).toEqual(expect.objectContaining({ api: null }));
  });

  it("starts on Responses for the provider's own endpoint, and sends it", async () => {
    await fillOpenAi();
    expect(screen.getByLabelText("API")).toHaveTextContent("Responses");

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(sent()).toEqual(expect.objectContaining({ api: "responses" }));
  });

  it("follows an endpoint to Chat Completions", async () => {
    await fillOpenAi();
    await userEvent.type(screen.getByLabelText("Endpoint"), "http://vllm:8000/v1");
    expect(screen.getByLabelText("API")).toHaveTextContent("Chat Completions");

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(sent()).toEqual(
      expect.objectContaining({ base_url: "http://vllm:8000/v1", api: "chat" }),
    );
  });

  it("keeps a choice somebody made over the endpoint's default", async () => {
    // A regional OpenAI endpoint is an endpoint that serves Responses.
    await fillOpenAi();
    await userEvent.type(screen.getByLabelText("Endpoint"), "https://eu.api.openai.com/v1");
    await pickApi("Responses");

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(sent()).toEqual(expect.objectContaining({ api: "responses" }));
  });

  it("keeps that choice while the endpoint is still being edited", async () => {
    await fillOpenAi();
    await userEvent.type(screen.getByLabelText("Endpoint"), "https://eu.api.openai.com");
    await pickApi("Responses");
    await userEvent.type(screen.getByLabelText("Endpoint"), "/v1");

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(sent()).toEqual(expect.objectContaining({ api: "responses" }));
  });

  it("forgets that choice when the provider changes", async () => {
    state.catalog = [
      capabilities("openai", "OpenAI", OPENAI_CAPABILITIES),
      capabilities("azure", "Azure OpenAI", { apis: ["responses", "chat"], native_api: "chat" }),
    ];
    state.purposes = [purpose("openai", "OpenAI"), purpose("azure", "Azure OpenAI")];
    mount();
    await pickProvider("^OpenAI");
    // With an endpoint OpenAI starts on Chat, so Responses is a real choice - and
    // the opposite of Azure's default, so carrying it across would show.
    await userEvent.type(screen.getByLabelText("Endpoint"), "https://eu.api.openai.com/v1");
    await pickApi("Responses");
    await pickProvider("Azure OpenAI");

    expect(screen.getByLabelText("API")).toHaveTextContent("Chat Completions");
    // Azure's Responses API depends on the key's api_version, so its hint says so.
    expect(screen.getByText(/recent api_version on the Azure key/)).toBeInTheDocument();
  });

  it("offers Google's Interactions API only when asked for, and sends it", async () => {
    state.purposes = [...state.purposes, purpose("google", "Google Gemini")];
    state.catalog = [
      ...state.catalog,
      capabilities("google", "Google Gemini", {
        apis: ["chat", "interactions", "decisions"],
        native_api: null,
      }),
    ];
    state.secrets = [secret({ purpose: "google" })];
    state.models = [{ id: "gemini-3-flash", name: "Gemini 3 Flash" }];
    mount();
    await pickProvider("Google Gemini");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /Gemini 3 Flash/ }));

    expect(screen.getByLabelText("API")).toHaveTextContent("Standard generation");
    expect(screen.getByText(/full conversation with store=false/)).toBeInTheDocument();
    await pickApi("Interactions API");

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(sent()).toEqual(expect.objectContaining({ provider: "google", api: "interactions" }));
  });
});

describe("choosing where a Stav model's requests run", () => {
  /**
   * Stav takes a region on every request. The form shows it only for a
   * provider whose catalog entry lists regions, starts on the first (EU), and
   * sends the choice.
   */
  async function fillStav() {
    state.purposes = [...state.purposes, purpose("stav", "Stav.ai")];
    state.catalog = [
      ...state.catalog,
      capabilities("stav", "Stav.ai", {
        supports_base_url: true,
        apis: ["responses", "chat"],
        native_api: "chat",
        regions: ["eu", "eea", "global"],
        api_from_model: true,
      }),
    ];
    state.secrets = [secret({ id: "s-stav", name: "Stav", purpose: "stav" })];
    state.models = [
      { id: "mistralai/mistral-small-4", name: "Mistral Small 4", apis: ["chat", "responses"] },
      { id: "openai/o3-pro", name: "o3-pro", apis: ["responses"] },
    ];
    mount();
    await pickProvider("Stav.ai");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /Mistral Small 4/ }));
  }

  function sent() {
    return state.createProfile.mutateAsync.mock.calls.at(-1)?.[0];
  }

  it("is not offered for a provider without regions", async () => {
    mount();
    await pickProvider("OpenAI");
    expect(screen.queryByLabelText("Region")).toBeNull();
  });

  it("starts in the EU and sends it", async () => {
    await fillStav();
    expect(screen.getByLabelText("Region")).toHaveTextContent("EU only");

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(sent()).toEqual(expect.objectContaining({ provider: "stav", region: "eu" }));
  });

  it("sends the region somebody picked", async () => {
    await fillStav();
    await userEvent.click(screen.getByLabelText("Region"));
    await userEvent.click(screen.getByRole("option", { name: "Global" }));

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(sent()).toEqual(expect.objectContaining({ region: "global" }));
  });

  it("lists Stav's models at the endpoint the profile names", async () => {
    await fillStav();
    await userEvent.type(screen.getByLabelText("Endpoint"), "https://staging-api.stav.ai/v1/");

    expect(listingRequests).toHaveBeenLastCalledWith(
      "stav",
      "https://staging-api.stav.ai/v1",
      "s-stav",
      false,
    );
  });

  it("lists only the models a run in the chosen region may use (#3526)", async () => {
    await fillStav();
    expect(listingRegions).toHaveBeenLastCalledWith("eu");

    await userEvent.click(screen.getByLabelText("Region"));
    await userEvent.click(screen.getByRole("option", { name: "Global" }));
    expect(listingRegions).toHaveBeenLastCalledWith("global");
  });

  it("opens a Stav model stored with no region as unchanged", async () => {
    // A profile written with no region runs in the default one, which is where
    // the form starts - so it is the model in use, not an edit of it.
    state.purposes = [...state.purposes, purpose("stav", "Stav.ai")];
    state.catalog = [
      ...state.catalog,
      capabilities("stav", "Stav.ai", {
        supports_base_url: true,
        apis: ["responses", "chat"],
        native_api: "chat",
        regions: ["eu", "eea", "global"],
      }),
    ];
    state.secrets = [secret({ id: "s-stav", name: "Stav", purpose: "stav" })];
    mount({
      selected: {
        id: "p-stav",
        label: "Stav · mistralai/mistral-small-4",
        provider: "stav",
        model: "mistralai/mistral-small-4",
        secret_id: "s-stav",
        api: "chat",
        region: null,
        params: {},
        fallback_profile_ids: [],
      } as Parameters<typeof AddModel>[0]["selected"],
    });

    expect(screen.getByLabelText("Region")).toHaveTextContent("EU only");
    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();
  });

  it("asks no API question; the model's listing answers it", async () => {
    await fillStav();
    expect(screen.queryByLabelText("API")).toBeNull();
    expect(screen.getByText("Chat Completions, chosen from the model")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(sent()).toEqual(expect.objectContaining({ api: "chat" }));
  });

  it("sends Responses for a model served only there", async () => {
    await fillStav();
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /o3-pro/ }));
    expect(screen.getByText("Responses, chosen from the model")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(sent()).toEqual(expect.objectContaining({ model: "openai/o3-pro", api: "responses" }));
  });

  it.each(["endpoint", "key"] as const)(
    "derives the API when a Stav model changes %s",
    async (connection) => {
      state.purposes = [...state.purposes, purpose("stav", "Stav.ai")];
      state.catalog = [
        ...state.catalog,
        capabilities("stav", "Stav.ai", {
          supports_base_url: true,
          apis: ["responses", "chat"],
          native_api: "chat",
          regions: ["eu", "eea", "global"],
          api_from_model: true,
        }),
      ];
      state.secrets = [
        secret({ id: "s-stav", name: "Stav", purpose: "stav" }),
        secret({ id: "s-other", name: "Other Stav", purpose: "stav" }),
      ];
      state.models = [{ id: "vendor/model", name: "Model", apis: ["responses"] }];
      mount({
        selected: {
          id: "p-stav",
          label: "Existing Stav",
          provider: "stav",
          model: "vendor/model",
          secret_id: "s-stav",
          api: "chat",
          region: "eu",
          params: {},
          fallback_profile_ids: [],
        } as Parameters<typeof AddModel>[0]["selected"],
      });
      if (connection === "endpoint") {
        await userEvent.type(screen.getByLabelText("Endpoint"), "https://other.stav.example/v1");
      } else {
        await userEvent.click(screen.getByLabelText("Key"));
        await userEvent.click(screen.getByRole("option", { name: /Other Stav/ }));
      }
      expect(screen.getByText("Responses, chosen from the model")).toBeInTheDocument();
      if (connection === "endpoint") {
        await userEvent.click(screen.getByRole("button", { name: "Add separate model" }));
        expect(sent()).toEqual(
          expect.objectContaining({ api: "responses", base_url: "https://other.stav.example/v1" }),
        );
      } else {
        await userEvent.click(screen.getByRole("button", { name: "Update model" }));
        expect(state.updateProfile.mutateAsync).toHaveBeenCalledWith(
          expect.objectContaining({
            changes: expect.objectContaining({ api: "responses", secret_id: "s-other" }),
          }),
        );
      }
    },
  );

  it("does not claim the model chose an API it did not", async () => {
    state.purposes = [...state.purposes, purpose("stav", "Stav.ai")];
    state.catalog = [
      ...state.catalog,
      capabilities("stav", "Stav.ai", {
        supports_base_url: true,
        apis: ["responses", "chat"],
        native_api: "chat",
        regions: ["eu", "eea", "global"],
        api_from_model: true,
      }),
    ];
    state.secrets = [secret({ id: "s-stav", name: "Stav", purpose: "stav" })];
    state.models = [
      { id: "mistralai/mistral-small-4", name: "Mistral Small 4", apis: ["chat", "responses"] },
    ];
    mount({
      selected: {
        id: "p-forced",
        label: "Stav.ai · mistralai/mistral-small-4",
        provider: "stav",
        model: "mistralai/mistral-small-4",
        secret_id: "s-stav",
        api: "responses",
        region: "eu",
        params: {},
        fallback_profile_ids: [],
      } as Parameters<typeof AddModel>[0]["selected"],
    });
    expect(screen.getByText("Responses, set on this model")).toBeInTheDocument();
  });

  it("sends no region for a provider without one", async () => {
    state.secrets = [secret()];
    mount();
    await pickProvider("OpenAI");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(sent()).not.toHaveProperty("region");
  });
});

describe("a provider nobody can type a key for", () => {
  it("offers a ChatGPT sign-in where a key field would be, and runs on what it stores", async () => {
    // A key field here would take a token the person does not have: the
    // credential is an OAuth grant, and only a sign-in produces one.
    state.purposes = [
      { ...purpose("openai_codex", "ChatGPT (Codex subscription)"), kind: "openai_codex" },
    ];
    state.catalog = [
      capabilities("openai_codex", "ChatGPT (Codex subscription)", { secret_kind: "openai_codex" }),
    ];
    const { onCreated } = mount();
    await pickProvider("ChatGPT");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /gpt-5/i }));

    expect(screen.queryByRole("button", { name: "Store a key" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Sign in instead" }));
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ provider: "openai_codex", secret_id: "s-chatgpt" }),
    );
    expect(onCreated).toHaveBeenCalled();
  });
});

describe("the model the agent is already on", () => {
  /** The profile shape this form is handed, and the row the organization has for it. */
  /** An OpenAI-compatible gateway that authenticates nothing: no key, on purpose. */
  function selfHosted() {
    return inUse({
      provider: "openai",
      model: "gpt-5",
      secret_id: null,
      base_url: "http://gw/v1",
      api: "chat",
    });
  }

  function inUse(overrides: Record<string, unknown> = {}) {
    return {
      id: "p-1",
      label: "OpenRouter · openai/gpt-5.5",
      provider: "openrouter",
      model: "openai/gpt-5.5",
      secret_id: "s-1",
      params: {},
      fallback_profile_ids: [],
      ...overrides,
    } as Parameters<typeof AddModel>[0]["selected"];
  }

  it.each(["create", "update"])(
    "refuses invalid generation limits before %s",
    async (operation) => {
      state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
      state.models = [{ id: "openai/gpt-5.5", name: "Current model" }];
      render(
        <AddModel
          selected={operation === "update" ? inUse({ params: { max_tokens: 6144 } }) : undefined}
          generationSettings
          onCreated={vi.fn()}
        />,
      );
      if (operation === "create") {
        await userEvent.click(screen.getByLabelText("Model"));
        await userEvent.click(screen.getByRole("option", { name: /Current model/ }));
      }
      await userEvent.click(screen.getByRole("button", { name: "Profile settings" }));
      const tokens = screen.getByLabelText("Max tokens");
      await userEvent.clear(tokens);
      await userEvent.type(tokens, "0");
      await userEvent.click(
        screen.getByRole("button", { name: operation === "update" ? "Update model" : "Add model" }),
      );
      expect(state.updateProfile.mutateAsync).not.toHaveBeenCalled();
      expect(state.createProfile.mutateAsync).not.toHaveBeenCalled();
    },
  );

  it("resets defaults for another model and restores the saved defaults when returning", async () => {
    state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
    state.models = [
      { id: "openai/gpt-5.5", name: "Current model" },
      { id: "openai/gpt-5", name: "Alternate model" },
    ];
    const created = vi.fn();
    const { rerender } = render(
      <AddModel
        selected={inUse({ params: { thinking: "low" } })}
        generationSettings
        onCreated={created}
      />,
    );
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /Current model/ }));
    await userEvent.click(screen.getByRole("button", { name: "Profile settings" }));
    expect(screen.getByLabelText("Reasoning effort")).toHaveTextContent("low");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /Alternate model/ }));
    expect(screen.getByLabelText("Reasoning effort")).toHaveTextContent("Provider default");
    rerender(
      <AddModel
        selected={inUse({ params: { thinking: "high" } })}
        generationSettings
        onCreated={created}
      />,
    );
    expect(screen.getByLabelText("Reasoning effort")).toHaveTextContent("Provider default");
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /Current model/ }));
    expect(screen.getByLabelText("Reasoning effort")).toHaveTextContent("high");
  });

  it("does not offer Update model for a saved model whose API the form does not ask", () => {
    // OpenRouter stores "chat" though it offers no API to choose; the untouched form
    // read null and offered Update model with nothing changed.
    state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
    render(<AddModel selected={inUse({ api: "chat" })} onCreated={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();
  });

  it("does not treat reordered JSONB model defaults as unsaved changes", () => {
    state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
    const created = vi.fn();
    const { rerender } = render(
      <AddModel
        selected={inUse({ params: { thinking: "low", max_tokens: 6144 } })}
        generationSettings
        onCreated={created}
      />,
    );
    rerender(
      <AddModel
        selected={inUse({ params: { max_tokens: 6144, thinking: "low" } })}
        generationSettings
        onCreated={created}
      />,
    );
    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();
  });

  it.each([false, true])(
    "refreshes saved defaults while preserving a dirty form (%s)",
    async (dirty) => {
      state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
      const created = vi.fn();
      const { rerender } = render(
        <AddModel
          selected={inUse({ params: { thinking: "low" } })}
          generationSettings
          onCreated={created}
        />,
      );
      await userEvent.click(screen.getByRole("button", { name: "Profile settings" }));
      if (dirty) {
        await userEvent.click(screen.getByLabelText("Reasoning effort"));
        await userEvent.click(screen.getByRole("option", { name: "medium" }));
      }
      rerender(
        <AddModel
          selected={inUse({ params: { thinking: "high" } })}
          generationSettings
          onCreated={created}
        />,
      );
      expect(screen.getByLabelText("Reasoning effort")).toHaveTextContent(
        dirty ? "medium" : "high",
      );
      expect(state.updateProfile.mutateAsync).not.toHaveBeenCalled();
    },
  );

  it("edits and reloads background generation defaults only after saving the model", async () => {
    state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
    const selected = inUse({
      params: { thinking: "low", max_tokens: 6144, vendor_option: "keep" },
    });
    const { unmount } = render(
      <AddModel selected={selected} generationSettings onCreated={vi.fn()} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Profile settings" }));
    expect(screen.getByLabelText("Reasoning effort")).toHaveTextContent("low");
    await userEvent.click(screen.getByLabelText("Reasoning effort"));
    await userEvent.click(screen.getByRole("option", { name: "high" }));
    expect(state.updateProfile.mutateAsync).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Update model" }));
    expect(state.updateProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        id: "p-1",
        changes: expect.objectContaining({
          params: { thinking: "high", max_tokens: 6144, vendor_option: "keep" },
        }),
      }),
    );
    expect(state.createProfile.mutateAsync).not.toHaveBeenCalled();
    unmount();
    render(
      <AddModel
        selected={inUse({ params: { thinking: "high", max_tokens: 6144, vendor_option: "keep" } })}
        generationSettings
        onCreated={vi.fn()}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Profile settings" }));
    expect(screen.getByLabelText("Reasoning effort")).toHaveTextContent("high");
    expect(screen.getByLabelText("Max tokens")).toHaveValue(6144);
    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();
  });

  it("keeps the active model visible while folding connection details and retaining endpoint edits", async () => {
    state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
    state.catalog = [capabilities("openrouter", "OpenRouter", { supports_base_url: true })];
    mount({ selected: inUse(), collapseConnection: true });
    expect(screen.getByLabelText("Provider")).toHaveTextContent("OpenRouter");
    expect(screen.getByLabelText("Model")).toHaveTextContent("openai/gpt-5.5");
    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Endpoint")).toBeNull();
    await userEvent.click(
      screen.getByRole("button", { name: "Connection settings · OpenRouter · Default API" }),
    );
    const endpoint = screen.getByLabelText("Endpoint");
    await userEvent.type(endpoint, "https://router.example/v1");
    await userEvent.click(
      screen.getByRole("button", { name: "Connection settings · OpenRouter · Custom endpoint" }),
    );
    expect(endpoint).not.toBeVisible();
    await userEvent.click(
      screen.getByRole("button", { name: "Connection settings · OpenRouter · Custom endpoint" }),
    );
    expect(endpoint).toHaveValue("https://router.example/v1");
  });

  it("does not open connection settings while the keys load", () => {
    state.loadingKeys = true;
    const view = render(<AddModel onCreated={vi.fn()} selected={inUse()} collapseConnection />);
    const fold = () => screen.getByRole("button", { name: /Connection settings/ });
    expect(fold()).toHaveAttribute("aria-expanded", "false");

    state.loadingKeys = false;
    state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
    view.rerender(<AddModel onCreated={vi.fn()} selected={inUse()} collapseConnection />);
    expect(fold()).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByLabelText("Endpoint")).toBeNull();
  });

  it("keeps connection settings it opened by itself open until they are closed", async () => {
    state.loadingKeys = true;
    const view = render(<AddModel onCreated={vi.fn()} selected={inUse()} collapseConnection />);
    const fold = () => screen.getByRole("button", { name: /Connection settings/ });

    state.loadingKeys = false;
    view.rerender(<AddModel onCreated={vi.fn()} selected={inUse()} collapseConnection />);
    expect(fold()).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByLabelText("Endpoint")).toBeVisible();

    state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
    view.rerender(<AddModel onCreated={vi.fn()} selected={inUse()} collapseConnection />);
    expect(fold()).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByLabelText("Endpoint")).toBeVisible();

    await userEvent.click(fold());
    expect(fold()).toHaveAttribute("aria-expanded", "false");
  });

  it("reveals missing authorization even when connection details were requested collapsed", () => {
    state.secrets = [];
    mount({ selected: inUse(), collapseConnection: true });
    expect(screen.getByRole("button", { name: /Connection settings/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByText(/No OpenRouter key/)).toBeVisible();
  });

  it("is what the two fields start on", async () => {
    // The panel used to answer "which model" in a line above the form and ask it in
    // the form, which are the same question - so the fields said "Choose a provider"
    // over a line naming the provider.
    state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
    mount({ selected: inUse() });

    expect(screen.getByLabelText("Provider")).toHaveTextContent("OpenRouter");
    // The model control is a combobox button whose text *is* the value - it is a
    // list this deployment may not have, plus whatever somebody types.
    expect(screen.getByLabelText("Model")).toHaveTextContent("openai/gpt-5.5");
  });

  it("keeps an unchanged profile free of redundant status and save actions", async () => {
    // What makes pre-filling the form safe. Without it, opening the panel and
    // pressing the button would create a duplicate profile every time - and the
    // "Use this model" that replaced that selected the model already selected.
    state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
    mount({ selected: inUse() });

    expect(screen.queryByText("In use")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add model" })).not.toBeInTheDocument();
  });

  it("updates the model in place once an endpoint has been typed", async () => {
    // Reusing here would select the old profile and throw away the endpoint
    // somebody had just entered; adding a second profile under the same derived
    // name was refused as a duplicate (#2478). It is an edit of this model.
    state.secrets = [secret({ id: "s-1", purpose: "openai", name: "OpenAI prod" })];
    const { onCreated } = mount({
      selected: inUse({ provider: "openai", model: "gpt-5", base_url: null, api: "responses" }),
    });

    await userEvent.type(screen.getByLabelText("Endpoint"), "http://vllm:8000/v1");
    await userEvent.click(screen.getByRole("button", { name: "Update model" }));

    expect(screen.queryByRole("button", { name: "Add model" })).not.toBeInTheDocument();
    expect(state.updateProfile.mutateAsync).toHaveBeenCalledWith({
      id: "p-1",
      changes: { secret_id: "s-1", base_url: "http://vllm:8000/v1", api: "chat" },
    });
    expect(state.createProfile.mutateAsync).not.toHaveBeenCalled();
    // The same profile: there is nothing new to select.
    expect(onCreated).not.toHaveBeenCalled();
  });

  it("says which of the two things the button will do", async () => {
    // "Add model" under a form pre-filled with the model in use is a button that
    // reads as making a copy. Touch anything and it is creating one again - which is
    // the narrowing that matters: a form carrying a name or an endpoint somebody
    // typed is making something new whatever its first two fields say.
    state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
    mount({ selected: inUse() });
    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Profile settings" }));
    await userEvent.type(screen.getByLabelText("Name"), "the cheap one");

    expect(screen.getByRole("button", { name: "Add model" })).toBeInTheDocument();
  });

  it("starts on the API the model in use stored, and is unchanged on it", async () => {
    state.secrets = [secret({ id: "s-1", purpose: "openai", name: "OpenAI prod" })];
    mount({
      selected: inUse({ provider: "openai", model: "gpt-5", base_url: null, api: "chat" }),
    });

    expect(screen.getByLabelText("API")).toHaveTextContent("Chat Completions");
    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();
  });

  it("updates rather than reuses once another API has been picked", async () => {
    state.secrets = [secret({ id: "s-1", purpose: "openai", name: "OpenAI prod" })];
    mount({
      selected: inUse({ provider: "openai", model: "gpt-5", base_url: null, api: "chat" }),
    });

    await userEvent.click(screen.getByLabelText("API"));
    await userEvent.click(screen.getByRole("option", { name: "Responses" }));

    expect(screen.getByRole("button", { name: "Update model" })).toBeInTheDocument();
  });

  it("leaves the stored API behind once the endpoint changes", async () => {
    // Pointing the model in use at a vLLM must not carry Responses there with it.
    state.secrets = [secret({ id: "s-1", purpose: "openai", name: "OpenAI prod" })];
    mount({
      selected: inUse({ provider: "openai", model: "gpt-5", base_url: null, api: "responses" }),
    });

    await userEvent.type(screen.getByLabelText("Endpoint"), "http://vllm:8000/v1");

    expect(screen.getByLabelText("API")).toHaveTextContent("Chat Completions");
  });

  it("moves the model to a different key in place", async () => {
    // The key is part of "changed" too: an organization with two keys for one
    // provider can re-point a model at the other, and reusing here would select
    // the old profile with the old key and drop the one just picked. Saved on
    // the same profile, so every agent on it moves with it (#2478).
    state.secrets = [
      secret({ id: "s-1", purpose: "openrouter", name: "Router key" }),
      secret({ id: "s-2", purpose: "openrouter", name: "Router key two" }),
    ];
    mount({ selected: inUse({ secret_id: "s-1" }) });
    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(screen.getByRole("option", { name: /Router key two/ }));

    // Said before it is pressed: the change is not this agent's alone.
    expect(
      screen.getByText(/Every agent and job using this model switches with it/),
    ).toHaveTextContent("OpenRouter · openai/gpt-5.5");
    await userEvent.click(screen.getByRole("button", { name: "Update model" }));

    expect(state.updateProfile.mutateAsync).toHaveBeenCalledWith({
      id: "p-1",
      changes: { secret_id: "s-2", base_url: null, api: null },
    });
  });

  it("offers a separate model when the caller cannot rebind a model with custom prices", async () => {
    state.permissions = [Perm.secretsEdit, Perm.secretsCreate];
    state.secrets = [
      secret({ id: "s-1", purpose: "openrouter", name: "Router key" }),
      secret({ id: "s-2", purpose: "openrouter", name: "Router key two" }),
    ];
    mount({
      selected: inUse({ secret_id: "s-1", custom_pricing: { input: "0", output: "0" } }),
    });

    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(screen.getByRole("option", { name: /Router key two/ }));
    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();
    expect(screen.getByText(/Changing the key or endpoint/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Add separate model" }));

    expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ secret_id: "s-2" }),
    );
    expect(state.createProfile.mutateAsync.mock.calls[0]?.[0]).not.toHaveProperty("custom_pricing");
    expect(state.updateProfile.mutateAsync).not.toHaveBeenCalled();
  });

  it("waits for a visible replacement when switching models with a stale binding", async () => {
    state.secrets = [secret({ id: "s-9", purpose: "openrouter", name: "Team key" }), secret()];
    state.models = [{ id: "anthropic/claude-sonnet-4.6", name: "Claude Sonnet 4.6" }];
    mount({
      selected: inUse({ secret_id: "inaccessible" }),
      collapseConnection: true,
      autoSave: true,
    });
    expect(screen.getByLabelText("Key")).toHaveTextContent("Choose a key");
    expect(screen.getByLabelText("Key")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("button", { name: /Connection settings/ })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /Claude Sonnet/ }));
    expect(state.createProfile.mutateAsync).not.toHaveBeenCalled();
    await userEvent.click(screen.getByLabelText("Key"));
    expect(screen.queryByRole("option", { name: /OpenAI prod/ })).toBeNull();
    await userEvent.click(screen.getByRole("option", { name: /Team key/ }));
    await waitFor(() =>
      expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({ secret_id: "s-9", model: "anthropic/claude-sonnet-4.6" }),
      ),
    );
    expect(state.updateProfile.mutateAsync).not.toHaveBeenCalled();
    expect(screen.queryByText(/deleted or can no longer/)).toBeNull();
  });

  it("refreshes the vault when access changes between choosing and saving", async () => {
    state.secrets = [
      secret({ purpose: "openrouter" }),
      secret({ id: "s-2", name: "Team key", purpose: "openrouter" }),
    ];
    state.models = [{ id: "vendor/next", name: "New model" }];
    state.createProfile.mutateAsync.mockRejectedValueOnce(
      new ApiError(400, "Key unavailable", {
        error: { code: "BAD_REQUEST", message: "Key unavailable", details: { secret_id: "s-1" } },
      }),
    );
    mount({ selected: inUse(), collapseConnection: true, autoSave: true });
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /New model/ }));
    await waitFor(() => expect(state.refreshKeys).toHaveBeenCalledOnce());
    expect(screen.getByLabelText("Key")).toHaveTextContent("Choose a key");
    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(screen.getByRole("option", { name: /Team key/ }));
    await waitFor(() =>
      expect(state.createProfile.mutateAsync).toHaveBeenLastCalledWith(
        expect.objectContaining({ secret_id: "s-2" }),
      ),
    );
    expect(state.createProfile.mutateAsync).toHaveBeenCalledTimes(2);
  });

  it("requires confirmation before rebinding a shared model after its key is deleted", async () => {
    state.secrets = [secret({ id: "s-9", purpose: "openrouter", name: "New router key" })];
    mount({ selected: inUse({ secret_id: null, missing_key: true }), autoSave: true });
    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(screen.getByRole("option", { name: /New router key/ }));
    expect(state.updateProfile.mutateAsync).not.toHaveBeenCalled();

    expect(screen.queryByText("In use")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Update model" }));

    expect(state.updateProfile.mutateAsync).toHaveBeenCalledWith({
      id: "p-1",
      changes: { secret_id: "s-9", base_url: null, api: null },
    });
  });

  it("keeps a self-hosted model keyless when only its endpoint changes", async () => {
    // The form falls back on the provider's first key for a new model. On a
    // shared self-hosted one that would key it, and send the key to the endpoint
    // for every agent on it, with nobody having picked it.
    state.secrets = [secret({ id: "s-1", purpose: "openai", name: "OpenAI prod" })];
    mount({
      selected: inUse({
        provider: "openai",
        model: "gpt-5",
        secret_id: null,
        base_url: "http://gw/v1",
        api: "chat",
      }),
    });

    await userEvent.clear(screen.getByLabelText("Endpoint"));
    await userEvent.type(screen.getByLabelText("Endpoint"), "http://gw2/v1");
    await userEvent.click(screen.getByRole("button", { name: "Update model" }));

    expect(state.updateProfile.mutateAsync).toHaveBeenCalledWith({
      id: "p-1",
      changes: { secret_id: null, base_url: "http://gw2/v1", api: "chat" },
    });
  });

  it("says the self-hosted model has no key rather than naming one it will not send", async () => {
    state.secrets = [secret({ id: "s-1", purpose: "openai", name: "OpenAI prod" })];
    mount({ selected: selfHosted() });

    expect(screen.getByLabelText("Key")).toHaveTextContent("No key - the endpoint needs none");
    expect(screen.queryByText(/Using/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();
  });

  it("will not take away the endpoint a keyless model needs", async () => {
    // Without a key OpenAI has nowhere to send the request; the server refuses
    // it, so the button does before it.
    state.secrets = [secret({ id: "s-1", purpose: "openai", name: "OpenAI prod" })];
    mount({ selected: selfHosted() });

    await userEvent.clear(screen.getByLabelText("Endpoint"));

    expect(screen.getByRole("button", { name: "Update model" })).toBeDisabled();
  });

  it("keys a self-hosted model only with a key somebody picked", async () => {
    state.secrets = [secret({ id: "s-1", purpose: "openai", name: "OpenAI prod" })];
    mount({ selected: selfHosted() });

    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(screen.getByRole("option", { name: /OpenAI prod/ }));
    await userEvent.click(screen.getByRole("button", { name: "Update model" }));

    expect(state.updateProfile.mutateAsync).toHaveBeenCalledWith({
      id: "p-1",
      changes: { secret_id: "s-1", base_url: "http://gw/v1", api: "chat" },
    });
  });

  it("goes back to no key once that is picked again", async () => {
    state.secrets = [secret({ id: "s-1", purpose: "openai", name: "OpenAI prod" })];
    mount({ selected: selfHosted() });

    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(screen.getByRole("option", { name: /OpenAI prod/ }));
    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(screen.getByRole("option", { name: /No key/ }));

    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();
  });

  it("is a new model again once it is given a name of its own", async () => {
    state.secrets = [
      secret({ id: "s-1", purpose: "openrouter", name: "Router key" }),
      secret({ id: "s-2", purpose: "openrouter", name: "Router key two" }),
    ];
    mount({ selected: inUse({ secret_id: "s-1" }) });

    await userEvent.click(screen.getByLabelText("Key"));
    await userEvent.click(screen.getByRole("option", { name: /Router key two/ }));
    await userEvent.click(screen.getByRole("button", { name: "Profile settings" }));
    await userEvent.type(screen.getByLabelText("Name"), "Router, second account");

    expect(screen.queryByRole("button", { name: "Update model" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ label: "Router, second account", secret_id: "s-2" }),
    );
    expect(state.updateProfile.mutateAsync).not.toHaveBeenCalled();
  });

  it("puts a refused edit under the field it was about", async () => {
    state.secrets = [secret({ id: "s-1", purpose: "openai", name: "OpenAI prod" })];
    state.updateProfile.mutateAsync = vi.fn().mockRejectedValue(
      new ApiError(400, "A model endpoint must include a host", {
        error: {
          code: "BAD_REQUEST",
          message: "A model endpoint must include a host",
          details: {
            fields: [{ field: "base_url", message: "A model endpoint must include a host" }],
          },
        },
      }),
    );
    mount({
      selected: inUse({ provider: "openai", model: "gpt-5", base_url: null }),
      collapseConnection: true,
    });
    await userEvent.click(screen.getByRole("button", { name: /Connection settings/ }));

    await userEvent.type(screen.getByLabelText("Endpoint"), "http://");
    await userEvent.click(screen.getByRole("button", { name: /Connection settings/ }));
    expect(screen.getByLabelText("Endpoint")).not.toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Update model" }));

    expect(await screen.findByText("A model endpoint must include a host")).toBeVisible();
    expect(screen.getByLabelText("Endpoint")).toBeVisible();
  });
  it.each([
    [null, "https://eu.openrouter.ai/api/v1", "eu.openrouter.ai/api/v1"],
    ["https://eu.openrouter.ai/api/v1", "", "Default API"],
  ])(
    "saves the same provider and model at a different endpoint as a separate profile",
    async (oldEndpoint, endpoint, suffix) => {
      state.profiles = [{ label: "Existing shared model" }];
      state.secrets = [secret({ id: "s-1", purpose: "openrouter", name: "Router key" })];
      state.createProfile.mutateAsync.mockResolvedValue({ id: "new-profile" });
      const { onCreated } = mount({ selected: inUse({ base_url: oldEndpoint }) });
      const field = screen.getByLabelText("Endpoint");
      await userEvent.clear(field);
      if (endpoint) await userEvent.type(field, endpoint);
      await userEvent.click(screen.getByRole("button", { name: "Add separate model" }));
      expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({
          provider: "openrouter",
          model: "openai/gpt-5.5",
          base_url: endpoint || null,
          label: `OpenRouter · openai/gpt-5.5 · ${suffix}`,
        }),
      );
      expect(state.updateProfile.mutateAsync).not.toHaveBeenCalled();
      expect(onCreated).toHaveBeenCalledWith(expect.objectContaining({ id: "new-profile" }));
    },
  );
});

describe("the endpoint field's example", () => {
  it("does not offer a local model server's address to a model with a key", async () => {
    // OpenAI is `keyless` because OpenAI-compatible servers exist, and the field
    // used to show `http://localhost:11434/v1` for it: grey text in an empty
    // field that read as an endpoint filled in after a key was switched (#2478).
    state.secrets = [secret({ id: "s-1", purpose: "openai", name: "OpenAI prod" })];
    mount();
    await pickProvider("OpenAI");

    const endpoint = screen.getByLabelText("Endpoint");
    expect(endpoint).toHaveValue("");
    expect(endpoint).toHaveAttribute("placeholder", "Leave empty for the provider's own API");
  });

  it("shows one where the endpoint is what the model needs", async () => {
    state.secrets = [];
    mount();
    await pickProvider("OpenAI");

    expect(screen.getByLabelText("Endpoint")).toHaveAttribute(
      "placeholder",
      "http://localhost:11434/v1",
    );
  });
});

it("keeps an OpenRouter key and lists models at its selected regional endpoint", async () => {
  state.secrets = [secret({ purpose: "openrouter", name: "OpenRouter prod" })];
  state.models = [{ id: "anthropic/claude-test", name: "Claude test" }];
  mount();
  await pickProvider("OpenRouter");
  await userEvent.type(screen.getByLabelText("Endpoint"), "https://eu.openrouter.ai/api/v1");
  await userEvent.click(screen.getByLabelText("Model"));
  await userEvent.click(screen.getByRole("option", { name: /Claude test/ }));
  await userEvent.click(screen.getByRole("button", { name: "Add model" }));
  expect(listingRequests).toHaveBeenCalledWith(
    "openrouter",
    "https://eu.openrouter.ai/api/v1",
    undefined,
    false,
  );
  expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
    expect.objectContaining({
      provider: "openrouter",
      model: "anthropic/claude-test",
      base_url: "https://eu.openrouter.ai/api/v1",
      secret_id: "s-1",
    }),
  );
});

it("creates an Otari profile using its selected vault key and gateway model selector", async () => {
  state.purposes = [...state.purposes, purpose("otari", "Otari")];
  state.catalog = [
    ...state.catalog,
    capabilities("otari", "Otari", { supports_base_url: true, requires_base_url: true }),
  ];
  state.secrets = [secret({ id: "s-otari", name: "Otari key", purpose: "otari" })];
  state.models = [{ id: "anthropic:claude-sonnet-4-6", name: "Claude" }];
  mount();
  await pickProvider("Otari");
  await userEvent.type(screen.getByLabelText("Endpoint"), "https://eu.api.otari.ai/api/v1");
  expect(listingRequests).toHaveBeenLastCalledWith("otari", undefined, "s-otari", false);
  await userEvent.click(screen.getByRole("button", { name: "Load models" }));
  expect(listingRequests).toHaveBeenLastCalledWith(
    "otari",
    "https://eu.api.otari.ai/api/v1",
    "s-otari",
    false,
  );
  expect(screen.queryByLabelText("Region")).toBeNull();
  await userEvent.click(screen.getByLabelText("Model"));
  await userEvent.click(screen.getByRole("option", { name: /^Claude/ }));
  await userEvent.click(screen.getByRole("button", { name: "Add model" }));
  expect(state.createProfile.mutateAsync).toHaveBeenLastCalledWith(
    expect.objectContaining({
      provider: "otari",
      model: "anthropic:claude-sonnet-4-6",
      secret_id: "s-otari",
      base_url: "https://eu.api.otari.ai/api/v1",
      api: null,
    }),
  );
});

it("never discovers Otari on auto-selection or typing and reconfirms a changed destination or key", async () => {
  listingRequests.mockClear();
  state.purposes = [purpose("otari", "Otari")];
  state.catalog = [
    capabilities("otari", "Otari", { supports_base_url: true, requires_base_url: true }),
  ];
  state.secrets = [
    secret({ id: "otari-a", name: "Otari A", purpose: "otari" }),
    secret({ id: "otari-b", name: "Otari B", purpose: "otari" }),
  ];
  state.models = [];
  mount();
  expect(listingRequests).toHaveBeenLastCalledWith("otari", undefined, "otari-a", false);
  await userEvent.click(screen.getByLabelText("Model"));
  await userEvent.type(screen.getByPlaceholderText("Search models…"), "support-agent");
  await userEvent.click(screen.getByText("not in the list"));
  expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Endpoint"), "https://gateway.company/api/v1");
  expect(
    listingRequests.mock.calls.filter(
      ([provider, url]) => provider === "otari" && url !== undefined,
    ),
  ).toHaveLength(0);
  await userEvent.click(screen.getByRole("button", { name: "Load models" }));
  expect(listingRequests).toHaveBeenLastCalledWith(
    "otari",
    "https://gateway.company/api/v1",
    "otari-a",
    false,
  );
  await userEvent.clear(screen.getByLabelText("Endpoint"));
  await userEvent.type(screen.getByLabelText("Endpoint"), "https://other.company/api/v1");
  expect(listingRequests).toHaveBeenLastCalledWith("otari", undefined, "otari-a", false);
  await userEvent.click(screen.getByRole("button", { name: "Load models" }));
  expect(listingRequests).toHaveBeenLastCalledWith(
    "otari",
    "https://other.company/api/v1",
    "otari-a",
    false,
  );
  await userEvent.click(screen.getByLabelText("Key"));
  await userEvent.click(screen.getByRole("option", { name: /Otari B/ }));
  expect(listingRequests).toHaveBeenLastCalledWith("otari", undefined, "otari-b", false);
  await userEvent.click(screen.getByRole("button", { name: "Load models" }));
  expect(listingRequests).toHaveBeenLastCalledWith(
    "otari",
    "https://other.company/api/v1",
    "otari-b",
    false,
  );
});

describe("a custom endpoint", () => {
  it("creates an OpenAI-compatible profile from the endpoint and the key it is given", async () => {
    // The organization's own server, reached at an address somebody types. The
    // model list is the endpoint's own, read with the key that authenticates it.
    state.purposes = [
      ...state.purposes,
      purpose("openai_compatible", "Custom (OpenAI-compatible)"),
    ];
    state.catalog = [
      ...state.catalog,
      capabilities("openai_compatible", "Custom (OpenAI-compatible)", {
        supports_base_url: true,
        requires_base_url: true,
        apis: ["chat"],
      }),
    ];
    state.secrets = [secret({ id: "s-custom", name: "Gateway key", purpose: "openai_compatible" })];
    state.models = [{ id: "llama3.3", name: "Llama 3.3" }];
    mount();
    await pickProvider("Custom \\(OpenAI-compatible\\)");
    await userEvent.type(screen.getByLabelText("Endpoint"), "https://models.example/v1");
    // The endpoint is the whole address, so nothing is asked of it until the
    // address is confirmed - there is nowhere else to ask.
    expect(listingRequests).toHaveBeenLastCalledWith(
      "openai_compatible",
      undefined,
      "s-custom",
      false,
    );
    await userEvent.click(screen.getByRole("button", { name: "Load models" }));
    expect(listingRequests).toHaveBeenLastCalledWith(
      "openai_compatible",
      "https://models.example/v1",
      "s-custom",
      false,
    );
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /Llama 3.3/ }));
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(state.createProfile.mutateAsync).toHaveBeenLastCalledWith(
      expect.objectContaining({
        provider: "openai_compatible",
        model: "llama3.3",
        secret_id: "s-custom",
        base_url: "https://models.example/v1",
        api: null,
      }),
    );
  });

  function customEndpointProvider() {
    state.purposes = [
      ...state.purposes,
      purpose("openai_compatible", "Custom (OpenAI-compatible)"),
    ];
    state.catalog = [
      ...state.catalog,
      capabilities("openai_compatible", "Custom (OpenAI-compatible)", {
        supports_base_url: true,
        requires_base_url: true,
        apis: ["chat"],
      }),
    ];
  }

  it("stores a key only once the endpoint it is for has been typed", async () => {
    // A custom endpoint's key is sent only to the addresses stored with it, so a key
    // stored before the address existed could never load a model or answer a run.
    customEndpointProvider();
    state.secrets = [];
    mount();
    await pickProvider("Custom \\(OpenAI-compatible\\)");

    expect(screen.getByRole("button", { name: "Store a key" })).toBeDisabled();
    expect(screen.getByText(/Enter the endpoint first/)).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Endpoint"), "https://models.example/v1");

    expect(screen.getByRole("button", { name: "Store a key" })).toBeEnabled();
    expect(screen.queryByText(/Enter the endpoint first/)).toBeNull();
  });

  it("says why a key stored for other addresses lists nothing here", async () => {
    customEndpointProvider();
    state.secrets = [secret({ id: "s-custom", name: "Gateway key", purpose: "openai_compatible" })];
    const message = "A key is sent only to the addresses stored with it.";
    state.listingError = new ApiError(400, message, {
      error: {
        code: "BAD_REQUEST",
        message,
        details: { reason: "not_stored_for_address", fields: [{ field: "base_url", message }] },
      },
    });
    mount();
    await pickProvider("Custom \\(OpenAI-compatible\\)");

    expect(screen.getByRole("alert")).toHaveTextContent("This key is not stored for this endpoint");
  });

  it("names what is wrong with a malformed endpoint, not the key's addresses", async () => {
    // The same field is refused for an address with no scheme or host; that is
    // fixed in the endpoint field, so the key must not be blamed for it.
    customEndpointProvider();
    state.secrets = [secret({ id: "s-custom", name: "Gateway key", purpose: "openai_compatible" })];
    const message = "A model endpoint must be an http or https URL";
    state.listingError = new ApiError(400, message, {
      error: {
        code: "BAD_REQUEST",
        message,
        details: { fields: [{ field: "base_url", message }] },
      },
    });
    mount();
    await pickProvider("Custom \\(OpenAI-compatible\\)");

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(message);
    expect(alert).not.toHaveTextContent("This key is not stored for this endpoint");
  });

  it("says what an Anthropic-compatible endpoint is, and asks for no API", async () => {
    // Anthropic's SDK posts to `<endpoint>/v1/messages`, so the endpoint is the
    // API root. An address that is right for a Chat Completions server is wrong
    // for a Messages one, and the wrong one fails with a 404 that names the
    // path rather than the cause.
    state.purposes = [
      ...state.purposes,
      purpose("anthropic_compatible", "Custom (Anthropic-compatible)"),
    ];
    state.catalog = [
      ...state.catalog,
      capabilities("anthropic_compatible", "Custom (Anthropic-compatible)", {
        supports_base_url: true,
        requires_base_url: true,
      }),
    ];
    state.secrets = [
      secret({ id: "s-messages", name: "Messages key", purpose: "anthropic_compatible" }),
    ];
    mount();
    await pickProvider("Custom \\(Anthropic-compatible\\)");
    expect(screen.getByText(/answers Anthropic's Messages API/)).toBeInTheDocument();
    // One API means no choice to offer, so no field asks for it.
    expect(screen.queryByLabelText("API")).toBeNull();
    await userEvent.type(screen.getByLabelText("Endpoint"), "https://models.example");
    await userEvent.click(screen.getByRole("button", { name: "Load models" }));
    expect(listingRequests).toHaveBeenLastCalledWith(
      "anthropic_compatible",
      "https://models.example",
      "s-messages",
      false,
    );
  });
});

describe("native decision model setup", () => {
  it("uses the provider model and inline vault key flow for decisions", async () => {
    state.catalog = [
      capabilities("openai", "OpenAI", {
        ...OPENAI_CAPABILITIES,
        apis: ["responses", "chat", "decisions"],
      }),
      capabilities("openrouter", "OpenRouter"),
    ];
    state.models = [{ id: "gpt-6-luna", name: "GPT-6 Luna" }];
    state.createProfile.mutateAsync.mockResolvedValue({
      id: "decision-1",
      decision_capable: true,
      chat_capable: false,
    });
    const { onCreated } = mount({ purpose: "decision" });
    await pickProvider("OpenAI");
    expect(listingRequests).toHaveBeenLastCalledWith("openai", undefined, undefined, true);
    expect(screen.queryByLabelText("API")).not.toBeInTheDocument();
    await userEvent.click(screen.getByLabelText("Model"));
    await userEvent.click(screen.getByRole("option", { name: /GPT-6 Luna/ }));
    await userEvent.click(screen.getByRole("button", { name: "Store a key" }));
    await userEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        provider: "openai",
        model: "gpt-6-luna",
        api: "decisions",
        secret_id: "s-new",
      }),
    );
    expect(onCreated).toHaveBeenCalledWith(expect.objectContaining({ id: "decision-1" }));
  });

  it("only offers providers with a native decision API", async () => {
    state.catalog = [
      capabilities("openai", "OpenAI", {
        ...OPENAI_CAPABILITIES,
        apis: ["responses", "chat", "decisions"],
      }),
      capabilities("openrouter", "OpenRouter"),
    ];
    mount({ purpose: "decision" });
    await userEvent.click(screen.getByLabelText("Provider"));
    expect(screen.getByRole("option", { name: /OpenAI/ })).toBeVisible();
    expect(screen.queryByRole("option", { name: /OpenRouter/ })).not.toBeInTheDocument();
  });
});

it("confirms a Z.AI plan endpoint before listing and reconfirms after it changes", async () => {
  state.purposes = [purpose("zai", "Z.AI")];
  state.catalog = [capabilities("zai", "Z.AI", { supports_base_url: true })];
  state.secrets = [secret({ id: "zai-plan", name: "Plan key", purpose: "zai" })];
  mount();
  expect(listingRequests).toHaveBeenLastCalledWith("zai", undefined, "zai-plan", false);
  listingRequests.mockClear();
  const endpoint = screen.getByLabelText("Endpoint");
  await userEvent.type(endpoint, "https://api.z.ai/api/coding/paas/v4");
  expect(listingRequests.mock.calls.every(([provider]) => provider === "")).toBe(true);
  await userEvent.click(screen.getByRole("button", { name: "Load models" }));
  expect(listingRequests).toHaveBeenLastCalledWith(
    "zai",
    "https://api.z.ai/api/coding/paas/v4",
    "zai-plan",
    false,
  );
  await userEvent.type(endpoint, "/changed");
  expect(listingRequests).toHaveBeenLastCalledWith("", undefined, "zai-plan", false);
});

it("does not offer the native decision API for a chat profile", async () => {
  state.catalog = [
    capabilities("openai", "OpenAI", {
      ...OPENAI_CAPABILITIES,
      apis: ["responses", "chat", "decisions"],
    }),
  ];
  mount({ purpose: "chat" });
  await pickProvider("OpenAI");
  await userEvent.click(screen.getByLabelText("API"));
  expect(screen.getByRole("option", { name: "Responses" })).toBeVisible();
  expect(screen.getByRole("option", { name: "Chat Completions" })).toBeVisible();
  expect(screen.queryByRole("option", { name: "Decisions" })).toBeNull();
});

it("offers familiar subscription names instead of gateway internals", async () => {
  state.purposes = [];
  state.secrets = [];
  state.catalog = [
    capabilities("subscription_accounts", "Subscription accounts", { personal_gateway: true }),
  ];
  mount();
  await userEvent.click(screen.getByLabelText("Provider"));
  expect(screen.getByRole("option", { name: "Claude Code (Pro, Max)" })).toBeInTheDocument();
  expect(screen.getByRole("option", { name: "ChatGPT (Codex)" })).toBeInTheDocument();
  expect(screen.queryByRole("option", { name: "Subscription accounts" })).toBeNull();
});

it("routes a subscription choice to inline setup and keeps old profiles editable", async () => {
  state.catalog = [
    capabilities("subscription_accounts", "Subscription accounts", { personal_gateway: true }),
  ];
  const { rerender } = render(
    <AddModel fixedProviderId="subscription_accounts" onCreated={vi.fn()} />,
  );
  expect(screen.getByRole("combobox", { name: "Provider" })).toHaveTextContent("Choose a provider");
  await pickProvider("Claude Code");
  expect(screen.getByTestId("subscription-form")).toHaveTextContent("claude");
  rerender(<AddModel key="fixed" fixedProviderId="subscription:codex" onCreated={vi.fn()} />);
  expect(screen.getByTestId("subscription-form")).toHaveTextContent("codex");
  expect(screen.queryByRole("combobox", { name: "Provider" })).toBeNull();
});

it("restores the concrete subscription and its model from the routed account", async () => {
  const model = `account-${"a".repeat(24)}/claude-sonnet-4-6`;
  state.accounts = [
    {
      name: "google",
      provider: "antigravity",
      model_prefix: `account-${"a".repeat(24)}`,
      label: null,
      email: null,
      status: "active",
      disabled: false,
      unavailable: false,
    },
  ];
  state.catalog = [
    capabilities("subscription_accounts", "Subscription accounts", { personal_gateway: true }),
  ];
  mount({
    selected: {
      id: "personal",
      provider: "subscription_accounts",
      model,
      label: "My custom model",
      secret_id: null,
      params: {},
      fallback_profile_ids: [],
    },
  });
  const provider = screen.getByRole("combobox", { name: "Provider" });
  expect(provider).toHaveTextContent("Google Antigravity");
  expect(providerMarkIn(provider)).toBe("google");
  expect(screen.getByTestId("subscription-form")).toHaveAttribute("data-model", model);
  expect(state.createProfile.mutateAsync).not.toHaveBeenCalled();
  await pickProvider("ChatGPT");
  expect(screen.getByTestId("subscription-form")).toHaveTextContent("codex");
  expect(screen.getByTestId("subscription-form")).not.toHaveAttribute("data-model");
});

it("restores a legacy named subscription before account metadata loads", () => {
  mount({
    selected: {
      id: "legacy",
      provider: "subscription_accounts",
      model: "claude-sonnet-4-6",
      label: "Google Antigravity · claude-sonnet-4-6",
      secret_id: null,
      params: {},
      fallback_profile_ids: [],
    },
  });
  expect(screen.getByRole("combobox", { name: "Provider" })).toHaveTextContent(
    "Google Antigravity",
  );
  expect(screen.getByTestId("subscription-form")).toHaveAttribute(
    "data-model",
    "claude-sonnet-4-6",
  );
});

it("refreshes the selected provider catalog without creating a model or changing its draft", async () => {
  state.secrets = [secret({ id: "s-openrouter", purpose: "openrouter" })];
  state.models = [{ id: "anthropic/claude-opus-5", name: "Claude Opus 5" }];
  mount({ fixedProviderId: "openrouter" });
  await userEvent.click(screen.getByRole("combobox", { name: "Model" }));
  await userEvent.click(screen.getByRole("button", { name: "Refresh models" }));
  expect(refreshModels).toHaveBeenCalledOnce();
  expect(state.createProfile.mutateAsync).not.toHaveBeenCalled();
  expect(state.updateProfile.mutateAsync).not.toHaveBeenCalled();
});

it("does not offer a refresh before endpoint discovery is allowed and reports its failures", async () => {
  state.canRefresh = false;
  state.listingError = new Error("catalog offline");
  mount({ fixedProviderId: "openrouter" });
  await userEvent.click(screen.getByRole("combobox", { name: "Model" }));
  expect(screen.queryByRole("button", { name: "Refresh models" })).not.toBeInTheDocument();
  // The list is a modal popover, which hides the rest of the form from assistive
  // technology while it is open; the failure is read once it closes.
  await userEvent.keyboard("{Escape}");
  expect(screen.getByRole("alert")).toHaveTextContent("The catalog could not be refreshed");
});

it("saves negotiated pricing on the current profile and can restore automatic pricing", async () => {
  const user = userEvent.setup();
  state.purposes = [
    {
      id: "openai",
      label: "OpenAI",
      kind: "api_key",
      category: "model_provider",
      description: "",
      help_url: null,
      icon: "",
    },
  ];
  state.catalog = [
    {
      id: "openai",
      name: "OpenAI",
      secret_kind: "api_key",
      supports_base_url: true,
      keyless: true,
      apis: ["chat", "responses"],
      native_api: "responses",
    },
  ];
  state.secrets = [{ id: "key", name: "prod", hint: "1234", purpose: "openai", kind: "api_key" }];
  const selected = {
    id: "profile",
    label: "Prod",
    provider: "openai",
    model: "gpt-4.1",
    secret_id: "key",
    api: "responses" as const,
    params: {},
    fallback_profile_ids: [],
  };
  const view = render(<AddModel selected={selected} onCreated={vi.fn()} />);
  await toggleCustomPrices(user);
  await user.type(screen.getByLabelText("Input tokens"), "0");
  await user.type(screen.getByLabelText("Output tokens"), "5");
  await user.click(screen.getByRole("button", { name: "Update model" }));
  expect(state.updateProfile.mutateAsync).toHaveBeenCalledWith(
    expect.objectContaining({
      id: "profile",
      changes: expect.objectContaining({
        custom_pricing: { input: "0", output: "5", cache_read: null, cache_write: null },
      }),
    }),
  );
  view.unmount();
  render(
    <AddModel
      selected={{ ...selected, custom_pricing: { input: "0", output: "5" } }}
      onCreated={vi.fn()}
    />,
  );
  await toggleCustomPrices(user);
  await user.click(screen.getByRole("button", { name: "Update model" }));
  expect(state.updateProfile.mutateAsync).toHaveBeenLastCalledWith(
    expect.objectContaining({ changes: expect.objectContaining({ custom_pricing: null }) }),
  );
});

it("creates a model with custom rates only after both required prices are filled", async () => {
  const user = userEvent.setup();
  state.secrets = [secret()];
  mount();
  await pickProvider("OpenAI");
  await user.click(screen.getByLabelText("Model"));
  await user.click(screen.getByRole("option", { name: /gpt-5/i }));
  await toggleCustomPrices(user);
  expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
  await user.type(screen.getByLabelText("Input tokens"), "0");
  await user.type(screen.getByLabelText("Output tokens"), "7.25");
  await user.click(screen.getByRole("button", { name: "Add model" }));
  expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
    expect.objectContaining({
      custom_pricing: { input: "0", output: "7.25", cache_read: null, cache_write: null },
    }),
  );
});

it("starts a different model with automatic pricing", async () => {
  const user = userEvent.setup();
  state.secrets = [secret()];
  mount();
  await pickProvider("OpenAI");
  await user.click(screen.getByLabelText("Model"));
  await user.click(screen.getByRole("option", { name: /gpt-5/i }));
  await toggleCustomPrices(user);
  await user.type(screen.getByLabelText("Input tokens"), "2");
  await user.type(screen.getByLabelText("Output tokens"), "5");
  await user.click(screen.getByLabelText("Model"));
  await user.type(screen.getByPlaceholderText("Search models…"), "another-alias");
  await user.click(screen.getByRole("option", { name: /another-alias/ }));
  expect(screen.getByRole("switch")).not.toBeChecked();
  await user.click(screen.getByRole("button", { name: "Add model" }));
  expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
    expect.not.objectContaining({ custom_pricing: expect.anything() }),
  );
});

it.each(["openai", "subscription:claude"])(
  "hides %s price controls without budget authority",
  (fixedProviderId) => {
    state.permissions = [Perm.secretsEdit, Perm.secretsCreate];
    mount({ fixedProviderId });
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Input tokens")).not.toBeInTheDocument();
  },
);

it("uses configured currencies when editing and restoring subscription pricing", async () => {
  const user = userEvent.setup();
  state.catalog = [
    capabilities("subscription_accounts", "Subscription accounts", { personal_gateway: true }),
  ];
  const selected = {
    id: "sub",
    provider: "subscription_accounts",
    model: "claude/sonnet",
    label: "Claude Code (Pro, Max) · claude/sonnet",
    secret_id: null,
    params: {},
    fallback_profile_ids: [],
    custom_pricing: { input: "2", output: "5" },
  };
  mount({ selected });
  expect(screen.getByLabelText("Input tokens")).toHaveValue(2);
  await user.click(screen.getByRole("combobox", { name: "Pricing currency" }));
  await user.click(screen.getByRole("option", { name: "EUR" }));
  await user.click(screen.getByRole("button", { name: "Update model" }));
  expect(state.updateProfile.mutateAsync).toHaveBeenNthCalledWith(1, {
    id: "sub",
    changes: { custom_pricing: { input: "2", output: "5", currency: "EUR" } },
  });

  await toggleCustomPrices(user);
  await user.click(screen.getByRole("button", { name: "Update model" }));
  expect(state.updateProfile.mutateAsync).toHaveBeenNthCalledWith(2, {
    id: "sub",
    changes: { custom_pricing: null },
  });
});

it("shows a failed subscription price update and allows retrying it", async () => {
  const user = userEvent.setup();
  state.catalog = [
    capabilities("subscription_accounts", "Subscription accounts", { personal_gateway: true }),
  ];
  const selected = {
    id: "sub",
    provider: "subscription_accounts",
    model: "claude/sonnet",
    label: "Claude Code (Pro, Max) · claude/sonnet",
    secret_id: null,
    params: {},
    fallback_profile_ids: [],
    custom_pricing: { input: "2", output: "5" },
  };
  const onCreated = vi.fn();
  const pending = vi.fn();
  state.updateProfile.mutateAsync.mockRejectedValueOnce(new Error("pricing unavailable"));
  mount({ selected, onCreated, onCreationPendingChange: pending });
  await toggleCustomPrices(user);
  await user.click(screen.getByRole("button", { name: "Update model" }));
  expect(await screen.findByText("pricing unavailable")).toBeVisible();
  expect(onCreated).not.toHaveBeenCalled();
  expect(pending).toHaveBeenLastCalledWith(false);
  await user.click(screen.getByRole("button", { name: "Update model" }));
  expect(onCreated).toHaveBeenCalledWith({ id: "p-1" });
  expect(screen.queryByText("pricing unavailable")).not.toBeInTheDocument();
});

it("discovers Bedrock metadata with the selected AWS credential and updates it on key changes", async () => {
  state.purposes = [{ ...purpose("bedrock", "AWS Bedrock"), kind: "aws_credentials" }];
  state.catalog = [
    capabilities("bedrock", "AWS Bedrock", { secret_kind: "aws_credentials", apis: ["chat"] }),
  ];
  state.secrets = [
    secret({ id: "aws-a", name: "AWS A", purpose: "bedrock", kind: "aws_credentials" }),
    secret({ id: "aws-b", name: "AWS B", purpose: "bedrock", kind: "aws_credentials" }),
  ];
  state.models = [{ id: "amazon.nova-pro-v1:0", name: "Nova Pro" }];
  mount();
  expect(listingRequests).toHaveBeenLastCalledWith("bedrock", undefined, "aws-a", false);
  await userEvent.click(screen.getByLabelText("Model"));
  expect(screen.getByRole("option", { name: /Nova Pro/ })).toBeVisible();
  await userEvent.click(screen.getByRole("option", { name: /Nova Pro/ }));
  await userEvent.click(screen.getByLabelText("Key"));
  await userEvent.click(screen.getByRole("option", { name: /AWS B/ }));
  expect(listingRequests).toHaveBeenLastCalledWith("bedrock", undefined, "aws-b", false);
  await userEvent.click(screen.getByRole("button", { name: "Add model" }));
  expect(state.createProfile.mutateAsync).toHaveBeenCalledWith(
    expect.objectContaining({
      provider: "bedrock",
      model: "amazon.nova-pro-v1:0",
      secret_id: "aws-b",
    }),
  );
});

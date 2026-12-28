"use client";

import { isChatGPTSignInKind, type SecretPurpose } from "@/types/secrets";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ExternalLink, Loader2, Plus, Save } from "lucide-react";

import { ROUTES } from "@/lib/constants";
import { canonicalJson } from "@/lib/canonical-json";
import { cn } from "@/lib/utils";
import { ApiError, NO_FAILURE, fieldProblems, submitFailure } from "@/lib/api-error";
import { hasKey, LISTED_AT_ENDPOINT, LISTED_WITH_KEY, runsAgents } from "@/lib/model-profiles";
import { useCurrencies } from "@/hooks/use-currencies";
import { ModelPricing, sameTokenPricing, validTokenPricing } from "./model-pricing";
import type { TokenPricing } from "@/types/providers";
import { ModelSourceSelect } from "./model-source-select";
import { SubscriptionModelForm } from "./subscription-model-form";
import {
  subscriptionChoice,
  subscriptionFromChoice,
  subscriptionProviderFor,
} from "@/lib/subscription-accounts-api";
import { useSubscriptionAccounts } from "@/hooks/use-subscription-accounts";
import { ProfileModelSettings } from "./profile-model-settings";
import { ModelCombobox } from "@/components/agents/model-combobox";
import { InlineChatGPTSignIn } from "@/components/vault/chatgpt-sign-in";
import { InlineSecret } from "@/components/vault/inline-secret";
import { ProviderRow } from "@/components/vault/provider-row";
import {
  Button,
  FormField,
  Input,
  Label,
  MoreOptions,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import {
  useModelProviders,
  usePermissions,
  useProviderModels,
  useSecretPurposes,
  useSecrets,
} from "@/hooks";
import { KEYED_LISTINGS, KEYED_PLAN_ENDPOINTS } from "@/hooks/use-model-providers";
import { Perm } from "@/types/permissions";
import type { ModelApi, ModelProfile, ModelRegion, ProviderInfo } from "@/types/providers";
import { useTranslations } from "next-intl";

interface AddModelProps {
  generationSettings?: boolean;
  /**
   * Save as soon as a model, key, API or region is picked from its list, with no
   * "Add model" to press after: for a picker, where choosing the model is the
   * whole errand. Typed fields - a name of its own, an endpoint - keep the button.
   */
  autoSave?: boolean;
  /** The caller owns the provider choice; do not draw a second selector. Remount on change. */
  fixedProviderId?: string;
  presentation?: "form" | "library";
  /** False where the caller's card or section already frames the form. */
  framed?: boolean;
  /** Keep an existing model’s connection details behind a readable summary. */
  collapseConnection?: boolean;
  purpose?: "chat" | "decision";
  /** Called with the new model once it exists, so the picker can select it. */
  onCreated: (profile: ModelProfile) => void;
  /**
   * Balance each started creation - or edit of `selected` - including one whose
   * form unmounts while awaiting it.
   */
  onCreationPendingChange?: (pending: boolean) => void;
  /**
   * The model the agent runs on today, which this form *starts on*.
   *
   * So the two selects say what is in use rather than "Choose a provider" above a
   * separate line repeating it. There used to be such a line, and with the labels
   * derived the way they are it read the model twice - but the deeper problem was
   * that the panel showed the answer in one place and asked the question in
   * another, when they are the same two fields.
   *
   * Its own state either way: this is still the form that *changes* the model, so
   * editing it must not write anything until somebody submits. The caller remounts
   * on a change of selection - see the `key` in `ModelProfilePicker`.
   */
  selected?: ModelProfile;
  /**
   * The way out, where there is one.
   *
   * Omitted when this form is the panel rather than a state of it - the Builder
   * shows it unconditionally now, and a Cancel button that dismisses nothing is
   * a button whose only effect is to make somebody wonder what they cancelled.
   */
  onCancel?: () => void;
  disabled?: boolean;
}

/**
 * Add a model: pick a provider, name the model, point it at a key.
 *
 * Every provider this deployment can reach is offered, not only the ones with a
 * key already - being told "no key yet" and handed a field is the answer to
 * "can we use OpenRouter?", and sending somebody to another page to find out is
 * the flow this replaces.
 *
 * The key comes from the vault, which is the store people actually manage: a
 * secret whose purpose is `openrouter` is what makes OpenRouter's models
 * runnable. One fact with one home, rather than a provider list here and a
 * separate credentials list somewhere else that had to agree with it.
 *
 * The model id is free text on purpose. Providers ship new ones weekly, and a
 * hard-coded list is wrong within a month - worse, wrong in the direction of
 * hiding the model somebody came here for.
 */
/**
 * The provider to start on, when the organization has told us which one it uses.
 *
 * A deployment can reach every provider in the catalog, but the keys it holds
 * say which of them it can actually run on. An organization with exactly one key
 * was being asked to choose from a list with one real answer in it - and then to
 * choose the key underneath, which it also had one of.
 *
 * Exactly one, not "the first": two keys is a real choice and guessing between
 * them would put a model on the wrong account, which is a bill somebody else
 * pays. A secret's purpose *is* the provider id, which is what makes this a
 * lookup rather than a convention.
 */
export function soleKeyedProvider(
  providers: readonly { id: string }[],
  secrets: readonly { purpose?: string | null }[],
): string | undefined {
  const keyed = providers.filter((entry) => secrets.some((secret) => secret.purpose === entry.id));
  return keyed.length === 1 ? keyed[0]?.id : undefined;
}

/**
 * What a model id looks like for this provider, before it is refused.
 *
 * Only OpenRouter needs saying, and it needs saying badly: it routes to other
 * people's models, so its ids carry the origin - `openai/gpt-5`, not `gpt-5` -
 * and the backend refuses a bare one. That refusal used to arrive after the
 * form was filled in, which is the wrong end of the interaction for something
 * this mechanical.
 */
/**
 * What to show in the empty model field.
 *
 * A catalog key when there is something to say, and the *example ids themselves*
 * otherwise: `openai/gpt-5` is not English, it is what the provider calls the model,
 * and asking the catalog for it produced a missing-message error per keystroke.
 */
/** Model servers people run themselves, with no vendor API and usually no key. */
const SELF_HOSTED: ReadonlySet<string> = new Set(["ollama", "litellm"]);

export function modelPlaceholder(providerId: string | undefined): { key: string } | string {
  if (providerId === undefined) return { key: "agents.pickProviderFirst" };
  if (providerId === "openrouter") return "openai/gpt-5";
  if (providerId === "otari") return "anthropic:claude-sonnet-4-6";
  // A model server names its models after what was pulled onto it.
  if (providerId === "ollama") return "llama3.2, qwen3:4b, gemma3…"; // i18n-exempt: example model ids
  return "gpt-5, claude-opus-5, gemini-3-pro…"; // i18n-exempt: example model ids
}

/** Catalog key for the hint under the field. */
export function modelHint(providerId: string | undefined): string {
  if (providerId === "otari") return "agents.modelIdOtariHint";
  if (providerId === "openrouter") {
    return "agents.modelIdOpenRouterHint";
  }
  return "agents.modelIdProviderHint";
}

/**
 * A placeholder is either a key to translate or a literal example.
 *
 * **The keys above are absolute, and `t` has to be a root translator.** Two
 * components share these helpers and they read different namespaces - the Builder's
 * form is `agents`, the chat's picker is `chat.modelPicker` - so a namespace-relative
 * key resolved correctly for one caller and threw `MISSING_MESSAGE` for the other,
 * which Next.js renders as a console error over the picker. A helper whose
 * correctness depends on who called it is the defect; naming the namespace is the
 * fix, and it keeps the copy in one place rather than duplicated into both.
 */
export function placeholderWords(
  placeholder: { key: string } | string,
  t: (key: string) => string,
): string {
  return typeof placeholder === "string" ? placeholder : t(placeholder.key);
}

/** The key select's value for "no key": Radix refuses an empty string as an item's value. */
const NO_KEY = "none";

/** The same rule the backend applies, so the button says no before the server does. */
export function modelIdIsWellFormed(providerId: string, model: string): boolean {
  return providerId !== "openrouter" || model.includes("/");
}

/**
 * The API a profile gets when nobody picks one - the rule the service applies.
 *
 * The provider's own endpoint gets its `native_api`; an endpoint of the
 * reader's gets Chat Completions, which every OpenAI-compatible server
 * implements. Shown in the select rather than left implicit, because neither is
 * right everywhere: a regional OpenAI endpoint is an endpoint that serves
 * Responses.
 */
export function defaultApi(
  capabilities: Pick<ProviderInfo, "native_api"> | null,
  baseUrl: string,
): ModelApi | null {
  if (capabilities?.native_api == null) return null;
  return baseUrl.trim() === "" ? capabilities.native_api : "chat";
}

/**
 * What the endpoint field says about the address it wants.
 *
 * The two custom endpoints have to say more than "give one": an address that
 * is right for a Chat Completions server is wrong for a Messages server, and the
 * wrong one fails with a 404 that names the path rather than the cause.
 */
export function endpointHint(
  providerId: string,
  endpointRequired: boolean,
  t: (key: string) => string,
): string {
  switch (providerId) {
    case "openrouter":
      return t("openRouterEndpointHint");
    case "stav":
      return t("stavEndpointHint");
    case "otari":
      return t("otariEndpointHint");
    case "openai_compatible":
      return t("openaiCompatibleEndpointHint");
    case "anthropic_compatible":
      return t("anthropicCompatibleEndpointHint");
    default:
      return endpointRequired ? t("gatewayLitellmProxyModel") : t("optionalPointModelAt");
  }
}

/**
 * What this form can mark, for `submitFailure`.
 *
 * Every refusal `POST /model-profiles` gives names one of these three now: a
 * bare OpenRouter id is about `model`, a keyless provider with nothing to reach
 * is about `base_url`, a keyed one with no key is about `secret_id` (#898), and
 * the endpoint checks were already there (#891). `base_url` is only offered
 * while that input is on screen - a refusal about a field the reader cannot see
 * belongs in the line above the button, which is at least readable. The API
 * select needs no entry: its one refusal is for a provider it is not drawn for.
 */
function markable(acceptsEndpoint: boolean): { fields: readonly string[] } {
  return { fields: acceptsEndpoint ? ["model", "base_url", "secret_id"] : ["model", "secret_id"] };
}

/** Keep endpoint variants readable and respect the profile label's 128-character limit. */
export function endpointProfileLabel(
  base: string,
  endpoint: string,
  existing: readonly string[],
  defaultEndpoint: string,
): string {
  const location = (
    endpoint
      .trim()
      .replace(/^https?:\/\//, "")
      .replace(/\/+$/, "") || defaultEndpoint
  ).slice(0, 64);
  const desired = `${base.slice(0, 125 - location.length)} · ${location}`;
  let result = desired;
  let index = 2;
  while (existing.includes(result)) {
    const suffix = ` (${index++})`;
    result = `${desired.slice(0, 128 - suffix.length)}${suffix}`;
  }
  return result;
}

/**
 * What to say when listing a provider's models was refused.
 *
 * Two refusals name the endpoint field. One is the key stored for other
 * addresses, which retrying can never fix: say so in the reader's language. The
 * other is the address itself - no scheme, no host, credentials in it - whose
 * own sentence says what to correct. Anything else is the generic failure.
 */
function listingMessage(error: unknown, keyNotStored: string, failed: string): string {
  if (error instanceof ApiError && error.details?.reason === "not_stored_for_address") {
    return keyNotStored;
  }
  const endpoint = fieldProblems(error).find((problem) => problem.field === "base_url");
  return endpoint?.message ?? failed;
}

export function AddModel({
  fixedProviderId,
  presentation = "form",
  framed = true,
  onCreated,
  onCreationPendingChange,
  onCancel,
  disabled,
  selected,
  purpose,
  collapseConnection = false,
  generationSettings = false,
  autoSave = false,
}: AddModelProps) {
  const { data: currencyContext } = useCurrencies();
  const pricingCurrencies = Object.keys(currencyContext?.rates ?? { USD: "1" });
  const fieldId = useId();
  const settingsFields = useRef<HTMLDivElement>(null);
  const [params, setParams] = useState<Record<string, unknown>>(selected?.params ?? {});
  const savedParams = canonicalJson(selected?.params ?? {});
  const [previousParams, setPreviousParams] = useState(savedParams);
  const [connectionOpen, setConnectionOpen] = useState(false);
  const [customPricing, setCustomPricing] = useState<TokenPricing | null>(
    selected?.custom_pricing ?? null,
  );
  const tErrors = useTranslations("errors");
  const t = useTranslations("agents");
  const tVault = useTranslations("vault");
  // Root, for the absolute keys `modelPlaceholder` answers with - see the note on
  // `placeholderWords`. The chat's picker resolves the same keys from its own
  // namespace, so they cannot be relative to either caller's.
  const tRoot = useTranslations();
  const {
    createProfile,
    updateProfile,
    catalog,
    profiles = [],
  } = useModelProviders({ silentCreate: purpose === "chat" });
  const { purposes } = useSecretPurposes();
  const { secrets, listError, isLoading: loadingKeys, refetch: refreshKeys } = useSecrets();
  const { can } = usePermissions();
  // Storing a key is `secrets:create`, which is a different permission from the
  // `models:manage` that lets this form exist at all: somebody may define a
  // model profile for the organization and still not be allowed to write the
  // credential it runs on. Offering the form to them is a 403 dressed as a
  // control.
  const canStoreKey = can(Perm.secretsCreate);
  const canManagePricing = can(Perm.budgetsManage);
  const pricingChanged =
    canManagePricing && !sameTokenPricing(customPricing, selected?.custom_pricing ?? null);
  const canSubmitPricing = !canManagePricing || validTokenPricing(customPricing);

  // What somebody picked, which is not the same as what the field shows: a
  // `null` here means nobody has picked yet, and the answer below is what the
  // organization already told us.
  const [pickedProvider, setPickedProvider] = useState<string | null>(null);
  const personalAccounts = useSubscriptionAccounts({
    enabled: selected?.provider === "subscription_accounts",
  });
  const restoredSubscription = subscriptionProviderFor(
    selected,
    personalAccounts.accounts.data?.items ?? [],
    (provider) => tRoot(`subscriptionAccounts.providers.${provider}`),
  );
  const restoredProvider =
    selected?.provider === "subscription_accounts"
      ? restoredSubscription
        ? subscriptionChoice(restoredSubscription)
        : ""
      : selected?.provider;
  const [model, setModel] = useState(selected?.model ?? "");
  const [label, setLabel] = useState("");
  // An unavailable saved key requires an explicit replacement, even if only one is visible.
  const [secretId, setSecretId] = useState<string | null>(
    selected?.missing_key && selected.provider !== "subscription_accounts"
      ? null
      : (selected?.secret_id ?? ""),
  );
  const [baseUrl, setBaseUrl] = useState(selected?.base_url ?? "");
  const [gatewayDiscovery, setGatewayDiscovery] = useState<{
    endpoint: string;
    secretId: string;
  } | null>(null);
  // `null` until somebody picks, so the select follows the endpoint the way the
  // service's default does - typing a vLLM address moves it to Chat Completions.
  const [pickedApi, setPickedApi] = useState<ModelApi | null>(null);
  const [pickedRegion, setPickedRegion] = useState<ModelRegion | null>(null);
  const [failure, setFailure] = useState(NO_FAILURE);
  const [naming, setNaming] = useState(false);
  // A model or a key picked from a list, waiting to be saved once the form can
  // be: choosing is the decision, and a second click on "Add model" after it
  // asked the same question twice.
  const armed = useRef(false);

  const chooseSource = (value: string) => {
    setPickedProvider(value);
    setCustomPricing(null);
    setParams({});
    setSecretId("");
    setModel("");
    setBaseUrl("");
    setPickedApi(null);
    setPickedRegion(null);
    setFailure(NO_FAILURE);
  };

  const providers: SecretPurpose[] = [
    ...purposes.filter(
      (entry) =>
        entry.category === "model_provider" &&
        (purpose !== "decision" ||
          catalog.some(
            (provider) => provider.id === entry.id && provider.apis.includes("decisions"),
          )),
    ),
    // Subscription accounts have no vault purpose - each person signs in to
    // their own - so the catalog is what offers them. Never a decision model.
    ...(purpose === "decision"
      ? []
      : catalog
          .filter((entry) => entry.personal_gateway)
          .map((entry): SecretPurpose => ({
            id: entry.id,
            label: entry.name,
            category: "model_provider",
            kind: "api_key",
            help_url: null,
            description: "",
            icon: "",
          }))),
  ].sort((a, b) => a.label.localeCompare(b.label));
  /*
   * The provider an organization with exactly one key is obviously going to
   * pick, chosen for them.
   *
   * A deployment can reach every provider in the catalog, but the keys it holds
   * say which of them it can actually run on - and an organization with one key
   * was being asked to choose from a list with one real answer in it, then to
   * choose the key under it, which it also had one of.
   *
   * Derived rather than written into state by an effect: the keys arrive after
   * the first render, so an effect would be a second render that fills a field
   * somebody may already be typing in. The moment anybody picks anything,
   * `pickedProvider` wins and this stops being consulted.
   */
  const providerId =
    (fixedProviderId === "subscription_accounts"
      ? (pickedProvider ?? restoredProvider ?? "")
      : (fixedProviderId ?? pickedProvider ?? restoredProvider)) ??
    soleKeyedProvider(providers, secrets) ??
    "";
  const found = providers.find((entry) => entry.id === providerId);
  const provider =
    found?.id === "cliproxyapi" ? { ...found, label: tRoot("modelSources.gateway") } : found;
  // The purposes list says which providers a *key* can be stored for; only the
  // provider catalog knows whether one accepts an endpoint and whether it can run
  // without a key at all. Both facts are the API's to state - a hardcoded list
  // here would disagree with the resolver the moment a provider is added.
  const capabilities = catalog.find((entry) => entry.id === providerId) ?? null;
  const acceptsEndpoint = capabilities?.supports_base_url ?? false;
  // `keyless` means "can run with no credential", and it is true of `openai` too,
  // because OpenAI-compatible servers exist. So it does not identify a self-hosted
  // provider on its own - the endpoint does. A key is optional exactly when the
  // provider is keyless *and* an endpoint says where to send the request, which is
  // the rule `ModelProfileService.create_profile` enforces; anything looser here
  // would offer a submit the API refuses.
  // Each person's own signed-in accounts: no key and no endpoint to choose.
  const personal = capabilities?.personal_gateway ?? false;
  const keyOptional = personal || ((capabilities?.keyless ?? false) && baseUrl.trim() !== "");
  // A model server on the organization's own network: the endpoint is what it
  // needs, and asking for a key it does not have sent people to the vault.
  const selfHosted = SELF_HOSTED.has(providerId);
  // Ollama has no keys; a LiteLLM proxy may check a master key, so the field
  // stays on offer there, as an option rather than a missing requirement.
  const proxyKeyOptional = providerId === "litellm";
  // Only `openai` and `azure` serve both of OpenAI's APIs; for every other
  // provider there is nothing to choose and the field is not drawn.
  // What the provider publishes, where it publishes anything. Cached hard: a
  // catalog changes when a provider ships a model, not while a form is open.
  // The keys already stored for this provider. A secret's purpose *is* the
  // provider id, which is what makes this a lookup rather than a convention.
  const keys = secrets.filter((secret) => secret.purpose === providerId);
  // A self-hosted model in use that runs with no key on purpose. The form offers
  // "no key" for it and starts there, instead of on the provider's first key: that
  // key is a suggestion for a new model, and saved onto this one it would be sent
  // to the endpoint for every agent on it (#2478).
  const offersNoKey =
    selected !== undefined &&
    selected.secret_id === null &&
    hasKey(selected) &&
    providerId === selected.provider;
  const keyUnavailable =
    secretId === null || (secretId !== "" && !keys.some((key) => key.id === secretId));
  const chosenKey = keyUnavailable ? "" : secretId || (offersNoKey ? "" : (keys[0]?.id ?? ""));
  const showKey = provider !== undefined && !personal && keys.length > 0;
  const keyError =
    failure.fields.secret_id ??
    (keyUnavailable && showKey && !loadingKeys ? tVault("speechKey.stale") : undefined);
  const endpoint = baseUrl.trim().replace(/\/+$/, "");
  const keyNeedsEndpoint = (capabilities?.requires_base_url ?? false) && endpoint === "";
  const manualDiscovery =
    providerId !== "system-one" &&
    (providerId === "otari" ||
      (KEYED_PLAN_ENDPOINTS.includes(providerId) && endpoint !== "") ||
      // A model server people run themselves needs its endpoint too, but its
      // model is named by hand; there is no listing behind a Load button.
      ((capabilities?.requires_base_url ?? false) && !selfHosted));
  const confirmedGateway =
    gatewayDiscovery?.endpoint === endpoint && gatewayDiscovery?.secretId === chosenKey;
  const listingEndpoint = manualDiscovery && !confirmedGateway ? undefined : endpoint || undefined;

  // Stav.ai says per model which API it is served on, so nobody is asked.
  const apiFromModel = capabilities?.api_from_model ?? false;
  const availableApis =
    capabilities?.apis.filter((api) =>
      purpose === "decision"
        ? api === "decisions"
        : purpose === "chat"
          ? api !== "decisions"
          : true,
    ) ?? [];
  const choosesApi = availableApis.length > 1 && !apiFromModel;
  // Before anybody picks: the model in use's own choice while its provider and
  // endpoint are the ones on screen, and otherwise the default for what is - so
  // pointing the model in use at a vLLM does not carry Responses there with it.
  const startingApi =
    purpose === "decision"
      ? "decisions"
      : selected?.api != null &&
          providerId === selected.provider &&
          baseUrl.trim() === (selected.base_url ?? "")
        ? selected.api
        : (defaultApi(capabilities, baseUrl) ??
          capabilities?.apis.find((entry) => entry === "chat") ??
          null);
  // Existing profiles retain their region; new profiles use the provider default.
  const regions = capabilities?.regions ?? [];
  const startingRegion =
    selected?.region != null && providerId === selected.provider
      ? selected.region
      : (regions[0] ?? null);
  const region = regions.length > 0 ? (pickedRegion ?? startingRegion) : null;
  const {
    models: suggestions,
    refused,
    source,
    isLoading: loadingModels,
    error: listingError,
    refetch: refreshModels,
    canRefresh,
  } = useProviderModels(
    KEYED_PLAN_ENDPOINTS.includes(providerId) && manualDiscovery && !confirmedGateway
      ? ""
      : subscriptionFromChoice(providerId)
        ? ""
        : providerId,
    [...LISTED_AT_ENDPOINT, ...KEYED_LISTINGS].includes(providerId) ? listingEndpoint : undefined,
    [...LISTED_WITH_KEY, ...KEYED_LISTINGS, "openai_chatgpt"].includes(providerId)
      ? chosenKey || undefined
      : undefined,
    (pickedApi ?? startingApi) === "decisions" || ["typesafe", "system-one"].includes(providerId),
    // Only what a run in this region may use is offered (Stav.ai, #3526).
    region,
  );

  // Preserve stored API choices; derive new profiles from advertised surfaces.
  const listedApis = suggestions.find((entry) => entry.id === model.trim())?.apis ?? [];
  const modelApi: ModelApi | null = listedApis.includes("chat")
    ? "chat"
    : (listedApis.find((entry) => entry === "responses") ?? null);
  const storedApi =
    selected !== undefined &&
    providerId === selected.provider &&
    model.trim() === selected.model &&
    chosenKey === (selected.secret_id ?? "") &&
    baseUrl.trim().replace(/\/+$/, "") === (selected.base_url ?? "").replace(/\/+$/, "")
      ? (selected.api ?? null)
      : null;
  const api =
    purpose === "decision"
      ? "decisions"
      : choosesApi
        ? (pickedApi ?? startingApi)
        : apiFromModel
          ? (storedApi ?? modelApi)
          : // A provider with one API offers no choice, yet its saved model may still
            // name it ("chat" on OpenRouter): the untouched form keeps what is stored,
            // or it read as changed and offered Update model with nothing to save.
            storedApi;
  const derivedLabel =
    provider && model.trim() ? `${provider.label} · ${model.trim()}` : t("howAgentsReferModel");

  // A refetch can rotate shared defaults; refresh an untouched form without erasing edits.
  if (previousParams !== savedParams) {
    if (
      canonicalJson(params) === previousParams &&
      providerId === selected?.provider &&
      model.trim() === selected?.model
    )
      setParams(selected.params);
    setPreviousParams(savedParams);
  }

  // Match the exact selected profile. Another profile can use the same provider
  // and model with a different key or endpoint.
  const unchanged =
    selected !== undefined &&
    !pricingChanged &&
    provider?.id === selected.provider &&
    model.trim() === selected.model &&
    label.trim() === "" &&
    (!generationSettings || canonicalJson(params) === canonicalJson(selected.params)) &&
    baseUrl.trim() === (selected.base_url ?? "") &&
    api === (selected.api ?? null) &&
    // A Stav profile stored with no region runs in the default one, which is
    // where the form starts, so that is not a change.
    region === (selected.region ?? regions[0] ?? null) &&
    // A replacement for a deleted key still needs to be saved.
    (secretId === ""
      ? hasKey(selected) || chosenKey === ""
      : secretId === (selected.secret_id ?? ""));

  // The model in use with only its key, endpoint or API changed: that is an
  // edit of the model, not a second one (#2478). Every agent names a model by
  // its id, so saving it in place moves all of them at once - and adding a
  // second profile under the same derived name was refused as a duplicate. A
  // name typed in, or another provider or model, is a new model as before.
  const editing =
    selected !== undefined &&
    !unchanged &&
    provider?.id === selected.provider &&
    model.trim() === selected.model &&
    label.trim() === "";

  const endpointChanged =
    selected !== undefined &&
    provider?.id === selected.provider &&
    model.trim() === selected.model &&
    baseUrl.trim().replace(/\/+$/, "") !== (selected.base_url ?? "").replace(/\/+$/, "");
  const rebindLocked =
    !canManagePricing &&
    selected?.custom_pricing != null &&
    (endpointChanged || chosenKey !== (selected.secret_id ?? "") || selected.missing_key === true);
  const customEndpoint = acceptsEndpoint && baseUrl.trim() !== "";
  // Whether this model cannot run without an endpoint: a keyless provider with
  // no key to use. Only then is the field a question with an Ollama address for
  // an example. `keyless` alone is true of OpenAI too, because OpenAI-compatible
  // servers exist - so an OpenAI model with a key showed `localhost:11434` in its
  // empty Endpoint field, which read as an address filled in for it (#2478).
  const endpointRequired =
    (capabilities?.requires_base_url ?? false) ||
    ((capabilities?.keyless ?? false) && chosenKey === "");
  // Folded connection settings open by themselves while something in them needs an
  // answer, and stay open once that is answered: closing under somebody mid-edit
  // hides the field they are typing in. Nothing is decided while the keys load,
  // since an empty list then reads as no key and an endpoint the key would supply.
  const mustOpenConnection =
    provider !== undefined &&
    !loadingKeys &&
    ((endpointRequired && !baseUrl.trim()) ||
      (keys.length === 0 && !offersNoKey) ||
      failure.fields.base_url !== undefined ||
      (!showKey && failure.fields.secret_id !== undefined));
  if (mustOpenConnection && !connectionOpen) setConnectionOpen(true);
  const endpointDescription = endpointHint(providerId, endpointRequired, t);
  // A field that must be filled, or whose wrong shape fails with a misleading
  // 404, keeps its hint in view; an optional one keeps it behind the info mark.
  const endpointExplainsShape =
    endpointRequired ||
    providerId === "openai_compatible" ||
    providerId === "anthropic_compatible" ||
    providerId === "otari";
  // The example an empty endpoint field shows: the shape of the address rather
  // than a working one. The `/v1` root for a server that answers Chat
  // Completions, the API root for one that answers Messages.
  const endpointExample =
    providerId === "openai_compatible"
      ? "https://models.example/v1"
      : providerId === "anthropic_compatible"
        ? "https://models.example"
        : (capabilities?.requires_base_url ?? false) && !selfHosted
          ? "https://gateway.example/api/v1"
          : endpointRequired
            ? "http://localhost:11434/v1"
            : null;
  const canSubmit =
    provider !== undefined &&
    canSubmitPricing &&
    model.trim() !== "" &&
    !keyUnavailable &&
    (chosenKey !== "" || keyOptional) &&
    (!chosenKey || !listError) &&
    modelIdIsWellFormed(provider.id, model.trim()) &&
    (!(capabilities?.requires_base_url ?? false) || baseUrl.trim() !== "") &&
    (!loadingModels || customEndpoint);

  // Both ways of choosing a key, because a refusal that outlives the value it
  // named accuses the one the reader has just picked.
  const chooseKey = (id: string) => {
    setSecretId(id);
    setFailure(NO_FAILURE);
    armed.current = true;
  };

  const showSaveError = (error: unknown) => {
    // Access or membership can change between listing the vault and saving the profile.
    if (
      error instanceof ApiError &&
      error.status === 400 &&
      error.details?.secret_id === chosenKey
    ) {
      setSecretId(null);
      void refreshKeys();
      return;
    }
    setFailure(submitFailure(error, markable(acceptsEndpoint), tErrors));
  };

  const settingsValid = (): boolean =>
    !generationSettings ||
    Array.from(settingsFields.current?.querySelectorAll("input") ?? []).every((input) =>
      input.reportValidity(),
    );

  const update = async () => {
    /* v8 ignore next -- `editing` is only true with a selection and a provider */
    if (selected === undefined || provider === undefined) return;
    if (!settingsValid()) return;
    setFailure(NO_FAILURE);
    onCreationPendingChange?.(true);
    try {
      await updateProfile.mutateAsync({
        id: selected.id,
        // All three, every time: the server compares them with what is stored
        // and writes only what differs, so what the form shows is what is saved.
        changes: {
          ...(pricingChanged ? { custom_pricing: customPricing } : {}),
          ...(generationSettings ? { params } : {}),
          secret_id: chosenKey || null,
          base_url: customEndpoint ? baseUrl.trim() : null,
          api,
          // Only where the provider takes one; every other payload stays as it was.
          ...(region !== null ? { region } : {}),
        },
      });
    } catch (error) {
      showSaveError(error);
    } finally {
      onCreationPendingChange?.(false);
    }
  };

  const submit = async (separate = false) => {
    /* v8 ignore next -- the id comes from the list this select was built from */
    if (provider === undefined) return;
    if (!settingsValid()) return;
    setFailure(NO_FAILURE);
    // Every caller selects what this creates as a model to talk to - an agent's,
    // or the one describing a document's images - so a model the provider's
    // listing says is speech or embeddings is refused before a profile exists for
    // it (#2487). The listing is the provider's own API: an endpoint of the
    // reader's says nothing about it.
    const notChat = { fields: { model: t("notAChatModelRefused", { model: model.trim() }) } };
    if (!customEndpoint && refused.includes(model.trim())) {
      setFailure({ ...NO_FAILURE, ...notChat });
      return;
    }
    onCreationPendingChange?.(true);
    try {
      const baseLabel = `${provider.label} · ${model.trim()}`;
      const labels = [
        ...profiles.map((profile) => profile.label),
        ...(selected ? [selected.label] : []),
      ];
      const automaticLabel =
        separate || labels.includes(baseLabel)
          ? endpointProfileLabel(
              baseLabel,
              customEndpoint ? baseUrl : "",
              labels,
              t("defaultEndpoint"),
            )
          : baseLabel;
      const profile = await createProfile.mutateAsync({
        ...(canManagePricing && customPricing !== null ? { custom_pricing: customPricing } : {}),
        label: label.trim() || automaticLabel,
        provider: provider.id,
        model: model.trim(),
        ...(generationSettings ? { params } : {}),
        // `null`, not `""`: the API distinguishes "no key, this is self-hosted"
        // from an unset field, and an empty string is neither.
        secret_id: chosenKey || null,
        // Only when the provider has one. Sending it otherwise is refused rather
        // than dropped, which is the right refusal but a pointless round trip.
        base_url: customEndpoint ? baseUrl.trim() : null,
        // Sent even when it is the default, so what the select shows is what is
        // stored - and a refusal, were there one, would be about this field.
        api,
        ...(region !== null ? { region } : {}),
      });
      // An id the listing did not classify still reaches here; the server
      // classifies the profile it created, and that answer is final.
      if (purpose === "decision" ? profile.decision_capable !== true : !runsAgents(profile)) {
        setFailure({ ...NO_FAILURE, ...notChat });
        return;
      }
      onCreated(profile);
    } catch (error) {
      showSaveError(error);
    } finally {
      onCreationPendingChange?.(false);
    }
  };

  // A new key for the same shared profile affects every agent using it. Keep
  // the confirmation button for that edit, as well as for typed fields.
  const typedChoice =
    !autoSave ||
    naming ||
    customEndpoint ||
    endpointRequired ||
    (editing && chosenKey !== (selected?.secret_id ?? ""));
  const busy = createProfile.isPending || updateProfile.isPending;
  useEffect(() => {
    if (!armed.current || typedChoice || disabled || busy || !canSubmit || unchanged) return;
    armed.current = false;
    // Saved through the API, after this render: the save's own state (pending,
    // a refusal) belongs to the request, not to the render that started it.
    const save = !editing ? submit : !endpointChanged && !rebindLocked ? update : null;
    if (save !== null) queueMicrotask(() => void save());
    // `submit` and `update` read this render's fields, which are what was just picked.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canSubmit, unchanged, editing, typedChoice, disabled, busy, model, secretId, api, region]);

  const subscription = subscriptionFromChoice(providerId);
  const saveSubscriptionPricing = async (profileId: string) => {
    onCreationPendingChange?.(true);
    setFailure(NO_FAILURE);
    try {
      const profile = await updateProfile.mutateAsync({
        id: profileId,
        changes: { custom_pricing: customPricing },
      });
      onCreated(profile);
    } catch (error) {
      setFailure(submitFailure(error, markable(false), tErrors));
    } finally {
      onCreationPendingChange?.(false);
    }
  };
  const showProvider = fixedProviderId === undefined || fixedProviderId === "subscription_accounts";
  if (subscription !== undefined)
    return (
      <div
        className={
          presentation === "library" || !framed
            ? "space-y-4"
            : "border-border bg-muted/20 space-y-4 rounded-xl border p-4"
        }
      >
        <SubscriptionModelForm
          key={subscription}
          provider={subscription}
          customPricing={canManagePricing ? customPricing : undefined}
          initialModel={providerId === restoredProvider ? selected?.model : undefined}
          disabled={disabled || !canSubmitPricing}
          onCreated={onCreated}
          onPendingChange={onCreationPendingChange}
          providerField={
            showProvider && (
              <FormField htmlFor={`${fieldId}-add-model-provider`} label={t("provider")}>
                <ModelSourceSelect
                  id={`${fieldId}-add-model-provider`}
                  value={providerId}
                  providers={providers}
                  subscriptions
                  disabled={disabled}
                  onChange={chooseSource}
                />
              </FormField>
            )
          }
        />
        {canManagePricing && (
          <ModelPricing
            value={customPricing}
            currencies={pricingCurrencies}
            automatic={null}
            disabled={disabled}
            onChange={(value) => {
              setCustomPricing(value);
              setFailure(NO_FAILURE);
            }}
          />
        )}
        {selected?.provider === "subscription_accounts" &&
          providerId === restoredProvider &&
          pricingChanged && (
            <Button
              type="button"
              size="sm"
              disabled={disabled || !canSubmitPricing || updateProfile.isPending}
              onClick={() => void saveSubscriptionPricing(selected.id)}
            >
              <Save className="h-4 w-4" />
              {t("updateModel")}
            </Button>
          )}
        {failure.toast !== null && <p className="text-destructive text-xs">{failure.toast}</p>}
      </div>
    );

  return (
    <div
      className={cn(
        "@container flex flex-col gap-2",
        framed && "border-border bg-muted/20 rounded-xl border p-4",
      )}
    >
      <div
        className={cn(
          "grid gap-x-4 gap-y-2",
          showProvider && "@md:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]",
        )}
      >
        {showProvider && (
          <FormField htmlFor={`${fieldId}-add-model-provider`} label={t("provider")}>
            <ModelSourceSelect
              id={`${fieldId}-add-model-provider`}
              value={providerId}
              providers={providers}
              subscriptions={
                purpose !== "decision" && catalog.some((entry) => entry.personal_gateway)
              }
              disabled={disabled}
              onChange={chooseSource}
            />
          </FormField>
        )}

        {/*
          The provider's catalog, searchable, and still able to carry an id that
          is not in it. The list is never authoritative - providers ship models
          faster than any catalog here is refreshed - so "the one that came out
          this morning" stays expressible. What it is no longer is invisible:
          this was a text field with a `datalist`, which browsers surface only
          after a matching prefix is typed, so six hundred known models looked
          like none.
        */}
        <FormField
          htmlFor={`${fieldId}-add-model-id`}
          label={t("model")}
          error={failure.fields.model}
        >
          <ModelCombobox
            provider={provider?.id}
            id={`${fieldId}-add-model-id`}
            value={model}
            onChange={(next) => {
              if (next !== model)
                setParams(
                  next.trim() === selected?.model && providerId === selected.provider
                    ? selected.params
                    : {},
                );
              setModel(next);
              if (next !== model) setCustomPricing(null);
              setFailure(NO_FAILURE);
              armed.current = true;
            }}
            options={suggestions}
            source={source}
            loading={loadingModels}
            onRefresh={canRefresh ? () => void refreshModels() : undefined}
            disabled={disabled || provider === undefined}
            placeholder={placeholderWords(modelPlaceholder(provider?.id), tRoot)}
          />
        </FormField>
        {showKey && (
          <div className="col-span-full min-w-0 space-y-1.5">
            <div className="flex min-h-6 items-center justify-between gap-2">
              <Label htmlFor={`${fieldId}-add-model-key`}>{t("key")}</Label>
              <a
                href={ROUTES.VAULT}
                target="_blank"
                rel="noopener noreferrer"
                className="text-muted-foreground hover:text-foreground inline-flex items-center gap-1 text-xs"
              >
                {tVault("openVault")}
                <ExternalLink className="size-3" aria-hidden />
              </a>
            </div>
            <Select
              disabled={disabled || busy || !!listError}
              value={keyUnavailable ? "" : chosenKey || NO_KEY}
              onOpenChange={(open) => {
                if (open) void refreshKeys();
              }}
              onValueChange={(value) => chooseKey(value === NO_KEY ? "" : value)}
            >
              <SelectTrigger
                id={`${fieldId}-add-model-key`}
                aria-invalid={!!keyError}
                aria-describedby={keyError ? `${fieldId}-key-error` : undefined}
              >
                <SelectValue placeholder={tVault("speechKey.choose")} />
              </SelectTrigger>
              <SelectContent empty={tVault("noKeysYet")}>
                {offersNoKey && <SelectItem value={NO_KEY}>{t("noKeyForEndpoint")}</SelectItem>}
                {keys.map((secret) => (
                  <SelectItem key={secret.id} value={secret.id} textValue={secret.name}>
                    <ProviderRow provider={provider.id} name={secret.name} hint={secret.hint} />
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {keyError && !listError && (
              <p id={`${fieldId}-key-error`} role="alert" className="text-destructive-ink text-xs">
                {keyError}
              </p>
            )}
          </div>
        )}
      </div>
      {provider && !personal && listError && (
        <div role="alert" className="flex items-center gap-2 text-xs">
          {t("vaultCouldNotBeRead")}
          <Button type="button" size="sm" variant="outline" onClick={() => void refreshKeys()}>
            {tRoot("ui.retry")}
          </Button>
        </div>
      )}
      {listingError && (
        <p role="alert" className="text-destructive text-xs">
          {listingMessage(
            listingError,
            t("keyNotStoredForEndpoint"),
            tRoot("chat.modelPicker.catalogFailed"),
          )}
        </p>
      )}

      <ConnectionSettings
        collapsed={collapseConnection && selected !== undefined}
        label={t("connectionSettings", {
          provider: provider?.label ?? t("chooseProvider"),
          endpoint: customEndpoint ? t("customEndpoint") : t("defaultEndpoint"),
        })}
        open={connectionOpen || mustOpenConnection}
        onOpenChange={setConnectionOpen}
      >
        {provider !== undefined && !personal && !showKey && !listError && (
          <div className="space-y-1.5">
            {loadingKeys ? (
              <p className="text-muted-foreground text-xs">{t("readingVault")}</p>
            ) : (
              (!selfHosted || (proxyKeyOptional && canStoreKey)) && (
                <div className="space-y-2">
                  {/* The sentence stays either way: a panel that simply drops the
                  form leaves somebody staring at a submit they cannot enable
                  with nothing saying why. What changes is what it points at -
                  a field here, or the person who may fill one in. */}
                  <p className="text-muted-foreground text-xs">
                    {proxyKeyOptional
                      ? t("proxyKeyOptional", { provider: provider.label })
                      : canStoreKey
                        ? t("noProviderKeyAddOneHere", { provider: provider.label })
                        : t("noProviderKeyAskSomebody", { provider: provider.label })}
                  </p>
                  {canStoreKey && isChatGPTSignInKind(provider.kind) && (
                    <InlineChatGPTSignIn
                      key={provider.id}
                      kind={isChatGPTSignInKind(provider.kind) ? provider.kind : "openai_codex"}
                      suggestedName={provider.label}
                      onCreated={chooseKey}
                      disabled={disabled}
                    />
                  )}
                  {canStoreKey && !isChatGPTSignInKind(provider.kind) && keyNeedsEndpoint && (
                    <p className="text-muted-foreground text-xs">{t("endpointBeforeKey")}</p>
                  )}
                  {canStoreKey && !isChatGPTSignInKind(provider.kind) && (
                    <InlineSecret
                      key={provider.id}
                      kind="api_key"
                      purpose={provider.id}
                      suggestedName={provider.label}
                      helpUrl={provider.help_url ?? undefined}
                      endpoint={acceptsEndpoint ? endpoint : undefined}
                      onCreated={chooseKey}
                      // Passed on rather than left to the submit button. This writes
                      // an organization-wide secret, and a caller that disabled the
                      // form - a dialog mid-save, a panel somebody may only read -
                      // did not mean "except the vault". A custom endpoint's key is
                      // only ever sent to the addresses stored with it, so one stored
                      // before the address is typed could never be used.
                      disabled={disabled || keyNeedsEndpoint}
                    />
                  )}
                </div>
              )
            )}

            {/* No control to mark: the server refuses `secret_id` for being null,
              which is the state in which this block is a sentence rather than a
              select. */}
            {failure.fields.secret_id !== undefined && (
              <p className="text-destructive text-xs">{failure.fields.secret_id}</p>
            )}
          </div>
        )}

        {/* Only for providers whose SDK names an endpoint parameter. Offering it
          for the rest would collect a URL the client drops, and the API refuses
          it - which is the right refusal and a pointless one to walk into. */}
        {provider !== undefined && acceptsEndpoint && (
          <div className="space-y-2">
            <FormField
              htmlFor={`${fieldId}-add-model-endpoint`}
              label={t("endpoint")}
              error={failure.fields.base_url}
              description={endpointExplainsShape ? endpointDescription : undefined}
              help={endpointExplainsShape ? undefined : endpointDescription}
            >
              <Input
                id={`${fieldId}-add-model-endpoint`}
                value={baseUrl}
                onChange={(event) => {
                  setBaseUrl(event.target.value);
                  setFailure(NO_FAILURE);
                }}
                placeholder={endpointExample ?? t("leaveEmptyProviderS")}
                autoComplete="off"
                spellCheck={false}
              />
            </FormField>
            {manualDiscovery && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!endpoint || !chosenKey || loadingModels}
                onClick={() => setGatewayDiscovery({ endpoint, secretId: chosenKey })}
              >
                {t("loadGatewayModels")}
              </Button>
            )}
          </div>
        )}

        {provider !== undefined && apiFromModel && (
          <div className="space-y-1.5">
            <Label>{t("modelApi")}</Label>
            <p className="text-sm">
              {api === null
                ? t("modelApiFromModelPending")
                : // "chosen from the model" only when it is: a profile saved with
                  // another API through the API keeps it, and says only which.
                  t(api === modelApi ? "modelApiFromModel" : "modelApiStored", {
                    api:
                      api === "decisions"
                        ? t("modelApiDecisions")
                        : api === "interactions"
                          ? t("modelApiInteractions")
                          : api === "responses"
                            ? t("modelApiResponses")
                            : providerId === "google"
                              ? t("modelApiNative")
                              : t("modelApiChat"),
                  })}
            </p>
            <p className="text-muted-foreground text-xs">{t("modelApiFromModelHint")}</p>
          </div>
        )}

        {provider !== undefined && choosesApi && api !== null && (
          <FormField
            htmlFor={`${fieldId}-add-model-api`}
            label={t("modelApi")}
            description={
              providerId === "azure"
                ? t("modelApiHintAzure")
                : providerId === "google"
                  ? t("modelApiHintGoogle")
                  : t("modelApiHint")
            }
          >
            <Select
              value={api}
              onValueChange={(value) => {
                setPickedApi(capabilities?.apis.find((entry) => entry === value) ?? null);
                armed.current = true;
                setFailure(NO_FAILURE);
              }}
            >
              <SelectTrigger id={`${fieldId}-add-model-api`}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {availableApis.map((entry) => (
                  <SelectItem key={entry} value={entry}>
                    {entry === "decisions"
                      ? t("modelApiDecisions")
                      : entry === "interactions"
                        ? t("modelApiInteractions")
                        : entry === "responses"
                          ? t("modelApiResponses")
                          : providerId === "google"
                            ? t("modelApiNative")
                            : t("modelApiChat")}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </FormField>
        )}

        {provider !== undefined && region !== null && (
          <FormField
            htmlFor={`${fieldId}-add-model-region`}
            label={t("modelRegion")}
            description={t("modelRegionHint")}
          >
            <Select
              value={region}
              onValueChange={(value) => {
                setPickedRegion(regions.find((entry) => entry === value) ?? null);
                armed.current = true;
                setFailure(NO_FAILURE);
              }}
            >
              <SelectTrigger id={`${fieldId}-add-model-region`}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {regions.map((entry) => (
                  <SelectItem key={entry} value={entry}>
                    {entry === "eu"
                      ? t("modelRegionEu")
                      : entry === "eea"
                        ? t("modelRegionEea")
                        : t("modelRegionGlobal")}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </FormField>
        )}
      </ConnectionSettings>

      <MoreOptions label={t("profileSettings")}>
        <FormField label={t("name")} htmlFor={`${fieldId}-add-model-label`}>
          <Input
            id={`${fieldId}-add-model-label`}
            disabled={disabled}
            value={label}
            onChange={(event) => {
              // Once naming a profile explicitly, wait for the user to confirm the new model.
              setNaming(true);
              setLabel(event.target.value);
            }}
            placeholder={derivedLabel}
          />
        </FormField>
        {provider !== undefined && canManagePricing && (
          <ModelPricing
            inline
            value={customPricing}
            currencies={pricingCurrencies}
            automatic={
              suggestions.find((entry) => entry.id === model.trim())?.automatic_pricing ??
              (selected?.provider === providerId && selected.model === model.trim()
                ? selected.automatic_pricing
                : null)
            }
            disabled={disabled}
            onChange={(value) => {
              setCustomPricing(value);
              setFailure(NO_FAILURE);
            }}
          />
        )}

        {generationSettings && provider !== undefined && model.trim() !== "" && (
          <div ref={settingsFields}>
            <ProfileModelSettings
              value={params}
              onChange={setParams}
              disabled={disabled || createProfile.isPending || updateProfile.isPending}
            />
          </div>
        )}
      </MoreOptions>

      {/* Whatever this form has no input for - a permission, a fault, a
          conflict on a name it derived. It sat under the model id while that was
          the only place a refusal could land; now that all three name their own
          field, leaving it there would say the model was wrong when the answer
          was a 403. */}
      {failure.toast !== null && <p className="text-destructive text-xs">{failure.toast}</p>}

      {/* Said before the button rather than after the save: the change reaches
          every agent on this model, not only the one being built. */}
      {editing && rebindLocked && (
        <p className="text-muted-foreground text-xs">{t("pricedModelConnectionLocked")}</p>
      )}
      {editing && !rebindLocked && selected !== undefined && !endpointChanged && (
        <p className="text-muted-foreground text-xs">
          {t("updateModelHint", { label: selected.label })}
        </p>
      )}

      {editing && !rebindLocked && endpointChanged && (
        <p className="text-muted-foreground text-xs">{t("separateEndpointHint")}</p>
      )}
      <div className="flex flex-wrap items-center gap-2 empty:hidden">
        {editing && (endpointChanged || rebindLocked) && (
          <Button
            type="button"
            size="sm"
            disabled={disabled || !canSubmit || createProfile.isPending}
            onClick={() => void submit(true)}
          >
            <Plus className="h-4 w-4" />
            {t("addSeparateModel")}
          </Button>
        )}
        {editing && !rebindLocked && (
          <Button
            type="button"
            size="sm"
            variant={endpointChanged ? "outline" : "default"}
            disabled={disabled || !canSubmit || updateProfile.isPending}
            onClick={update}
          >
            <Save className="h-4 w-4" />
            {t("updateModel")}
          </Button>
        )}
        {!unchanged && !editing && typedChoice && (
          <Button
            type="button"
            size="sm"
            disabled={disabled || !canSubmit || createProfile.isPending}
            onClick={() => void submit()}
          >
            <Plus className="h-4 w-4" />
            {t("addModel")}
          </Button>
        )}
        {busy && (
          <span className="text-muted-foreground inline-flex h-8 items-center gap-1.5 text-sm">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
            {t("savingModel")}
          </span>
        )}
        {onCancel && (
          <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
            {t("cancel")}
          </Button>
        )}
      </div>
    </div>
  );
}

function ConnectionSettings({
  collapsed,
  label,
  open,
  onOpenChange,
  children,
}: {
  collapsed: boolean;
  label: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  children: ReactNode;
}) {
  return collapsed ? (
    <MoreOptions label={label} open={open} onOpenChange={onOpenChange}>
      {children}
    </MoreOptions>
  ) : (
    <>{children}</>
  );
}

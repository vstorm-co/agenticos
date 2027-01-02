"use client";

import { useCallback, useMemo, useRef } from "react";
import {
  queryOptions,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
  type RefetchOptions,
} from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { apiClient } from "@/lib/api-client";
import { invalidateSpeechSettings } from "@/lib/dictation-api";
import {
  LISTED_AT_ENDPOINT,
  LISTED_ONLY_AT_ENDPOINT,
  LISTED_WITH_KEY,
  modelInUse,
  runsAgents,
} from "@/lib/model-profiles";
import { keepPersisted, persistedQuery } from "@/lib/persisted-query";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores/org-store";
import type {
  LocalModelSearch,
  TokenPricing,
  ModelApi,
  ModelProfile,
  ModelProfileList,
  ModelRegion,
  ProviderCatalog,
} from "@/types/providers";
export interface NewModelProfile {
  custom_pricing?: TokenPricing | null;
  params?: Record<string, unknown>;
  label: string;
  provider: string;
  model: string;
  /**
   * The vault secret to key it with. `null` only for a keyless provider that
   * carries an endpoint - a model server on this network authenticates nothing,
   * and the service refuses every other combination.
   */
  secret_id: string | null;
  /**
   * Where to send the request, when it is not the provider's public API. Accepted
   * only for providers with `supports_base_url`; the service refuses it for the
   * rest rather than storing a value the SDK would drop.
   */
  base_url?: string | null;
  /**
   * Which API the requests go to. Accepted only for providers whose catalog entry
   * lists `apis`; omitted, the service stores the default for the endpoint.
   */
  api?: ModelApi | null;
  /**
   * Where the requests may run. Accepted only for providers whose catalog entry
   * lists `regions`; omitted, the service stores the first of them.
   */
  region?: ModelRegion | null;
}

/**
 * A change to a saved model, applied in place: the profile keeps its id, so
 * every agent on it moves with it (#2478). Only the fields sent change; `null`
 * clears a key, an endpoint or an API choice where the server allows it.
 */
export interface ModelProfileChanges {
  custom_pricing?: TokenPricing | null;
  params?: Record<string, unknown>;
  secret_id?: string | null;
  base_url?: string | null;
  api?: ModelApi | null;
  region?: ModelRegion | null;
}

/**
 * Whether an organization's models are known, still coming, or unreadable.
 *
 * `loaded` is the only one of the three that makes an empty list a fact about
 * the organization.
 */
export type ProfilesStatus = "loaded" | "pending" | "failed";

function profilesStatus(query: { isSuccess: boolean; isError: boolean }): ProfilesStatus {
  if (query.isSuccess) return "loaded";
  return query.isError ? "failed" : "pending";
}

/**
 * The providers this deployment can reach, and the models an organization has
 * defined on them.
 *
 * Keys are not here. They live in the vault with every other secret, and a model
 * names one by id - there was a second store for them once, with its own form
 * and its own rotation, and two stores for one thing was two of everything.
 *
 * The catalog is fetched rather than listed in code. It says which shape of key
 * each provider takes, whether it accepts a custom endpoint and whether it can
 * run with no key at all - three questions a hardcoded list of four providers
 * answered wrongly for the other twenty.
 */
/**
 * The deployment's provider catalog alone - names and marks - for a surface
 * that only labels providers, such as the dashboard's spend card, and has no
 * reason to read the organization's model profiles beside it.
 */
export function useProviderCatalog() {
  return useQuery(providerCatalogQuery());
}

/** How old a kept provider list may be: it changes on redeploy, read again hourly. */
const KEPT_CATALOG_AGE = 7 * 24 * 60 * 60 * 1000;

export function providerCatalogQuery() {
  return queryOptions({
    queryKey: qk.providers.catalog(),
    // Kept in the browser, so the model picker's provider list is there at once.
    ...persistedQuery(
      qk.providers.catalog(),
      () => apiClient.get<ProviderCatalog>("/providers/catalog"),
      KEPT_CATALOG_AGE,
    ),
    // Fixed until the platform is redeployed; an hour bounds a kept copy's age.
    staleTime: 60 * 60 * 1000,
  });
}

export function modelProfilesQuery() {
  return queryOptions({
    queryKey: qk.providers.modelProfiles(),
    queryFn: () => apiClient.get<ModelProfileList>("/providers/model-profiles"),
  });
}

/**
 * The organization's model profiles alone, for a surface that only names a model
 * - a workflow card - and has no use for the catalog or the mutations beside
 * them. `enabled` is the caller's permission to list them: the read is refused
 * to anyone who cannot see agents, and a refusal is not worth a retry.
 */
export function useModelProfiles({ enabled = true }: { enabled?: boolean } = {}) {
  const query = useQuery({
    queryKey: qk.providers.modelProfiles(),
    queryFn: () => apiClient.get<ModelProfileList>("/providers/model-profiles"),
    enabled,
    retry: (failureCount, cause) =>
      !(cause instanceof ApiError && cause.status === 403) && failureCount < 1,
  });
  return {
    profiles: query.data?.items ?? [],
    loaded: query.isSuccess,
    /** This caller may not read them: an answer, where a failed request is not. */
    withheld: query.error instanceof ApiError && query.error.status === 403,
  };
}

export function useModelProviders({ silentCreate = false }: { silentCreate?: boolean } = {}) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("settings");
  const queryClient = useQueryClient();

  const catalog = useProviderCatalog();

  const profiles = useQuery({
    queryKey: qk.providers.modelProfiles(),
    queryFn: () => apiClient.get<ModelProfileList>("/providers/model-profiles"),
  });

  const providerIds = useMemo(
    () => [...new Set(profiles.data?.items.map((profile) => profile.provider) ?? [])],
    [profiles.data?.items],
  );
  // Observe listings already fetched by model forms, without making requests.
  // A profile may have arrived before its listing, or from another API replica
  // that has not cached it; saved-model pickers must still honor the answer.
  const listings = useQueries({
    // Disabled subscriptions share the active form's fetcher and retry policy.
    queries: providerIds.map((provider) => ({ ...providerModelsQuery(provider), enabled: false })),
    combine: (queries) => queries.map((query) => query.data),
  });
  const classifiedProfiles = useMemo(
    () =>
      (profiles.data?.items ?? []).map((profile) => {
        const listing = listings[providerIds.indexOf(profile.provider)];
        const refused = listing?.items.some(
          (model) => model.id === profile.model && !runsAgents(model),
        );
        return !profile.base_url && refused ? { ...profile, chat_capable: false } : profile;
      }),
    [profiles.data?.items, providerIds, listings],
  );

  const invalidate = useCallback(
    // Not `providers.all()`: that prefix covers the catalog, which no mutation
    // can change and which every dialog on the page needs to stay open. Speech
    // to text yes: a profile is one of the credentials a recording is sent with.
    () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: qk.providers.modelProfiles() }),
        invalidateSpeechSettings(queryClient),
      ]),
    [queryClient],
  );

  // `createProfile` does not toast its failure; the form that owns the fields
  // does, because every refusal it gets is about one of them.
  const createProfile = useMutation({
    mutationFn: (data: NewModelProfile) =>
      apiClient.post<ModelProfile>("/providers/model-profiles", data),
    onSuccess: async (profile) => {
      await invalidate();
      if (!silentCreate) toast.success(t("modelAdded", { label: profile.label }));
    },
  });

  // Like `createProfile`, the form that sent the fields shows the refusal.
  const updateProfile = useMutation({
    mutationFn: ({ id, changes }: { id: string; changes: ModelProfileChanges }) =>
      apiClient.patch<ModelProfile>(`/providers/model-profiles/${id}`, changes),
    onSuccess: async (profile) => {
      await invalidate();
      toast.success(t("modelUpdated", { label: profile.label }));
    },
  });

  const deleteProfile = useMutation({
    mutationFn: (id: string) => apiClient.delete<void>(`/providers/model-profiles/${id}`),
    onSuccess: async () => {
      await invalidate();
      toast.success(t("modelRemoved"));
    },
    onError: (error, id) => {
      // Agents still run on it: say which, so the reader knows what to move.
      const inUse = modelInUse(error);
      const label = profiles.data?.items.find((profile) => profile.id === id)?.label;
      // The server's own sentence when this list no longer holds the model: it
      // names the model and the agents too, only in English.
      if (inUse === null || label === undefined) {
        toast.error(getErrorMessage(error, tErrors));
        return;
      }
      toast.error(
        inUse.names.length > 0
          ? t("modelInUse", {
              label,
              names: inUse.names.join(", "),
              hidden: inUse.hidden,
              archived: inUse.archived,
            })
          : t("modelInUseHidden", { label, count: inUse.hidden }),
      );
    },
  });

  return {
    catalog: catalog.data?.items ?? [],
    profiles: classifiedProfiles,
    /**
     * What `profiles` currently is: the organization's answer, a placeholder
     * while the read is in flight, or a read that failed.
     *
     * Three states rather than two, because `?? []` collapses all three into the
     * same empty array and each owes the reader something different - a claim
     * about the organization, a wait, and a failure with a way to try again. A
     * pair of booleans would let a caller hold `loaded` and `failed` at once;
     * this cannot.
     */
    profilesStatus: profilesStatus(profiles),
    /** Read the profiles again - what a panel that could not list them offers. */
    refetchProfiles: invalidate,
    isLoading: catalog.isLoading || profiles.isLoading,
    isFetching: catalog.isFetching || profiles.isFetching,
    createProfile,
    updateProfile,
    deleteProfile,
  };
}

/** One model a provider offers, as a picker needs it. */
export interface ProviderModel {
  automatic_pricing?: TokenPricing | null;
  id: string;
  name: string;
  /** Tokens the model accepts, when the provider says. */
  context_length?: number | null;
  /** False for a model the platform knows an agent cannot run on (#2487). */
  chat_capable?: boolean;
  /** The APIs the provider says the model is served on (Stav.ai). Empty: not stated. */
  apis?: ModelApi[];
}

interface ProviderModelList {
  items: ProviderModel[];
  total: number;
  /**
   * Where the list came from: `live` if the provider answered, `curated` if
   * this deployment's own list was used because the provider publishes none or
   * could not be reached.
   */
  source: "live" | "curated" | "unlisted";
}

export function requestProviderModels(
  providerId: string,
  baseUrl: string | undefined,
  secretId: string | undefined,
  decision: boolean,
  region: ModelRegion | null,
  refresh = false,
): Promise<ProviderModelList> {
  const params = new URLSearchParams();
  if (decision) params.set("api", "decisions");
  if (region) params.set("region", region);
  if (baseUrl) params.set("base_url", baseUrl);
  if (secretId) params.set("secret_id", secretId);
  if (refresh) params.set("refresh", "true");
  const query = params.size > 0 ? `?${params.toString()}` : "";
  return apiClient.get<ProviderModelList>(`/providers/${providerId}/models${query}`);
}

/** The Ollama this deployment reaches: at `address`, or wherever one usually is. */
export function useLocalModels(address: string | null) {
  return useQuery({
    queryKey: qk.providers.localModels(address),
    queryFn: () =>
      apiClient.get<LocalModelSearch>(
        `/providers/local-models${address ? `?${new URLSearchParams({ base_url: address })}` : ""}`,
      ),
    // A server started a moment ago has to be found by asking again.
    staleTime: 0,
    retry: false,
  });
}

/** Listings that follow a signed-in account, read afresh every time. */
const LIVE_LISTINGS = ["openai_chatgpt", "subscription_accounts"];

/** How old a listing kept in this browser may be and still be shown while it is read again. */
const KEPT_LISTING_AGE = 24 * 60 * 60 * 1000;

export function providerModelsQuery(
  providerId: string,
  baseUrl?: string,
  secretId?: string,
  decision = false,
  region: ModelRegion | null = null,
) {
  const queryKey = listingKey(providerId, baseUrl, secretId, decision, region);
  const fetch = () => requestProviderModels(providerId, baseUrl, secretId, decision, region);
  // A sign-in's listing changes with the account behind it, so never cached.
  const live = LIVE_LISTINGS.includes(providerId);
  return queryOptions({
    queryKey,
    // Any other listing is kept in the browser, so the model picker opens on
    // the last list after a reload instead of waiting on the provider.
    ...(live
      ? { queryFn: fetch }
      : persistedQuery(keptListingKey(queryKey), fetch, KEPT_LISTING_AGE)),
    staleTime: live ? 0 : 60 * 60 * 1000,
    gcTime: 30 * 60 * 1000,
    // An empty dropdown is the fallback the field is built for, so a provider
    // that cannot be reached must not retry three times behind an open form.
    retry: false,
  });
}

function listingKey(
  providerId: string,
  baseUrl: string | undefined,
  secretId: string | undefined,
  decision: boolean,
  region: ModelRegion | null,
) {
  return [
    ...qk.providers.models(providerId, baseUrl, secretId),
    ...(decision ? ["decisions"] : []),
    // A region narrows what is listed (Stav.ai): each one is its own list.
    ...(region ? ["region", region] : []),
  ];
}

/**
 * Where a listing is kept: per organization, because a listing read without a
 * key of its own is read with the organization's.
 */
function keptListingKey(queryKey: readonly unknown[]): unknown[] {
  return [useOrgStore.getState().activeOrgId, ...queryKey];
}

/**
 * Plan providers whose regional endpoint is set in the form: the listing goes to
 * that endpoint with the selected key, never to the vendor's general API.
 */
export const KEYED_PLAN_ENDPOINTS = [
  "zai",
  "kimi_code",
  "alibaba_coding_plan",
  "opencode_go",
  "ollama_cloud",
];

/** Providers whose catalog is read at a named endpoint with the profile's own key. */
export const KEYED_LISTINGS = [
  "stav",
  "otari",
  "cliproxyapi",
  "martllm",
  "requesty",
  "atlara",
  "straitly",
  "bf16",
  "worldrouter",
  "cheaper_inference",
  "hopscotch",
  "voight",
  "xindu",
  "aiapi_network",
  ...KEYED_PLAN_ENDPOINTS,
];

/** The picker and its background prefetch must send a profile's key to the same endpoint. */
export function profileListingEndpoint(provider: string, endpoint?: string | null) {
  return LISTED_AT_ENDPOINT.includes(provider) || KEYED_LISTINGS.includes(provider)
    ? (endpoint ?? undefined)
    : undefined;
}

/**
 * The models one provider offers, for the field where a model id is typed.
 *
 * Suggestions, never a constraint. A provider ships a model the morning after
 * this list was cached, and a picker that cannot express "that one" is a picker
 * somebody has to work around - so the field stays free text and this only
 * fills its dropdown.
 *
 * Cached for an hour rather than indefinitely: a catalog changes when a provider
 * ships something, which is on the order of weeks, but a deployment that added
 * its first key should not have to reload to see a list.
 *
 * `region` is the form's region for a provider that takes one (Stav.ai): the
 * list is then the models a profile in that region can run, so changing the
 * region lists again.
 */
export function useProviderModels(
  providerId: string,
  baseUrl?: string,
  secretId?: string,
  decision = false,
  region: ModelRegion | null = null,
) {
  const nextRefresh = useRef(false);
  const canRefresh =
    providerId !== "" &&
    !(providerId === "openai_chatgpt" && !secretId) &&
    !(LISTED_ONLY_AT_ENDPOINT.includes(providerId) && !baseUrl) &&
    !([...LISTED_WITH_KEY, ...KEYED_LISTINGS].includes(providerId) && baseUrl && !secretId);
  const { data, isFetching, refetch, error } = useQuery({
    ...providerModelsQuery(providerId, baseUrl, secretId, decision, region),
    queryFn: async () => {
      const requested = nextRefresh.current;
      nextRefresh.current = false;
      const listing = await requestProviderModels(
        providerId,
        baseUrl,
        secretId,
        decision,
        region,
        requested,
      );
      // A refresh asked for here is kept too, as the query's own read would be.
      if (!LIVE_LISTINGS.includes(providerId))
        keepPersisted(
          keptListingKey(listingKey(providerId, baseUrl, secretId, decision, region)),
          listing,
        );
      return listing;
    },
    enabled: canRefresh,
  });

  const refreshModels = useCallback(
    (options?: RefetchOptions) => {
      nextRefresh.current = true;
      return refetch(options);
    },
    [refetch],
  );

  // Both fields this fills choose a model to talk to, so a speech or embedding
  // model is not a suggestion (#2487). The field stays free text, so the ids
  // left out are returned too, for a form to refuse one typed in.
  const items = data?.items ?? [];
  const models = decision ? items : items.filter(runsAgents);
  const refused = decision
    ? []
    : items.filter((entry) => !runsAgents(entry)).map((entry) => entry.id);
  return {
    models,
    refused,
    source: data?.source ?? null,
    isLoading: isFetching,
    hasCachedListing: data !== undefined,
    error,
    refetch: refreshModels,
    canRefresh,
  };
}

/** One model that draws. */
export interface ImageModel {
  id: string;
  name: string;
  /** When to reach for this one rather than another. */
  description: string;
}

/** One provider that can draw, and what may be chosen on it. */
export interface ImageProvider {
  provider: string;
  name: string;
  models: ImageModel[];
}

interface ImageProviderList {
  items: ImageProvider[];
  total: number;
}

/**
 * The providers that can generate an image, and their models.
 *
 * Both halves are the server's answer rather than this file's. Whether a provider
 * can draw is `supported_native_tools()` on the SDK's model class - three can
 * today, and the answer is derived so an upgrade needs nothing here - and which
 * models it offers is `app/core/catalog/image_models.json`, so a model released
 * this morning is a catalog entry rather than a frontend release.
 *
 * A catalog, not a listing: no credential is read, and this says nothing about
 * what the organization has a key for. The secret field beside it does that.
 */
export interface SpeechToTextModel {
  id: string;
  name: string;
  description: string;
}

export interface SpeechToTextProvider {
  provider: string;
  name: string;
  models: SpeechToTextModel[];
}

interface SpeechToTextProviderList {
  items: SpeechToTextProvider[];
  total: number;
  /** ISO-639-1 codes a recording may be pinned to. */
  languages: string[];
}

/**
 * Which providers can transcribe a voice note, and with which models.
 *
 * The server's answer, like the image catalog beside it, and the filtering is the
 * part that matters: an entry whose credential is not a plain API key, or whose
 * API shape has no client, never reaches here - a picker entry that fails when
 * somebody sends a voice note is worse than one that is absent.
 *
 * A catalog, not a listing: no credential is read. Which keys a provider has is
 * the key picker's to say (`SpeechKeyField`), from the vault itself.
 */
export function useSpeechToTextProviders() {
  const { data, isLoading, isError } = useQuery({
    queryKey: qk.providers.speechToTextModels(),
    queryFn: () => apiClient.get<SpeechToTextProviderList>("/providers/speech-to-text-models"),
    retry: false,
  });

  return { providers: data?.items ?? [], languages: data?.languages ?? [], isLoading, isError };
}

export function useImageProviders() {
  const { data, isLoading, isError } = useQuery({
    queryKey: qk.providers.imageModels(),
    queryFn: () => apiClient.get<ImageProviderList>("/providers/image-models"),
    // Fixed until the platform is redeployed, like the provider catalog.
    staleTime: Infinity,
    retry: false,
  });

  return { providers: data?.items ?? [], isLoading, isError };
}

/** One voice a provider offers to every account. */
export interface TextToSpeechVoice {
  id: string;
  name: string;
  description: string;
}

/** One model that speaks, with the voices it can speak in. */
export interface TextToSpeechModel {
  id: string;
  name: string;
  description: string;
  max_characters: number;
  takes_instructions: boolean;
  /** Empty where the provider's voices belong to the account. */
  voices: TextToSpeechVoice[];
}

/** One provider that can speak, and what may be chosen on it. */
export interface TextToSpeechProvider {
  provider: string;
  name: string;
  formats: string[];
  /** Whether a binding names one of the account's own voices by id. */
  account_voices: boolean;
  models: TextToSpeechModel[];
}

interface TextToSpeechProviderList {
  items: TextToSpeechProvider[];
  total: number;
}

/**
 * The providers that can speak a text aloud, with their models and voices.
 *
 * The catalog is `app/core/catalog/text_to_speech_models.json`, served whole: a
 * model or a voice released this morning is a catalog entry rather than a frontend
 * release. ElevenLabs lists no voices because its voices belong to the account,
 * and `account_voices` says so. No credential is read.
 */
export function useTextToSpeechProviders() {
  const { data, isLoading, isError } = useQuery({
    queryKey: qk.providers.textToSpeechModels(),
    queryFn: () => apiClient.get<TextToSpeechProviderList>("/providers/text-to-speech-models"),
    // Fixed until the platform is redeployed, like the provider catalog.
    staleTime: Infinity,
    retry: false,
  });

  return { providers: data?.items ?? [], isLoading, isError };
}

/** One model that makes video, and what it can make. */
export interface VideoModel {
  id: string;
  name: string;
  description: string;
  min_seconds: number;
  max_seconds: number;
  /** Whether a call may ask for a length; where not, the model decides its own. */
  duration_choosable: boolean;
  /** The first is the default. */
  aspect_ratios: string[];
  /** The first is the default. */
  resolutions: string[];
  audio: "always" | "optional" | "never";
  first_frame: boolean;
}

/** One provider that can make video, and what may be chosen on it. */
export interface VideoProvider {
  provider: string;
  name: string;
  models: VideoModel[];
}

interface VideoProviderList {
  items: VideoProvider[];
  total: number;
}

/**
 * The providers that can make a video, and what each of their models can make.
 *
 * The catalog is `app/core/catalog/video_models.json`, served whole, so the
 * Builder offers only the lengths, shapes and resolutions the chosen model
 * renders. No credential is read.
 */
export function useVideoProviders() {
  const { data, isLoading, isError } = useQuery({
    queryKey: qk.providers.videoModels(),
    queryFn: () => apiClient.get<VideoProviderList>("/providers/video-models"),
    // Fixed until the platform is redeployed, like the provider catalog.
    staleTime: Infinity,
    retry: false,
  });

  return { providers: data?.items ?? [], isLoading, isError };
}

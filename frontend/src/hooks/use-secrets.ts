"use client";

import type { ChatGPTSignInKind } from "@/types/secrets";

import { useCallback, useMemo } from "react";
import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { apiClient } from "@/lib/api-client";
import { persistedQuery } from "@/lib/persisted-query";
import { invalidateSpeechSettings } from "@/lib/dictation-api";
import { qk } from "@/lib/query-keys";
import { resetCredentialCatalogs } from "@/lib/provider-catalog-cache";
import type {
  NewSecret,
  Secret,
  SecretEdit,
  SecretKindInfo,
  SecretKindList,
  SecretList,
  SecretPurposeList,
  SecretUpdated,
  SecretVisibility,
  StorableSecretKind,
} from "@/types/secrets";

/**
 * The organization's vault: secrets a capability can be bound to, and the
 * shapes they may take.
 *
 * Write-only, like a provider key. A value goes in and what comes back is a
 * name, a kind and four characters - there is no endpoint that returns a
 * plaintext, so nothing here can display one.
 *
 * The kinds are fetched rather than listed in code. Every form on this surface
 * is generated from the JSON Schema the server publishes, which is what keeps a
 * field added to `AwsCredentialsSecret` from being a field this app never
 * offers.
 */
/** How old a kept purpose list may be: it changes on redeploy, read again hourly. */
const KEPT_PURPOSES_AGE = 7 * 24 * 60 * 60 * 1000;

/**
 * What a secret can be for, kept in the browser: the model picker's provider
 * column is drawn from it, and should be there when the picker opens.
 */
export function secretPurposesQuery() {
  return queryOptions({
    queryKey: qk.secrets.purposes(),
    ...persistedQuery(
      qk.secrets.purposes(),
      () => apiClient.get<SecretPurposeList>("/secrets/purposes"),
      KEPT_PURPOSES_AGE,
    ),
    staleTime: 60 * 60 * 1000,
  });
}

/** The organization's secrets, as `useSecrets` reads them, for a prefetch. */
export function secretListQuery() {
  return queryOptions({
    queryKey: qk.secrets.list(),
    queryFn: () => apiClient.get<SecretList>("/secrets"),
  });
}

export function useSecrets({
  enabled = true,
  kindsEnabled = enabled,
}: { enabled?: boolean; kindsEnabled?: boolean } = {}) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("vault");
  const queryClient = useQueryClient();

  const secrets = useQuery({ ...secretListQuery(), enabled });

  const kinds = useQuery({
    queryKey: qk.secrets.kinds(),
    queryFn: () => apiClient.get<SecretKindList>("/secrets/kinds"),
    enabled: kindsEnabled,
    // The set of shapes changes when the platform is redeployed, never while a
    // dialog is open. Refetching it on every focus buys nothing.
    staleTime: Infinity,
  });

  const invalidate = useCallback(async () => {
    // Cancel an in-flight read before invalidating: invalidateQueries dedupes
    // its refetch onto a fetch already running, so a list read that began before
    // this mutation committed resolves with the pre-write list and the table
    // shows a stale count until a reload (#130, the same dedup race as #154).
    // Cancelling first forces a genuinely new post-commit fetch.
    await queryClient.cancelQueries({ queryKey: qk.secrets.list() });
    await queryClient.invalidateQueries({ queryKey: qk.secrets.list() });
    // An organization-visible key is one of the credentials speech to text is
    // sent with, so which providers are usable can change with it.
    await invalidateSpeechSettings(queryClient);
    await queryClient.cancelQueries({ queryKey: qk.connectedAccounts.all() });
    await queryClient.invalidateQueries({ queryKey: qk.connectedAccounts.all() });
  }, [queryClient]);

  // Neither writing mutation toasts its failure: a name already in use is the
  // refusal people actually hit, and it belongs beside the field that holds the
  // name rather than in a toast that takes it away again. The dialogs decide,
  // through `submitFailure`.
  const create = useMutation({
    mutationFn: (data: NewSecret) => apiClient.post<Secret>("/secrets", data),
    onSuccess: async (secret) => {
      await Promise.all([
        resetCredentialCatalogs(queryClient, secret.id, secret.purpose),
        invalidate(),
      ]);
      toast.success(t("secretStored", { name: secret.name, hint: secret.hint }));
    },
  });

  const rotate = useMutation({
    mutationFn: ({ id, ...data }: SecretEdit) =>
      apiClient.patch<SecretUpdated>(`/secrets/${id}`, data),
    onSuccess: async (secret, { id, value }) => {
      await Promise.all([
        ...(value === undefined ? [] : [resetCredentialCatalogs(queryClient, id, secret.purpose)]),
        invalidate(),
      ]);
      // Said in full because rotation is the one operation here that destroys
      // something: the id survives, so every agent bound to it keeps working,
      // and the value it used a second ago is gone.
      toast.success(t("secretRotated", { name: secret.name, hint: secret.hint }));
      // What became of the Dropbox authorization the new value replaced.
      if (secret.previous_authorization === "revoking") {
        toast.info(t("dropboxPreviousRevoking"));
      } else if (secret.previous_authorization === "kept") {
        toast.info(t("dropboxPreviousKept"));
      }
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) => apiClient.delete<void>(`/secrets/${id}`),
    onSuccess: async (_, id) => {
      // Read before the list is refetched: the row is gone from it afterwards.
      const kind = queryClient
        .getQueryData<SecretList>(qk.secrets.list())
        ?.items.find((item) => item.id === id)?.kind;
      await Promise.all([
        resetCredentialCatalogs(queryClient, id),
        invalidate(),
        queryClient.invalidateQueries({ queryKey: qk.housekeeping.everywhere() }),
      ]);
      toast.success(t(kind === "dropbox_app" ? "secretDeletedDropbox" : "secretDeleted"));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  return {
    secrets: secrets.data?.items ?? [],
    kinds: kinds.data?.items ?? [],
    isLoading: secrets.isLoading || kinds.isLoading,
    /**
     * Why the list is empty, when it is empty because the request failed.
     *
     * `GET /secrets` is gated on `secrets:view`, which a member editing
     * their own agent does not have - so a refusal arrives here as a 403 and an
     * empty array. Anything that says something *about the organization* on the
     * strength of an empty list ("no API key stored yet") has to look here
     * first, or it states as fact something it was never told.
     */
    listError: secrets.error,
    refetch: secrets.refetch,
    create,
    rotate,
    remove,
  };
}

/** The kind's published schema, or null while the catalog is still loading. */
export function kindInfo(
  kinds: readonly SecretKindInfo[],
  kind: StorableSecretKind,
): SecretKindInfo | null {
  return kinds.find((entry) => entry.kind === kind) ?? null;
}

const PROVIDER_PRIORITY: Readonly<Record<string, number>> = {
  openai: 0,
  openai_codex: 1,
  anthropic: 2,
  openrouter: 3,
};

/**
 * What a secret can be for.
 *
 * Fetched rather than listed in code: the model providers are generated from
 * the same table the runtime builds clients out of, so a copy here would drift
 * the moment one is added - and the symptom is a provider nobody can key.
 * Cached indefinitely; it changes on redeploy, not on a mutation.
 */
export function useSecretPurposes({ enabled = true }: { enabled?: boolean } = {}) {
  const { data, isLoading } = useQuery({ ...secretPurposesQuery(), enabled });

  const purposes = useMemo(
    () =>
      [...(data?.items ?? [])].sort(
        (a, b) => (PROVIDER_PRIORITY[a.id] ?? 4) - (PROVIDER_PRIORITY[b.id] ?? 4),
      ),
    [data],
  );
  return { purposes, isLoading };
}

/** What `POST /secrets/openai-codex` takes: a finished sign-in, and what to call it. */
export interface NewChatGPTSignIn {
  name: string;
  description?: string | null;
  visibility?: SecretVisibility;
  /** The whole address ChatGPT sent the browser to - it carries the code. */
  callback_url?: string;
  /** Codex only: an approved device sign-in, instead of a pasted address. */
  device_state?: string;
}

/**
 * Signing in with ChatGPT, the one secret nobody types.
 *
 * ChatGPT only redirects to `localhost:1455`, which a deployment elsewhere never
 * receives, so the sign-in ends on an address that does not load and the person
 * pastes it back. `start` mints the sign-in server-side and answers with where
 * to send them; `create` and `reconnect` redeem the pasted address once.
 */
export function useChatGPTSignIn(kind: ChatGPTSignInKind = "openai_codex") {
  const endpoint = kind === "openai_chatgpt" ? "openai-chatgpt" : "openai-codex";
  const t = useTranslations("vault");
  const queryClient = useQueryClient();

  const invalidate = useCallback(async () => {
    // The same cancel-then-invalidate as `useSecrets`, for the same dedup race.
    await queryClient.cancelQueries({ queryKey: qk.secrets.list() });
    await queryClient.invalidateQueries({ queryKey: qk.secrets.list() });
    await queryClient.cancelQueries({ queryKey: qk.providers.models("openai_chatgpt") });
    await queryClient.invalidateQueries({ queryKey: qk.providers.models("openai_chatgpt") });
  }, [queryClient]);

  const start = useMutation({
    mutationFn: () => apiClient.post<{ authorization_url: string }>(`/secrets/${endpoint}/sign-in`),
  });

  const create = useMutation({
    mutationFn: async (data: NewChatGPTSignIn) => {
      if (kind === "openai_codex") return apiClient.post<Secret>(`/secrets/${endpoint}`, data);
      const result = await apiClient.post<{ connection: Secret; plan_usage_granted: boolean }>(
        `/secrets/${endpoint}`,
        data,
      );
      if (!result.plan_usage_granted) toast.warning(t("chatgptPlanDeclined"));
      return result.connection;
    },
    onSuccess: async (secret) => {
      await invalidate();
      toast.success(t("secretStored", { name: secret.name, hint: secret.hint }));
    },
  });

  const reconnect = useMutation({
    mutationFn: async ({
      id,
      callback_url,
      device_state,
    }: {
      id: string;
      callback_url?: string;
      device_state?: string;
    }) => {
      if (kind === "openai_codex")
        return apiClient.put<Secret>(
          `/secrets/${id}/${endpoint}`,
          device_state !== undefined ? { device_state } : { callback_url },
        );
      const result = await apiClient.put<{ connection: Secret; plan_usage_granted: boolean }>(
        `/secrets/${id}/${endpoint}`,
        { callback_url },
      );
      if (!result.plan_usage_granted) toast.warning(t("chatgptPlanDeclined"));
      return result.connection;
    },
    onSuccess: async (secret) => {
      await invalidate();
      toast.success(t("chatgptReconnected", { name: secret.name }));
    },
  });

  return { start, create, reconnect };
}

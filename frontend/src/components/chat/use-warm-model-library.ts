"use client";

import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { useTenantId } from "@/hooks/use-organizations";
import { profileListingEndpoint, providerModelsQuery } from "@/hooks/use-model-providers";
import { secretListQuery, secretPurposesQuery } from "@/hooks/use-secrets";
import { subscriptionAccountsQuery } from "@/hooks/use-subscription-accounts";
import { loadModelPicker } from "./model-picker-panel";
import { useAuthStore } from "@/stores";
import type { ModelProfile, ProviderInfo } from "@/types/providers";

/**
 * Reads what the model library opens on while the page is idle: its code, the
 * providers, what is connected and the current provider's models. The panel then
 * opens on its lists rather than on a picture of them.
 */
export function useWarmModelLibrary(
  enabled: boolean,
  provider: string | undefined,
  profile: ModelProfile | undefined,
  catalog: readonly ProviderInfo[],
) {
  const client = useQueryClient();
  const tenant = useTenantId();
  const user = useAuthStore((state) => state.user?.id);
  const entry = catalog.find((candidate) => candidate.id === provider);
  const region = entry?.regions?.length ? (profile?.region ?? entry.regions[0]) : null;
  const personalGateway = catalog.some((candidate) => candidate.personal_gateway);
  const secretId = profile?.secret_id;
  const baseUrl = profile?.base_url;

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    const warm = async () => {
      void loadModelPicker();
      void client.prefetchQuery(secretPurposesQuery());
      if (personalGateway && tenant && user)
        void client.prefetchQuery(subscriptionAccountsQuery(`${tenant}:${user}`));
      await client.prefetchQuery(secretListQuery());
      if (cancelled || !provider || provider === "subscription_accounts") return;
      // The key the picker itself will list with: the profile's, else the first.
      const keys = (client.getQueryData(secretListQuery().queryKey)?.items ?? []).filter(
        (secret) => secret.purpose === provider,
      );
      const key = keys.find((secret) => secret.id === secretId) ?? keys[0];
      if (!key) return;
      void client.prefetchQuery(
        providerModelsQuery(
          provider,
          profileListingEndpoint(provider, baseUrl),
          key.id,
          false,
          region,
        ),
      );
    };
    const idle = window.requestIdleCallback?.(() => void warm());
    const timer = idle === undefined ? window.setTimeout(() => void warm(), 200) : undefined;
    return () => {
      cancelled = true;
      if (idle !== undefined) window.cancelIdleCallback(idle);
      window.clearTimeout(timer);
    };
  }, [enabled, client, tenant, user, provider, secretId, baseUrl, region, personalGateway]);
}

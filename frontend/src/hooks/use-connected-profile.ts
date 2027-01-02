"use client";

import { useLayoutEffect, useRef } from "react";
import { useTranslations } from "next-intl";

import { sameTokenPricing } from "@/components/agents/model-pricing";
import { useModelProviders } from "@/hooks";
import type { useSubscriptionAccounts } from "@/hooks/use-subscription-accounts";
import { hasKey, runsAgents } from "@/lib/model-profiles";
import type { SubscriptionProvider } from "@/lib/subscription-accounts-api";
import type { ModelProfile, TokenPricing } from "@/types/providers";

/** `label`, or `label (2)` and on when it is taken; a label is unique in an organization. */
function freeLabel(label: string, profiles: readonly ModelProfile[]): string {
  const base = label.slice(0, 128);
  let free = base;
  for (let index = 2; profiles.some((entry) => entry.label === free); index++) {
    const suffix = ` (${index})`;
    free = `${base.slice(0, 128 - suffix.length)}${suffix}`;
  }
  return free;
}

/**
 * The organization's profile for a model on a person's own subscription account:
 * the one it has, or a new one. Null when the form was left, or the person or
 * organization changed, while the account was being asked.
 */
export function useSubscriptionProfile({
  selectModel,
  isCurrentScope,
}: Pick<ReturnType<typeof useSubscriptionAccounts>, "selectModel" | "isCurrentScope">) {
  const names = useTranslations("subscriptionAccounts.providers");
  // Leaving the form while the account is asked creates nothing behind it.
  const shown = useRef(true);
  useLayoutEffect(() => {
    shown.current = true;
    return () => {
      shown.current = false;
    };
  }, []);
  const { createProfile, profiles } = useModelProviders({ silentCreate: true });
  return {
    pending: selectModel.isPending || createProfile.isPending,
    profileFor: async ({
      provider,
      account,
      model,
      pricing,
    }: {
      provider: SubscriptionProvider;
      /** The account's name in the gateway. */
      account: string;
      model: string;
      /** Rates of the person's own, given the model as the gateway pinned it. */
      pricing?: (pinned: string) => TokenPricing | null | undefined;
    }): Promise<ModelProfile | null> => {
      const selected = await selectModel.mutateAsync({ name: account, model });
      if (!shown.current || !isCurrentScope()) return null;
      const rates = pricing?.(selected.model);
      const existing = profiles.find(
        (entry) =>
          entry.provider === "subscription_accounts" &&
          entry.model === selected.model &&
          runsAgents(entry) &&
          (rates === undefined || sameTokenPricing(entry.custom_pricing ?? null, rates)),
      );
      const profile =
        existing ??
        (await createProfile.mutateAsync({
          provider: "subscription_accounts",
          model: selected.model,
          secret_id: null,
          label: freeLabel(`${names(provider)} · ${selected.model}`, profiles),
          ...(rates != null ? { custom_pricing: rates } : {}),
        }));
      return isCurrentScope() ? profile : null;
    },
  };
}

/** The organization's profile for a model on a provider's key, or on a server without one. */
export function useProviderProfile() {
  const { createProfile, profiles } = useModelProviders({ silentCreate: true });
  return {
    pending: createProfile.isPending,
    profileFor: ({
      provider,
      providerName,
      model,
      secretId,
      baseUrl,
    }: {
      provider: string;
      providerName: string;
      model: string;
      secretId: string | null;
      baseUrl?: string;
    }): Promise<ModelProfile> => {
      const existing = profiles.find(
        (entry) =>
          entry.provider === provider &&
          entry.model === model &&
          (entry.secret_id ?? null) === secretId &&
          (entry.base_url ?? null) === (baseUrl ?? null) &&
          runsAgents(entry) &&
          hasKey(entry),
      );
      if (existing) return Promise.resolve(existing);
      return createProfile.mutateAsync({
        provider,
        model,
        secret_id: secretId,
        label: freeLabel(`${providerName} · ${model}`, profiles),
        ...(baseUrl ? { base_url: baseUrl } : {}),
      });
    },
  };
}

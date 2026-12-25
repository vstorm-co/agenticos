"use client";

import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useTranslations } from "next-intl";

import { SubscriptionModelForm } from "@/components/agents/subscription-model-form";
import { SubscriptionSignInDialog } from "@/components/settings/subscription-accounts";
import { Button, Skeleton } from "@/components/ui";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { useSubscriptionProfile } from "@/hooks/use-connected-profile";
import { useSubscriptionAccounts } from "@/hooks/use-subscription-accounts";
import { runsAgents } from "@/lib/model-profiles";
import {
  listSubscriptionAccountModels,
  SUBSCRIPTION_MARK,
  SUBSCRIPTION_PROVIDERS,
  subscriptionBelongsTo,
  type SubscriptionAccount,
  type SubscriptionProvider,
} from "@/lib/subscription-accounts-api";
import { suggestedModel } from "@/lib/suggested-model";

import type { ModelReady } from "./model-source";
import { SourceRow, StepFailure, StepHeader } from "./source-parts";

/** The three most people already pay for; the rest wait behind "Other accounts". */
const COMMON = ["claude", "codex", "antigravity"] as const;
type Common = (typeof COMMON)[number];
/** What people call these accounts, rather than the coding tool behind the sign-in. */
const BRAND: Readonly<Record<Common, string>> = {
  claude: "Claude",
  codex: "ChatGPT",
  antigravity: "Gemini",
};
const isCommon = (provider: SubscriptionProvider): provider is Common =>
  (COMMON as readonly SubscriptionProvider[]).includes(provider);

/**
 * Which account to sign in with. A sign-in that succeeds goes straight on: the
 * account's everyday model is chosen, and only an account whose models cannot be
 * read asks which one.
 */
export function SubscriptionStep({ onBack, onReady }: { onBack: () => void; onReady: ModelReady }) {
  const t = useTranslations("modelSource");
  const names = useTranslations("subscriptionAccounts.providers");
  const accountsCopy = useTranslations("subscriptionAccounts");
  const actions = useSubscriptionAccounts();
  const { profileFor } = useSubscriptionProfile(actions);
  const [more, setMore] = useState(false);
  const [wanted, setWanted] = useState<SubscriptionProvider | null>(null);
  const [signingIn, setSigningIn] = useState(false);
  const [byHand, setByHand] = useState<SubscriptionProvider | null>(null);
  const items = actions.accounts.data?.items ?? [];
  const accountOf = (provider: SubscriptionProvider) =>
    items.find(
      (entry) => subscriptionBelongsTo(entry, provider) && !entry.disabled && !entry.unavailable,
    );
  const nameOf = (provider: SubscriptionProvider) =>
    isCommon(provider) ? BRAND[provider] : names(provider);

  const connect = async (provider: SubscriptionProvider, account: SubscriptionAccount) => {
    try {
      const model = suggestedModel(provider, await listSubscriptionAccountModels(account.name));
      const profile = model
        ? await profileFor({ provider, account: account.name, model })
        : undefined;
      // Left, or signed in as somebody else meanwhile: the answer is nobody's here.
      if (profile === null) return;
      if (profile && runsAgents(profile)) return onReady(profile, nameOf(provider));
    } catch {
      // The form below asks again and shows why, with the account's own list.
    }
    setByHand(provider);
    setWanted(null);
  };

  // An account is there, either from before or because its sign-in just finished.
  const account = wanted === null ? undefined : accountOf(wanted);
  const started = useRef<string | null>(null);
  const proceed = useEffectEvent(connect);
  useEffect(() => {
    if (wanted === null || account === undefined) return;
    const run = `${wanted}:${account.name}`;
    if (started.current === run) return;
    started.current = run;
    void proceed(wanted, account);
  }, [wanted, account]);

  const choose = (provider: SubscriptionProvider) => {
    started.current = null;
    setByHand(null);
    setWanted(provider);
    setSigningIn(accountOf(provider) === undefined);
  };

  if (byHand !== null)
    return (
      <>
        <StepHeader
          title={t("subscription.pick", { name: nameOf(byHand) })}
          onBack={() => setByHand(null)}
        />
        <div className="space-y-3 border-t p-4">
          <SubscriptionModelForm
            key={byHand}
            provider={byHand}
            onCreated={(profile) => onReady(profile, nameOf(byHand))}
          />
        </div>
      </>
    );

  const shown = more ? SUBSCRIPTION_PROVIDERS : COMMON;
  return (
    <>
      <StepHeader title={t("subscription.ask")} hint={t("subscription.then")} onBack={onBack} />
      {actions.accounts.error ? (
        <div className="flex flex-wrap items-center gap-3 border-t p-4">
          <StepFailure>{accountsCopy("loadFailed")}</StepFailure>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => void actions.accounts.refetch()}
          >
            {accountsCopy("retry")}
          </Button>
        </div>
      ) : actions.accounts.isLoading ? (
        <div className="space-y-2 border-t p-4">
          {COMMON.map((provider) => (
            <Skeleton key={provider} className="h-12 rounded-xl" />
          ))}
        </div>
      ) : (
        <ul className="divide-border/70 divide-y border-t">
          {shown.map((provider) => (
            <SourceRow
              key={provider}
              mark={<ProviderIcon provider={SUBSCRIPTION_MARK[provider]} />}
              title={nameOf(provider)}
              hint={isCommon(provider) ? t(`subscription.plan.${provider}`) : undefined}
              note={t(accountOf(provider) ? "subscription.signedIn" : "subscription.signIn")}
              pending={wanted === provider && account !== undefined}
              disabled={account !== undefined}
              onClick={() => choose(provider)}
            />
          ))}
        </ul>
      )}
      <footer className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 border-t px-4 py-3 text-xs">
        <p className="min-w-0 flex-1 basis-64">{t("subscription.personal")}</p>
        {!more && (
          <Button type="button" size="sm" variant="ghost" onClick={() => setMore(true)}>
            {t("subscription.more")}
          </Button>
        )}
      </footer>
      {wanted !== null && signingIn && (
        <SubscriptionSignInDialog
          key={`${actions.scope}:${wanted}`}
          provider={wanted}
          actions={actions}
          onClose={() => setSigningIn(false)}
        />
      )}
    </>
  );
}

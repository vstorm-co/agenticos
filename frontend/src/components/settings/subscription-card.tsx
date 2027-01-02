"use client";

import { RowActions } from "@/components/ui/row-actions";
import { Plus, Unplug } from "lucide-react";
import { useTranslations } from "next-intl";

import { SubscriptionAccountUsage } from "@/components/agents/subscription-account-usage";
import { Button } from "@/components/ui";
import { PreviewBand, PreviewChip } from "@/components/ui/preview-band";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { seedPastel } from "@/lib/avatar-blob";
import {
  SUBSCRIPTION_MARK,
  type SubscriptionAccount,
  type SubscriptionProvider,
} from "@/lib/subscription-accounts-api";

/**
 * One plan a person already pays for: whose it is, whether it is connected, and
 * how much of its limit is used.
 */
export function SubscriptionCard({
  provider,
  account,
  name,
  ready,
  disconnecting,
  onConnect,
  onDisconnect,
}: {
  provider: SubscriptionProvider;
  account: SubscriptionAccount | null;
  /** The account's address or label; empty while nothing is connected. */
  name: string;
  ready: boolean;
  disconnecting: boolean;
  onConnect: () => void;
  onDisconnect: () => void;
}) {
  const t = useTranslations("subscriptionAccounts");
  const models = useTranslations("modelSources");
  const works = account !== null && !account.disabled && !account.unavailable;
  return (
    <li className="bg-card flex flex-col rounded-2xl border p-5">
      <PreviewBand
        tint={seedPastel(provider)}
        className="h-24"
        chip={
          account && (
            <PreviewChip tone={works ? "live" : "off"}>
              {works ? models("connected") : t("unavailable")}
            </PreviewChip>
          )
        }
      >
        <span className="grid h-full place-items-center">
          <span className="bg-card grid size-13 place-items-center rounded-2xl">
            <ProviderIcon provider={SUBSCRIPTION_MARK[provider]} className="size-7" />
          </span>
        </span>
      </PreviewBand>
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold">{t(`providers.${provider}`)}</h3>
          <p className="text-muted-foreground truncate text-sm" title={name || undefined}>
            {account ? name : t("notConnected")}
          </p>
        </div>
        {account && (
          <RowActions
            name={name || t(`providers.${provider}`)}
            actions={[
              {
                key: "connect",
                label: t("connectAnother"),
                icon: Plus,
                disabled: !ready,
                onSelect: onConnect,
              },
              {
                key: "disconnect",
                label: t("disconnect"),
                icon: Unplug,
                destructive: true,
                disabled: disconnecting,
                onSelect: onDisconnect,
              },
            ]}
          />
        )}
      </div>
      <div className="mt-auto pt-4">
        {account ? (
          <SubscriptionAccountUsage account={account} compact />
        ) : (
          <Button variant="secondary" className="w-full" disabled={!ready} onClick={onConnect}>
            {t("connect")}
          </Button>
        )}
      </div>
    </li>
  );
}

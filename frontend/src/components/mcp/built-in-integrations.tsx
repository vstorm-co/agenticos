"use client";

import { useState } from "react";
import { Plus, Settings2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { CardStatus, McpServerCard } from "@/components/mcp/mcp-server-card";
import { Button } from "@/components/ui";
import {
  ConnectedAccountSetup,
  type AccountSetupTarget,
} from "@/components/vault/connected-account-setup";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { PROVIDER_PRODUCTS } from "@/components/vault/provider-products";
import {
  INTEGRATION_PROVIDERS,
  useConnectedAccounts,
  type IntegrationProvider,
} from "@/hooks/use-connected-accounts";
import { hereForMcpOAuthReturn } from "@/lib/mcp-oauth";
import type { McpAuthKind, McpServerStateFilter } from "@/types/mcp";
import { ProviderAccountsDialog } from "./provider-accounts-dialog";

const SERVICE_CATEGORY: Record<IntegrationProvider, string> = {
  google: "productivity",
  microsoft: "productivity",
  slack: "communication",
  imap: "communication",
  odoo: "crm",
};
const SERVICE_AUTH: Record<IntegrationProvider, readonly McpAuthKind[]> = {
  google: ["oauth"],
  microsoft: ["oauth"],
  slack: ["oauth", "token"],
  imap: ["token"],
  odoo: ["token"],
};

/** Long enough to come back from a consent screen and still see it plug in. */
const JUST_CONNECTED_MS = 60_000;

export const BUILT_IN_CATEGORIES = [...new Set(Object.values(SERVICE_CATEGORY))];

export function useBuiltInCatalog({
  enabled,
  query,
  category,
  auth,
  state,
}: {
  enabled: boolean;
  query: string;
  category: string;
  auth: McpAuthKind | "all";
  state: McpServerStateFilter;
}) {
  const t = useTranslations("pages.vault.connectedAccounts");
  const productName = useTranslations("capabilityGuide");
  const locale = useLocale();
  const accounts = useConnectedAccounts("personal", { provider: "all", enabled });
  const list = new Intl.ListFormat(locale, { style: "short", type: "conjunction" });
  const words = query.trim().toLocaleLowerCase(locale).split(/\s+/).filter(Boolean);
  return {
    ...accounts,
    entries: enabled
      ? INTEGRATION_PROVIDERS.flatMap((provider) => {
          if (category !== "all" && category !== SERVICE_CATEGORY[provider]) return [];
          if (auth !== "all" && !SERVICE_AUTH[provider].includes(auth)) return [];
          const connections = accounts.accounts.filter((account) => account.provider === provider);
          if (
            state !== "all" &&
            (accounts.isLoading ||
              accounts.error ||
              (state === "connected") !== connections.length > 0)
          )
            return [];
          const name = t(`setup.provider.${provider}`);
          const products = PROVIDER_PRODUCTS[provider];
          const description = products
            ? list.format(products.map(({ id }) => productName(`${id}.name`)))
            : t(`picker.products.${provider}`);
          const searchable = `${provider} ${name} ${description}`.toLocaleLowerCase(locale);
          return words.every((word) => searchable.includes(word))
            ? [{ provider, name, description, connections }]
            : [];
        })
      : [],
  };
}

export function BuiltInIntegrationCards({
  catalog,
}: {
  catalog: ReturnType<typeof useBuiltInCatalog>;
}) {
  const t = useTranslations("pages.mcp-servers");
  const mcp = useTranslations("mcp");
  const [setup, setSetup] = useState<AccountSetupTarget | null>(null);
  const [managing, setManaging] = useState<IntegrationProvider | null>(null);

  function connect(provider: IntegrationProvider) {
    setSetup({ owner: "personal", provider, returnTo: hereForMcpOAuthReturn() });
  }

  return (
    <>
      {catalog.entries.map(({ provider, name, description, connections }, index) => (
        <McpServerCard
          presentation="catalog"
          plugged={connections.some(
            (account) => Date.now() - Date.parse(account.created_at) < JUST_CONNECTED_MS,
          )}
          key={provider}
          name={name}
          icon={null}
          url={null}
          category={SERVICE_CATEGORY[provider]}
          mark={
            <ProviderIcon
              provider={provider}
              brand={provider}
              className="size-6 text-neutral-900"
            />
          }
          badge={
            connections.length > 0 && (
              <span className="text-muted-foreground shrink-0 text-xs">{t("builtIn")}</span>
            )
          }
          status={
            connections.length > 0 ? (
              mcp("onlyYou")
            ) : (
              <CardStatus tone="off">{mcp("notConnected")}</CardStatus>
            )
          }
          description={description}
          dataTour={index === 0 ? "personal-integration-accounts" : undefined}
          ring={
            connections.length
              ? {
                  tone: connections.some(
                    (account) => !account.needs_reconnect && !account.polling_failed,
                  )
                    ? "live"
                    : "off",
                  label: mcp(
                    connections.some(
                      (account) => !account.needs_reconnect && !account.polling_failed,
                    )
                      ? "connected"
                      : "stateDisabled",
                  ),
                }
              : undefined
          }
          onOpen={() => setManaging(provider)}
          actions={
            <>
              <Button
                size="icon-sm"
                variant="ghost"
                title={mcp("configureNamed", { name })}
                aria-label={mcp("configureNamed", { name })}
                onClick={() => setManaging(provider)}
              >
                <Settings2 aria-hidden />
              </Button>
              {connections.length > 0 ? (
                <Button
                  size="icon-sm"
                  variant="ghost"
                  title={mcp("connectAction")}
                  aria-label={mcp("connectAction")}
                  onClick={() => connect(provider)}
                >
                  <Plus aria-hidden />
                </Button>
              ) : (
                <Button size="sm" variant="outline" onClick={() => connect(provider)}>
                  {mcp("connectAction")}
                </Button>
              )}
              {connections.length > 0 && (
                <Button
                  size="sm"
                  variant="outline"
                  aria-label={mcp("manageConnectionsOn", { name, count: connections.length })}
                  onClick={() => setManaging(provider)}
                >
                  {mcp("onboarding.manage")}
                </Button>
              )}
            </>
          }
        />
      ))}
      {managing && !setup && (
        <ProviderAccountsDialog
          provider={managing}
          accounts={catalog.accounts.filter((account) => account.provider === managing)}
          onClose={() => setManaging(null)}
          onConnect={() => connect(managing)}
          onDisconnect={catalog.disconnect}
          onRepair={(account) =>
            setSetup({
              owner: "personal",
              provider: account.provider,
              account,
              returnTo: hereForMcpOAuthReturn(),
            })
          }
        />
      )}
      {setup && <ConnectedAccountSetup target={setup} onClose={() => setSetup(null)} />}
    </>
  );
}

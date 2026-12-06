"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { McpServerCard } from "@/components/mcp/mcp-server-card";
import { ErrorState } from "@/components/states";
import { Badge, Button, ListCard, Skeleton } from "@/components/ui";
import { BridgeAccessRequest } from "@/components/vault/account-credentials-source";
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
import { useIntegrationSetup } from "@/hooks/use-integration-setup";
import { getErrorMessage } from "@/lib/api-error";
import { hereForMcpOAuthReturn } from "@/lib/mcp-oauth";
import { ProviderAccountsDialog } from "./provider-accounts-dialog";

export function BuiltInIntegrations() {
  const t = useTranslations("pages.mcp-servers");
  const accountsText = useTranslations("pages.vault.connectedAccounts");
  const productName = useTranslations("capabilityGuide");
  const agentText = useTranslations("agents");
  const errors = useTranslations("errors");
  const locale = useLocale();
  const accounts = useConnectedAccounts("personal", { provider: "all" });
  const google = useIntegrationSetup("google");
  const microsoft = useIntegrationSetup("microsoft");
  const slack = useIntegrationSetup("slack");
  const bridge = {
    google: google.data?.bridge_status,
    microsoft: microsoft.data?.bridge_status,
    slack: slack.data?.bridge_status,
  };
  const needsBridgeAccess = Object.values(bridge).some(
    (status) => status === "disabled" || status === "unconfigured",
  );
  const [setup, setSetup] = useState<AccountSetupTarget | null>(null);
  const [managing, setManaging] = useState<IntegrationProvider | null>(null);
  const productList = new Intl.ListFormat(locale, { style: "short", type: "conjunction" });

  function connect(provider: IntegrationProvider, credentialsSource?: "own" | "agenticos") {
    setSetup({ owner: "personal", provider, credentialsSource, returnTo: hereForMcpOAuthReturn() });
  }

  return (
    <ListCard
      id="built-in-integrations"
      headerTour="personal-integration-accounts"
      title={t("builtInIntegrations")}
      counted={accountsText("personalDescription")}
      contentClassName="space-y-4"
    >
      {needsBridgeAccess && <BridgeAccessRequest />}
      {accounts.error && <ErrorState description={getErrorMessage(accounts.error, errors)} />}
      <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,18rem),1fr))] gap-3">
        {INTEGRATION_PROVIDERS.map((provider) => {
          const products = PROVIDER_PRODUCTS[provider];
          const oauth = provider !== "imap" && provider !== "odoo";
          const connected = accounts.accounts.filter((account) => account.provider === provider);
          return (
            <McpServerCard
              key={provider}
              name={accountsText(`setup.provider.${provider}`)}
              icon={null}
              url={null}
              mark={<ProviderIcon provider={provider} brand={provider} className="size-6" />}
              badge={<Badge variant="outline">{t("builtIn")}</Badge>}
              description={
                products
                  ? productList.format(products.map(({ id }) => productName(`${id}.name`)))
                  : accountsText(`picker.products.${provider}`)
              }
              status={
                accounts.isLoading ? (
                  <Skeleton className="h-4 w-16" />
                ) : connected.length > 0 ? (
                  <Button size="sm" variant="ghost" onClick={() => setManaging(provider)}>
                    {agentText("accountCount", { count: connected.length })}
                  </Button>
                ) : undefined
              }
              actions={
                <div className="flex flex-col items-end gap-1">
                  {oauth && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={bridge[provider] !== "ready"}
                      onClick={() => connect(provider, "agenticos")}
                    >
                      {accountsText("setup.continueAgenticos")}
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant={oauth ? "ghost" : "outline"}
                    onClick={() => connect(provider, oauth ? "own" : undefined)}
                  >
                    {accountsText(oauth ? "setup.ownCredentials" : "setup.connectDirect")}
                  </Button>
                </div>
              }
            />
          );
        })}
      </div>
      {managing && !setup && (
        <ProviderAccountsDialog
          provider={managing}
          accounts={accounts.accounts.filter((account) => account.provider === managing)}
          onClose={() => setManaging(null)}
          onDisconnect={accounts.disconnect}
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
    </ListCard>
  );
}

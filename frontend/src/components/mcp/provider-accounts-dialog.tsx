"use client";

import { Plus, Unlink } from "lucide-react";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { Button, ConfirmDialog } from "@/components/ui";
import { ConnectedAccountDialog } from "@/components/vault/connected-account-dialog";
import { ProviderIcon } from "@/components/vault/provider-icon";
import type { IntegrationProvider } from "@/hooks/use-connected-accounts";
import type { ConnectedAccount } from "@/types/mirage";

export function ProviderAccountsDialog({
  provider,
  accounts,
  onClose,
  onConnect,
  onRepair,
  onDisconnect,
}: {
  provider: IntegrationProvider;
  accounts: ConnectedAccount[];
  onClose: () => void;
  onConnect: () => void;
  onRepair: (account: ConnectedAccount) => void;
  onDisconnect: (id: string) => void;
}) {
  const t = useTranslations("pages.vault.connectedAccounts");
  const [disconnecting, setDisconnecting] = useState<ConnectedAccount | null>(null);

  return (
    <>
      <ConnectedAccountDialog
        title={t(`setup.provider.${provider}`)}
        description={t("personalTitle")}
        onClose={onClose}
        // With nothing connected the empty state carries the one action instead.
        primaryAction={
          accounts.length > 0 ? (
            <Button onClick={onConnect}>
              <Plus className="size-4" aria-hidden />
              {t("addAccount")}
            </Button>
          ) : undefined
        }
      >
        {accounts.length === 0 ? (
          <div className="flex flex-col items-center gap-3 px-4 py-8 text-center">
            <span className="bg-muted grid size-12 place-items-center rounded-xl">
              <ProviderIcon provider={provider} brand={provider} className="size-6" />
            </span>
            <div className="space-y-1">
              <p className="text-sm font-medium">{t("noPersonalAccounts")}</p>
              <p className="text-muted-foreground max-w-sm text-sm">
                {t("noPersonalAccountsHint", { provider: t(`setup.provider.${provider}`) })}
              </p>
            </div>
            <Button onClick={onConnect}>
              <Plus className="size-4" aria-hidden />
              {t("addAccount")}
            </Button>
          </div>
        ) : (
          <div className="divide-border divide-y">
            {accounts.map((account) => {
              const reconnect = account.needs_reconnect || account.polling_failed;
              return (
                <div
                  key={account.id}
                  className="flex flex-wrap items-center justify-between gap-3 py-3"
                >
                  <span className="bg-muted text-muted-foreground grid size-8 shrink-0 place-items-center rounded-full text-xs font-medium uppercase">
                    {account.email.slice(0, 1)}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{account.label || account.email}</p>
                    <p
                      className={
                        reconnect
                          ? "text-warning-ink truncate text-xs"
                          : "text-muted-foreground truncate text-xs"
                      }
                    >
                      {reconnect
                        ? t(account.needs_reconnect ? "needsReconnect" : "pollingFailed")
                        : account.label
                          ? account.email
                          : t(`setup.provider.${provider}`)}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      aria-label={t(reconnect ? "reconnectNamed" : "updateAccessNamed", {
                        email: account.email,
                      })}
                      onClick={() => onRepair(account)}
                    >
                      {t(reconnect ? "reconnect" : "updateAccess")}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={t("disconnect", { email: account.email })}
                      onClick={() => setDisconnecting(account)}
                    >
                      <Unlink className="size-4" aria-hidden />
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </ConnectedAccountDialog>
      {disconnecting && (
        <ConfirmDialog
          open
          onOpenChange={(open) => !open && setDisconnecting(null)}
          title={t("disconnectTitle", { email: disconnecting.email })}
          description={t("disconnectDetail")}
          confirmLabel={t("disconnectConfirm")}
          destructive
          onConfirm={() => {
            onDisconnect(disconnecting.id);
            setDisconnecting(null);
          }}
        />
      )}
    </>
  );
}

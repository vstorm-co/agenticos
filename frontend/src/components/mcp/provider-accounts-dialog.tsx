"use client";

import { Unlink } from "lucide-react";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { Button, ConfirmDialog } from "@/components/ui";
import { ConnectedAccountDialog } from "@/components/vault/connected-account-dialog";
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
      >
        <div className="divide-border max-w-3xl divide-y">
          {accounts.map((account) => {
            const reconnect = account.needs_reconnect || account.polling_failed;
            return (
              <div
                key={account.id}
                className="flex flex-wrap items-center justify-between gap-3 py-3"
              >
                <div className="min-w-0 flex-1 text-sm">
                  <p className="wrap-break-word">
                    {account.label ? `${account.label} — ${account.email}` : account.email}
                  </p>
                  {reconnect && (
                    <p className="text-muted-foreground text-xs">
                      {t(account.needs_reconnect ? "needsReconnect" : "pollingFailed")}
                    </p>
                  )}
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
          {accounts.length === 0 && (
            <p className="text-muted-foreground py-3 text-sm">{t("noPersonalAccounts")}</p>
          )}
        </div>
        <Button size="sm" className="mt-4" onClick={onConnect}>
          {t("addAccount")}
        </Button>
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

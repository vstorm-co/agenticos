"use client";

import { useState } from "react";
import { CheckCircle2, KeyRound, Plug, UserRoundCog } from "lucide-react";
import { useTranslations } from "next-intl";
import { useQueryClient } from "@tanstack/react-query";
import { AddSecretDialog } from "@/components/vault/secret-dialog";
import { qk } from "@/lib/query-keys";
import { toast } from "sonner";

import { BrandIcon } from "@/components/icons/brand-icon";
import Link from "next/link";

import { MailboxInterval } from "@/components/triggers/mailbox-interval";
import { Button, ConfirmDialog, Skeleton } from "@/components/ui";
import { usePermissions, usePortals, useSecrets } from "@/hooks";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { portalConnectUrl } from "@/lib/portal-connect";
import { coversOrganization, Perm } from "@/types/permissions";

/** Which portal's account a step works through, and the mark that shows it. */
export interface TriggerAccount {
  portal: string;
  brand: "gmail" | "microsoft" | "github";
  /** The step changes mail, so the grant must also hold the portal's write scopes. */
  writes?: boolean;
}

/** The steps that work through a connected account: triggers that listen, and Outlook's mark. */
export const ACCOUNT_TRIGGERS: Record<string, TriggerAccount> = {
  "trigger.gmail": { portal: "google", brand: "gmail" },
  "trigger.outlook": { portal: "microsoft", brand: "microsoft" },
  "trigger.github": { portal: "github", brand: "github" },
  "outlook.message.mark": { portal: "microsoft", brand: "microsoft", writes: true },
};

/**
 * The organization's account a trigger step listens through, and connecting it.
 *
 * A Gmail or Outlook trigger has nothing to listen to until a mailbox is connected, and a
 * GitHub trigger registers its own hook only through an account that may manage
 * webhooks - so the step says which it has, where the builder is, rather than
 * leaving it to a refused publish or a hook nobody registered. Connecting is the
 * portal catalog's own flow, and needs `mcp:manage` as it does there.
 */
export function PortalAccount({ account }: { account: TriggerAccount }) {
  const t = useTranslations("workflows.portalAccount");
  const tPortals = useTranslations("portals");
  const tErrors = useTranslations("errors");
  const { can, scopeOf } = usePermissions();
  const canManagePortals = coversOrganization(scopeOf(Perm.mcpManage));
  const { items, isLoading } = usePortals();
  const [busy, setBusy] = useState(false);
  const [addingCredentials, setAddingCredentials] = useState(false);
  const [switching, setSwitching] = useState(false);
  const item = items.find((one) => one.portal.key === account.portal);

  if (isLoading) return <Skeleton className="h-14 w-full" />;
  if (item === undefined) return null;

  // A native account can back a trigger. Mailbox workflows need a portal grant.
  const nativeOnly =
    account.brand !== "github" &&
    item.portal.connection_choices?.some((choice) => choice.id === item.portal.connection_id);
  const action = nativeOnly ? "connect" : item.action;
  const ready = action === "create";
  // A grant consented before writing was asked for still reads: only reconnecting adds it.
  const readOnly = ready && account.writes === true && !item.portal.connection_covers_write_scopes;
  const status = readOnly ? "readOnly" : ready ? "ready" : action;
  const blockedBy = item.portal.connect_blocked_by;

  const connect = async () => {
    setBusy(true);
    try {
      window.location.assign(await portalConnectUrl(item));
    } catch (caught) {
      toast.error(getErrorMessage(caught, tErrors, tPortals("couldNotConnect")));
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-wrap items-start gap-3 rounded-lg border p-4">
      <BrandIcon name={account.brand} className="mt-0.5 h-4 w-4 shrink-0" />
      <div className="min-w-0 flex-1 space-y-1">
        <p className="flex items-center gap-1.5 text-sm font-medium">
          {item.portal.name}
          {ready && !readOnly && (
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
          )}
        </p>
        <p className="text-muted-foreground text-xs">
          {t(`${account.writes ? "outlookMark" : account.brand}.${status}`)}
        </p>
        {!ready && blockedBy !== null && (
          <p className="text-muted-foreground text-xs">
            {t(`blocked.${blockedBy}`, { portal: item.portal.name })}{" "}
            {blockedBy !== "oauth_unavailable" && (
              <Link href={ROUTES.VAULT} className="underline underline-offset-2">
                {t("openVault")}
              </Link>
            )}
          </p>
        )}
        {!ready &&
          blockedBy === "oauth_app_secret" &&
          item.portal.oauth_app_kind != null &&
          canManagePortals &&
          can(Perm.secretsCreate) && (
            <div className="pt-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => setAddingCredentials(true)}
              >
                <KeyRound className="size-3.5" aria-hidden />
                {tPortals("addCredentials")}
              </Button>
              {addingCredentials && (
                <PortalCredentials
                  purposeId={item.portal.oauth_app_kind}
                  onOpenChange={setAddingCredentials}
                />
              )}
            </div>
          )}
        {ready && account.brand !== "github" && !account.writes && (
          <div className="pt-1">
            <MailboxInterval portal={item.portal} canManage={canManagePortals} />
          </div>
        )}
      </div>
      {(!ready || readOnly) && blockedBy === null && canManagePortals && (
        <Button variant="outline" size="sm" disabled={busy} onClick={() => void connect()}>
          <Plug className="h-4 w-4" />
          {t(action === "connect" ? "connect" : "reconnect")}
        </Button>
      )}
      {/* A connected grant may still be the wrong account (one without access to the
          mailbox): re-consenting replaces the portal's single grant, so it is confirmed. */}
      {ready &&
        !readOnly &&
        account.brand !== "github" &&
        blockedBy === null &&
        canManagePortals && (
          <>
            <Button variant="outline" size="sm" disabled={busy} onClick={() => setSwitching(true)}>
              <UserRoundCog className="h-4 w-4" />
              {t("useAnotherAccount")}
            </Button>
            <ConfirmDialog
              open={switching}
              onOpenChange={setSwitching}
              title={t("switchTitle", { portal: item.portal.name })}
              description={t("switchDescription", { portal: item.portal.name })}
              confirmLabel={t("switchConfirm")}
              loading={busy}
              onConfirm={connect}
            />
          </>
        )}
    </div>
  );
}

function PortalCredentials({
  purposeId,
  onOpenChange,
}: {
  purposeId: string;
  onOpenChange: (open: boolean) => void;
}) {
  const { kinds, create } = useSecrets();
  const client = useQueryClient();
  return (
    <AddSecretDialog
      open
      onOpenChange={onOpenChange}
      kinds={kinds}
      purposeId={purposeId}
      isPending={create.isPending}
      onSubmit={async (data) => {
        const stored = await create.mutateAsync({ ...data, visibility: "org" });
        await client.invalidateQueries({ queryKey: qk.portals.catalog() });
        return stored;
      }}
    />
  );
}

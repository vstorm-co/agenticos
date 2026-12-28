"use client";

import { useState } from "react";
import { Broom, Lock, Plug, Plus } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { PageHeader } from "@/components/dashboard/page-header";
import { ConnectedAccountPicker } from "@/components/vault/connected-account-picker";
import { IntegrationProviders } from "@/components/vault/integration-providers";
import { HousekeepingBanner, REVIEW, ReviewFilter } from "@/components/housekeeping";
import { VaultTable } from "@/components/vault/vault-table";
import {
  Button,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  ListCardEmpty,
} from "@/components/ui";
import { ErrorState } from "@/components/states";
import { SharingPanel } from "@/components/sharing/sharing-panel";
import { AddSecretDialog, RotateSecretDialog } from "@/components/vault/secret-dialog";
import { useMcpOAuthOutcome, usePermissions, useSecretPurposes, useSecrets } from "@/hooks";
import { useDropboxAuthorize } from "@/hooks/use-dropbox-authorize";
import { useAuthStore, useOrgStore } from "@/stores";
import { takeDropboxDraft, type DropboxDraft } from "@/lib/dropbox-draft";
import type { DropboxOutcome } from "@/lib/dropbox-outcome";
import { useDropboxHold } from "@/hooks/use-dropbox-hold";
import { useDropboxOutcome } from "@/hooks/use-dropbox-outcome";
import { useConnectedAccounts } from "@/hooks/use-connected-accounts";
import {
  ConnectedAccountSetup,
  type AccountSetupTarget,
} from "@/components/vault/connected-account-setup";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { useUrlState } from "@/hooks/use-url-state";
import { getErrorMessage } from "@/lib/api-error";
import { Perm } from "@/types/permissions";
import type { Secret } from "@/types/secrets";
import type { ConnectedAccount } from "@/types/mirage";
import { cn } from "@/lib/utils";
import { DIALOG_FORM, DIALOG_SCROLL } from "@/lib/dialog-sizes";

const SECRET_TYPES = ["secret"] as const;

export default function VaultPage() {
  const t = useTranslations("pages.vault");
  const ta = useTranslations("pages.vault.connectedAccounts");
  const tErrors = useTranslations("errors");
  const common = useTranslations("common");
  const [picking, setPicking] = useState(false);
  const [setup, setSetup] = useState<AccountSetupTarget | null>(null);
  const { can } = usePermissions();
  const canCreate = can(Perm.secretsCreate);
  const canList = can(Perm.secretsView);
  const {
    secrets: storedSecrets,
    kinds,
    isLoading: secretsLoading,
    listError,
    refetch: retrySecrets,
    create: createSecret,
    rotate: rotateSecret,
    remove: removeSecret,
  } = useSecrets({ enabled: canList, kindsEnabled: canList || canCreate });
  const secrets = canList ? storedSecrets : [];
  const { purposes } = useSecretPurposes({ enabled: canList || canCreate });
  const canViewOrganization = can(Perm.connectionsView);
  const canManageOrganization = canViewOrganization && can(Perm.mcpManage);
  const personal = useConnectedAccounts("personal", { provider: "all" });
  const organization = useConnectedAccounts("organization", {
    enabled: canViewOrganization,
    provider: "all",
  });
  const accounts = [...personal.accounts, ...(canViewOrganization ? organization.accounts : [])];
  const loading =
    secretsLoading || personal.isLoading || (canViewOrganization && organization.isLoading);
  const errors = [
    canList && listError,
    personal.error,
    ...(canViewOrganization ? [organization.error] : []),
  ].filter(Boolean);
  const [secretOpen, setSecretOpen] = useState(false);
  const [rotating, setRotating] = useState<Secret | null>(null);
  const [sharing, setSharing] = useState<Secret | null>(null);
  const [disconnecting, setDisconnecting] = useState<ConnectedAccount | null>(null);
  const [deleting, setDeleting] = useState<Secret | null>(null);
  const th = useTranslations("housekeeping");
  const [shown, setShown] = useUrlState("show");
  const reviewing = shown === "review";
  const suggestions = useHousekeepingFindings(SECRET_TYPES);
  const reviewOf = (secret: Secret) => {
    const finding = suggestions.findingFor("secret", secret.id);
    return finding && secret.can_edit === true
      ? {
          finding,
          actions: [
            {
              key: "delete",
              label: th("actions.delete"),
              destructive: true,
              onSelect: () => setDeleting(secret),
            },
          ],
        }
      : undefined;
  };
  const listed = reviewing ? secrets.filter((secret) => reviewOf(secret) !== undefined) : secrets;
  const canManageAccount = (account: ConnectedAccount) =>
    account.owner === "personal" || (canManageOrganization && account.can_manage === true);
  const connect = (account: ConnectedAccount) =>
    setSetup({ owner: account.owner, provider: account.provider, account });
  useMcpOAuthOutcome();
  const hold = useDropboxHold();
  // Whether the Add dialog was opened by a grant coming back from Dropbox, which is what
  // keeps it on Dropbox while the grant is dropped and authorized again.
  const [fromDropbox, setFromDropbox] = useState(false);
  // A failed authorization of a new credential comes back to the dialog it left, with what
  // was typed (not the app secret) and why it failed.
  const [failureCount, setFailureCount] = useState(0);
  const [failure, setFailure] = useState<{
    outcome: DropboxOutcome;
    draft: DropboxDraft | null;
  } | null>(null);
  useDropboxOutcome({
    onCreateFailed: async (outcome) => {
      const { user, sessionGeneration } = useAuthStore.getState();
      const orgId = useOrgStore.getState().activeOrgId;
      const draft = await takeDropboxDraft({ userId: user?.id ?? null, orgId });
      if (
        sessionGeneration !== useAuthStore.getState().sessionGeneration ||
        orgId !== useOrgStore.getState().activeOrgId
      ) {
        return;
      }
      setFailure({ outcome, draft });
      setFailureCount((count) => count + 1);
      setFromDropbox(true);
      setSecretOpen(true);
    },
    onHeld: async () => {
      // The dialog opens on arrival and then belongs to the person: clearing the hold
      // (an expired Save, a different kind) must not close it under them.
      if (await hold.load()) {
        setFailure(null);
        setFromDropbox(true);
        setSecretOpen(true);
      }
    },
  });
  const dropbox = useDropboxAuthorize();

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <PageHeader
        title={t("vault")}
        description={t("pageDescription")}
        secondaryActions={
          <div className="flex items-center gap-2">
            {canViewOrganization && <IntegrationProviders />}
            <Button
              variant="outline"
              disabled={personal.isConnecting || organization.isConnecting}
              onClick={() => setPicking(true)}
            >
              <Plug className="size-4" aria-hidden />
              {t("connectAccount")}
            </Button>
          </div>
        }
        actions={
          canCreate ? (
            <Button
              data-phone-create
              data-tour="vault-new"
              disabled={secretsLoading}
              onClick={() => setSecretOpen(true)}
            >
              <Plus className="size-4" />
              <span className="max-md:sr-only">{t("addKey")}</span>
            </Button>
          ) : undefined
        }
      />
      <HousekeepingBanner
        list="secrets"
        resourceTypes={SECRET_TYPES}
        onReview={() => setShown("review")}
      />
      {(secrets.length > 0 || reviewing) && (
        <ReviewFilter
          value={reviewing ? REVIEW : "all"}
          onValueChange={(value) => setShown(value === REVIEW ? REVIEW : null)}
          options={[{ value: "all", label: t("filterAll") }]}
          resourceTypes={SECRET_TYPES}
          aria-label={t("filterLabel")}
        />
      )}
      <div
        data-tour="vault-keys"
        className="md:bg-card flex min-h-0 flex-1 flex-col md:overflow-hidden md:rounded-xl md:border"
      >
        {errors.map((error, index) => (
          <ErrorState
            key={index}
            description={getErrorMessage(error, tErrors)}
            cta={{
              label: common("retry"),
              onClick: () => {
                if (canList) void retrySecrets();
                void personal.refetch();
                if (canViewOrganization) void organization.refetch();
              },
            }}
            className="m-5"
          />
        ))}
        {reviewing && suggestions.error && (
          <ErrorState
            description={getErrorMessage(suggestions.error, tErrors)}
            cta={{ label: common("retry"), onClick: suggestions.refetch }}
            className="m-5"
          />
        )}
        {(errors.length === 0 || loading || secrets.length > 0 || accounts.length > 0) && (
          <VaultTable
            empty={
              errors.length > 0 ? (
                <></>
              ) : reviewing ? (
                <ListCardEmpty
                  icon={Broom}
                  title={t("nothingToReview")}
                  description={t("nothingToReviewDetail")}
                  onClearFilters={() => setShown(null)}
                />
              ) : (
                <ListCardEmpty icon={Lock} title={t("emptyTitle")} description={t("emptyDetail")} />
              )
            }
            secrets={listed}
            purposes={purposes}
            accounts={reviewing ? [] : accounts}
            loading={loading || (reviewing && suggestions.isLoading)}
            review={reviewOf}
            canManageAccount={canManageAccount}
            onShare={setSharing}
            onRotate={setRotating}
            onDelete={(secret) => removeSecret.mutate(secret.id)}
            onAuthorizeAgain={(secret) =>
              dropbox.reauthorize.mutate(secret.id, {
                onError: (error) => toast.error(getErrorMessage(error, tErrors)),
              })
            }
            onReconnectAccount={connect}
            onDisconnectAccount={setDisconnecting}
          />
        )}
      </div>
      {picking && (
        <ConnectedAccountPicker
          allowOrganization={canManageOrganization}
          initialOwner={canManageOrganization ? "organization" : "personal"}
          onClose={() => setPicking(false)}
          onSelect={(target) => {
            setPicking(false);
            setSetup(target);
          }}
        />
      )}
      {setup && <ConnectedAccountSetup target={setup} onClose={() => setSetup(null)} />}
      {deleting && (
        <ConfirmDialog
          open
          onOpenChange={(open) => {
            if (!open) setDeleting(null);
          }}
          title={common("deleteNamedConfirm", { name: deleting.name })}
          description={t("deleteUnreferenced")}
          confirmLabel={common("delete")}
          destructive
          loading={removeSecret.isPending}
          onConfirm={() => removeSecret.mutate(deleting.id, { onSuccess: () => setDeleting(null) })}
        />
      )}
      {disconnecting && (
        <ConfirmDialog
          open
          onOpenChange={(open) => {
            if (!open) setDisconnecting(null);
          }}
          title={ta("disconnectTitle", { email: disconnecting.email })}
          description={ta("disconnectDetail")}
          confirmLabel={ta("disconnectConfirm")}
          destructive
          onConfirm={() => {
            (disconnecting.owner === "personal" ? personal : organization).disconnect(
              disconnecting.id,
            );
            setDisconnecting(null);
          }}
        />
      )}
      {/* Made again when a grant comes back from Dropbox, so the dialog starts from what
          was typed before leaving; opened on arrival and kept open while the person works in it. */}
      <AddSecretDialog
        key={`${hold.generation}:${failureCount}`}
        open={canCreate && secretOpen}
        onOpenChange={(open) => {
          if (!open) {
            setSecretOpen(false);
            setFromDropbox(false);
            // The failure answered the reopened dialog; the next Add starts plain.
            setFailure(null);
          }
        }}
        kinds={kinds}
        onSubmit={createSecret.mutateAsync}
        isPending={createSecret.isPending}
        dropboxHold={hold}
        purposeId={fromDropbox ? "dropbox" : undefined}
        dropboxFailure={failure?.outcome}
        initial={
          hold.held
            ? {
                name: hold.held.name,
                description: hold.held.description,
                visibility: hold.held.visibility,
              }
            : failure?.draft
              ? {
                  name: failure.draft.name,
                  description: failure.draft.description,
                  visibility: failure.draft.visibility,
                  value: { app_key: failure.draft.app_key },
                }
              : undefined
        }
      />

      {/* Sharing lives behind a per-row dialog rather than a detail page: a
          secret has nothing else to show - the value is unreadable by design -
          so a page for one would be a page containing only this panel. */}
      <Dialog open={sharing !== null} onOpenChange={(open) => !open && setSharing(null)}>
        <DialogContent className={cn(DIALOG_SCROLL, DIALOG_FORM)}>
          <DialogHeader>
            <DialogTitle>{t("accessTo", { name: sharing?.name ?? "" })}</DialogTitle>
            <DialogDescription>{t("whoCanBindKey")}</DialogDescription>
          </DialogHeader>
          {sharing && (
            <SharingPanel
              resourceType="secret"
              resourceId={sharing.id}
              canManage={sharing.can_edit === true}
            />
          )}
        </DialogContent>
      </Dialog>

      <RotateSecretDialog
        secret={rotating}
        onOpenChange={(open) => !open && setRotating(null)}
        kinds={kinds}
        onSubmit={rotateSecret.mutateAsync}
        isPending={rotateSecret.isPending}
      />
    </div>
  );
}

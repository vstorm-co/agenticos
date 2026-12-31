"use client";

import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button } from "@/components/ui";
import { SectionCard } from "@/components/settings/settings-section";
import { useActingCredentials, useRevokeActingCredentials } from "@/hooks/use-acting-credentials";
import type { ActingCredential } from "@/types/credentials";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

/** Each thing that acts as the person, with where it lives - what revoking would end. */
export function ActingCredentialSummary({ items }: { items: ActingCredential[] }) {
  const t = useTranslations("actingCredentials");
  return (
    <ul className="divide-border border-border divide-y border-y text-sm">
      {items.map((item) => (
        <li key={`${item.kind}:${item.id}`} className="flex flex-wrap gap-x-2 py-2">
          <span className="text-muted-foreground">{t(`kind.${item.kind}`)}</span>
          <span className="font-medium wrap-anywhere">{item.name}</span>
          {item.organization_name !== null && (
            <span className="text-muted-foreground">
              {t("inOrganization", { organization: item.organization_name })}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

/**
 * Everything that acts as the person without a session, and ending it all at once.
 *
 * Signing out everywhere ends sessions only; an API key, a connected
 * application, a linked chat account or a routine's signing secret outlives it.
 */
export function ActingCredentialsSection() {
  const t = useTranslations("actingCredentials");
  const credentials = useActingCredentials();
  const revoke = useRevokeActingCredentials();
  const items = credentials.data?.items ?? [];
  // Nothing outlives a sign-out: the card would only say so, so it stays away.
  if (!credentials.isError && !credentials.isLoading && items.length === 0) return null;

  const revokeAll = async () => {
    try {
      const revoked = await revoke.mutateAsync();
      toast.success(
        t("revoked", {
          count: Object.values(revoked).reduce((total, count) => total + count, 0),
        }),
      );
    } catch {
      toast.error(t("failedRevoke"));
    }
  };

  return (
    <SectionCard
      framed
      title={t("title")}
      description={t("description")}
      action={
        items.length > 0 && (
          <ConfirmDialog
            trigger={
              <Button variant="outline" size="sm" loading={revoke.isPending}>
                {t("revokeAll")}
              </Button>
            }
            title={t("confirmTitle")}
            description={t("confirmDescription")}
            cancelLabel={t("cancel")}
            confirmLabel={t("revokeAll")}
            destructive
            onConfirm={() => void revokeAll()}
          >
            <ActingCredentialSummary items={items} />
          </ConfirmDialog>
        )
      }
    >
      {credentials.isError ? (
        <p role="alert" className="text-destructive-ink text-sm">
          {t("failedLoad")}
        </p>
      ) : credentials.isLoading ? null : (
        <ActingCredentialSummary items={items} />
      )}
    </SectionCard>
  );
}

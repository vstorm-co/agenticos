"use client";

import { ShieldOff } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
  Button,
} from "@/components/ui";
import { SectionCard } from "@/components/settings/settings-section";
import { useActingCredentials, useRevokeActingCredentials } from "@/hooks/use-acting-credentials";
import type { ActingCredential } from "@/types/credentials";

/** Each thing that acts as the person, with where it lives - what revoking would end. */
export function ActingCredentialSummary({ items }: { items: ActingCredential[] }) {
  const t = useTranslations("actingCredentials");
  if (items.length === 0) {
    return <p className="text-muted-foreground text-sm">{t("none")}</p>;
  }
  return (
    <ul className="divide-border divide-y rounded-lg border text-sm">
      {items.map((item) => (
        <li key={`${item.kind}:${item.id}`} className="flex flex-wrap gap-x-2 px-3 py-2">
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

  const revokeAll = async () => {
    try {
      const revoked = await revoke.mutateAsync();
      toast.success(
        t("revoked", {
          count:
            revoked.api_keys +
            revoked.connected_apps +
            revoked.chat_accounts +
            revoked.routine_secrets,
        }),
      );
    } catch {
      toast.error(t("failedRevoke"));
    }
  };

  return (
    <SectionCard
      icon={ShieldOff}
      title={t("title")}
      description={t("description")}
      action={
        items.length > 0 ? (
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="outline" size="sm" loading={revoke.isPending}>
                {t("revokeAll")}
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>{t("confirmTitle")}</AlertDialogTitle>
                <AlertDialogDescription>{t("confirmDescription")}</AlertDialogDescription>
              </AlertDialogHeader>
              <ActingCredentialSummary items={items} />
              <AlertDialogFooter>
                <AlertDialogCancel>{t("cancel")}</AlertDialogCancel>
                <AlertDialogAction onClick={() => void revokeAll()}>
                  {t("revokeAll")}
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        ) : undefined
      }
    >
      {credentials.isError ? (
        <p role="alert" className="text-destructive text-sm">
          {t("failedLoad")}
        </p>
      ) : credentials.isLoading ? null : (
        <ActingCredentialSummary items={items} />
      )}
    </SectionCard>
  );
}

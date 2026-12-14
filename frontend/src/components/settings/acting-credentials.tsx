"use client";

import { useEffect, useId, useState } from "react";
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
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Label,
} from "@/components/ui";
import { SectionCard } from "@/components/settings/settings-section";
import {
  useActingCredentials,
  useDismissCredentialReview,
  useRevokeActingCredentials,
} from "@/hooks/use-acting-credentials";
import { useAuthStore } from "@/stores/auth-store";
import type { ActingCredential } from "@/types/credentials";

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
        )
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

/** The unticked choice, in the change and reset forms, to end what acts as the person too. */
export function RevokeCredentialsChoice({
  checked,
  onCheckedChange,
  disabled,
}: {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  disabled?: boolean;
}) {
  const t = useTranslations("actingCredentials");
  const id = useId();
  return (
    <div className="flex items-start gap-2.5">
      <Checkbox
        id={id}
        checked={checked}
        disabled={disabled}
        onCheckedChange={(value) => onCheckedChange(value === true)}
        aria-describedby={`${id}-hint`}
        className="mt-0.5"
      />
      <div className="space-y-0.5">
        <Label htmlFor={id} className="text-sm font-medium">
          {t("alsoRevoke")}
        </Label>
        <p id={`${id}-hint`} className="text-muted-foreground text-xs">
          {t("alsoRevokeHint")}
        </p>
      </div>
    </div>
  );
}

/**
 * What a password change or reset left acting as the person, shown once after it.
 *
 * Mounted in the console's layout. It reads only the signed-in account until the
 * account says a review is open, and an administrator acting as the person never
 * sees it: the choice is the person's.
 */
export function CredentialReviewPrompt() {
  const open = useAuthStore((s) => Boolean(s.user?.credential_review_at) && !s.user?.impersonation);
  return open ? <CredentialReview /> : null;
}

function CredentialReview() {
  const t = useTranslations("actingCredentials");
  const credentials = useActingCredentials(true, { fresh: true });
  const revoke = useRevokeActingCredentials();
  const dismiss = useDismissCredentialReview();
  const [closed, setClosed] = useState(false);
  const items = credentials.isFetchedAfterMount ? (credentials.data?.items ?? []) : [];
  const nothingLeft =
    credentials.isFetchedAfterMount && credentials.isSuccess && items.length === 0;
  const settle = dismiss.mutate;
  // Revoked one by one since the change: there is nothing left to review.
  useEffect(() => {
    if (nothingLeft) settle();
  }, [nothingLeft, settle]);
  if (closed || items.length === 0) return null;

  const keep = async () => {
    setClosed(true);
    try {
      await dismiss.mutateAsync();
    } catch {
      toast.error(t("failedDismiss"));
    }
  };
  const revokeAll = async () => {
    try {
      const revoked = await revoke.mutateAsync();
      setClosed(true);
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
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next) void keep();
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("reviewTitle")}</DialogTitle>
          <DialogDescription>{t("reviewDescription")}</DialogDescription>
        </DialogHeader>
        <ActingCredentialSummary items={items} />
        <DialogFooter>
          <Button variant="outline" onClick={() => void keep()} disabled={revoke.isPending}>
            {t("keep")}
          </Button>
          <Button variant="destructive" onClick={() => void revokeAll()} loading={revoke.isPending}>
            {t("revokeAll")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

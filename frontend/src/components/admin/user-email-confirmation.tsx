"use client";

import { MailCheck, MailX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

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
import { formatDateTime } from "@/lib/utils";
import type { AdminUser } from "@/types";

/**
 * Whether an account's address is confirmed, and the administrator's override.
 *
 * Confirming vouches for the address and ends nothing. Unconfirming is behind a
 * question: the person's next sign-in link then counts as the first proof of the
 * address, which pauses what runs as the account until they review it.
 */
export function UserEmailConfirmation({
  user,
  onChange,
}: {
  user: AdminUser;
  onChange: (confirmed: boolean) => void;
}) {
  const t = useTranslations("admin");
  const locale = useLocale();
  if (user.email_verified_at === undefined) return null;
  const confirmedAt = user.email_verified_at;

  return (
    <div className="border-border bg-card mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-2.5">
      <div className="min-w-0">
        <p className="text-muted-foreground text-xs">{t("emailAddressStatus")}</p>
        <p className="text-foreground text-xs">
          {confirmedAt === null
            ? t("emailNotConfirmed")
            : t("emailConfirmedAt", { date: formatDateTime(confirmedAt, locale) })}
        </p>
      </div>
      {confirmedAt === null ? (
        <Button variant="outline" size="sm" onClick={() => onChange(true)}>
          <MailCheck className="mr-1.5 h-3.5 w-3.5" aria-hidden />
          {t("markEmailConfirmed")}
        </Button>
      ) : (
        <AlertDialog>
          <AlertDialogTrigger asChild>
            <Button variant="ghost" size="sm">
              <MailX className="mr-1.5 h-3.5 w-3.5" aria-hidden />
              {t("markEmailUnconfirmed")}
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>
                {t("markEmailUnconfirmedNamed", { email: user.email })}
              </AlertDialogTitle>
              <AlertDialogDescription>{t("markEmailUnconfirmedHint")}</AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>{t("cancel")}</AlertDialogCancel>
              <AlertDialogAction onClick={() => onChange(false)}>
                {t("markEmailUnconfirmed")}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      )}
    </div>
  );
}

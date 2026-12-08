"use client";

import { useTranslations } from "next-intl";
import { ArrowLeft, Mail } from "lucide-react";

import { AuthHeading } from "@/components/auth/auth-heading";

/**
 * What a person sees once a sign-in link is on its way to an address that has
 * to be confirmed: the link signs them in and confirms the address at once.
 */
export function ConfirmEmailSent({ email, onBack }: { email: string; onBack: () => void }) {
  const t = useTranslations("auth");
  return (
    <div className="space-y-7 text-center" role="status">
      <div className="bg-muted text-muted-foreground mx-auto flex h-14 w-14 items-center justify-center rounded-2xl">
        <Mail className="text-foreground h-6 w-6" aria-hidden />
      </div>
      <div className="space-y-2">
        <span className="text-muted-foreground text-sm font-medium">{t("checkYourInbox")}</span>
        <AuthHeading>
          {t.rich("confirmEmailHeading", { em: (chunks) => <em>{chunks}</em> })}
        </AuthHeading>
        <p className="text-foreground/70 text-sm wrap-anywhere">
          {t.rich("confirmEmailSent", {
            email,
            strong: (chunks) => <span className="text-foreground font-medium">{chunks}</span>,
          })}
        </p>
      </div>
      <button
        type="button"
        onClick={onBack}
        className="text-foreground/65 hover:text-foreground inline-flex items-center gap-2 text-sm font-medium"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden />
        {t("backSign")}
      </button>
    </div>
  );
}

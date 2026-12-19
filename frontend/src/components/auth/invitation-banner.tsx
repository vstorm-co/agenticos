"use client";

import { Building2 } from "lucide-react";
import { useTranslations } from "next-intl";

import type { StagedInvitationPreview } from "@/types";

/**
 * Who invited the visitor, above the sign-in or sign-up form they were sent to.
 *
 * An invitee who opened a link and met a bare sign-in form had no way to tell it
 * belonged to the invitation; naming the organization and the role says why they
 * are here and what signing in or up will do.
 */
export function InvitationBanner({
  invitation,
  action,
}: {
  invitation: StagedInvitationPreview;
  action: "signIn" | "signUp";
}) {
  const t = useTranslations("invitations");
  const role =
    invitation.custom_role_name ??
    (t.has(`received.roles.${invitation.role}`)
      ? t(`received.roles.${invitation.role}`)
      : invitation.role);
  return (
    <section
      aria-label={t("staged.label")}
      className="border-border bg-muted/40 flex items-start gap-3 rounded-xl border p-3"
    >
      <span className="bg-background text-foreground/70 flex size-9 shrink-0 items-center justify-center rounded-lg border">
        <Building2 className="size-4" aria-hidden />
      </span>
      <div className="min-w-0 space-y-0.5">
        <p className="text-foreground text-sm font-medium">
          {t("staged.title", { organization: invitation.organization_name })}
        </p>
        <p className="text-foreground/65 text-xs leading-5">{t(`staged.${action}`, { role })}</p>
      </div>
    </section>
  );
}

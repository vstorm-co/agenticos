"use client";

import { ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import { TotpSettings } from "@/components/settings/totp-settings";
import { useAuthStore } from "@/stores/auth-store";

export function StartAccountMfa({ forPolicy = false }: { forPolicy?: boolean }) {
  const user = useAuthStore((state) => state.user);
  const t = useTranslations("auth.mfa");
  if (!user) return null;
  if (user.mfa_verified) {
    return forPolicy ? null : (
      <div role="status" className="flex items-center gap-2 rounded-xl border px-4 py-3 text-sm">
        <ShieldCheck className="text-success size-4 shrink-0" aria-hidden />
        {t("sessionVerified")}
      </div>
    );
  }
  return (
    <aside className="space-y-2">
      {forPolicy && <p className="text-muted-foreground text-sm">{t("setupBeforePolicy")}</p>}
      <TotpSettings key={user.id} userId={user.id} enrollmentOnly />
    </aside>
  );
}

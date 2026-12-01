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
      <div
        role="status"
        className="border-success/25 bg-success/5 flex items-center gap-3 rounded-2xl border p-3.5 text-sm font-medium"
      >
        <span className="bg-success/10 text-success-ink grid size-8 shrink-0 place-items-center rounded-lg">
          <ShieldCheck className="size-[18px]" aria-hidden />
        </span>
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

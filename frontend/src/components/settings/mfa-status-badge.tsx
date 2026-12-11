"use client";

import { useLocale, useTranslations } from "next-intl";
import { Badge } from "@/components/ui";
import { formatDateTime } from "@/lib/utils";

export function MfaStatusBadge({
  totp,
  oidcVerified,
}: {
  totp?: boolean | null;
  oidcVerified?: string | null;
}) {
  const t = useTranslations("auth.mfa");
  const locale = useLocale();

  return (
    <span className="flex flex-wrap gap-1.5">
      {totp && <Badge variant="secondary">{t("totpStatus")}</Badge>}
      {oidcVerified && (
        <Badge
          variant="outline"
          title={t("oidcVerifiedDate", { date: formatDateTime(oidcVerified, locale) })}
        >
          {t("oidcStatus")}
        </Badge>
      )}
      {/* The usual case stays quiet text; only a configured factor gets a badge. */}
      {!totp && !oidcVerified && (
        <span className="text-muted-foreground text-sm">{t("unconfiguredStatus")}</span>
      )}
    </span>
  );
}

import { useTranslations } from "next-intl";

import { SettingsRow } from "@/components/settings/settings-section";
import { Skeleton } from "@/components/ui";
import { RETENTION_CLASSES } from "@/lib/retention-api";

/** The same seven data classes, one row each, while the policy is read. */
export function RetentionFormLoading() {
  const t = useTranslations("pages.retention");
  const state = useTranslations("states");
  return (
    <div role="status" aria-label={state("loading")} aria-busy="true">
      <SettingsRow label={t("keepForDays")} description={t("emptyPeriodHint")} />
      {RETENTION_CLASSES.map((name) => (
        <SettingsRow
          key={name}
          label={t(`classes.${name}`)}
          description={<Skeleton className="mt-1 h-4 w-44 max-w-full" />}
          control={<Skeleton className="h-9 w-44 max-w-full rounded-md" />}
        />
      ))}
      <SettingsRow>
        <p className="text-muted-foreground max-w-2xl text-[13px] leading-5">
          {t("hardDeleteNotice")}
        </p>
      </SettingsRow>
    </div>
  );
}

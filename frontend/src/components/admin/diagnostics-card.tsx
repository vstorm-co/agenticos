"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { SETTINGS_ROWS, SettingsRow } from "@/components/settings/settings-section";
import { ServiceCard } from "@/components/settings/service-card";
import { Badge } from "@/components/ui";
import { ContextHelp } from "@/components/ui/context-help";
import { apiClient } from "@/lib/api-client";
import { diagnosticsStatusSchema } from "@/lib/diagnostics";
import { qk } from "@/lib/query-keys";

export function DiagnosticsCard() {
  const t = useTranslations("pages.adminDiagnostics");
  const locale = useLocale();
  const query = useQuery({
    queryKey: qk.admin.diagnostics(),
    queryFn: async ({ signal }) =>
      diagnosticsStatusSchema.parse(await apiClient.get<unknown>("/admin/diagnostics", { signal })),
    refetchInterval: 60_000,
  });
  const data = query.data;
  return (
    <ServiceCard
      title={t("title")}
      description={t("hint")}
      action={null}
      status={
        <span className="flex items-center gap-1.5">
          <Badge variant={data?.enabled ? "success" : query.isError ? "destructive" : "secondary"}>
            {query.isPending
              ? t("loading")
              : query.isError
                ? t("unavailable")
                : data?.enabled
                  ? t("enabled")
                  : t("disabled")}
          </Badge>
          <ContextHelp>{t("scope")}</ContextHelp>
        </span>
      }
    >
      <div className={SETTINGS_ROWS}>
        {data ? (
          <SettingsRow
            label={t("lastSuccess")}
            control={
              <span className="text-sm">
                {data.last_success === null
                  ? t("never")
                  : new Date(data.last_success * 1000).toLocaleString(locale, {
                      dateStyle: "medium",
                      timeStyle: "short",
                    })}
              </span>
            }
          />
        ) : null}
        {data?.last_error ? (
          <SettingsRow label={t("lastError")} description={t(data.last_error)} />
        ) : null}
        <SettingsRow label={t("disableTitle")} description={t("disable")}>
          <pre className="bg-muted/50 rounded-md px-3 py-2.5 font-mono text-xs select-all">
            {/* i18n-exempt: literal environment setting, identical in every locale */}
            DIAGNOSTICS_ENABLED=false
          </pre>
        </SettingsRow>
      </div>
    </ServiceCard>
  );
}

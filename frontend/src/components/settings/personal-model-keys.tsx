"use client";

import { useTranslations } from "next-intl";
import { Button } from "@/components/ui";
import { SectionCard, SettingsRow } from "@/components/settings/settings-section";
import { usePersonalModelKeys } from "@/hooks/use-personal-model-keys";
import { getErrorMessage } from "@/lib/api-error";

export function PersonalModelKeys() {
  const t = useTranslations("personalModelKeys");
  const errors = useTranslations("errors");
  const { keys, remove } = usePersonalModelKeys();
  if (!keys.error && !keys.data?.items.length) return null;
  return (
    <SectionCard framed title={t("title")} description={t("vaultHelp")}>
      {keys.isPending && <p role="status">{t("loading")}</p>}
      {(keys.error || remove.error) && (
        <p role="alert">{getErrorMessage(keys.error ?? remove.error, errors)}</p>
      )}
      {keys.data?.items.map((key) => (
        <SettingsRow key={key.id}>
          <div className="flex items-center justify-between gap-3">
            <span className="text-sm">
              {key.provider} · {key.endpoint || t("defaultEndpoint")}
            </span>
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={remove.isPending}
              onClick={() => remove.mutate(key.id)}
            >
              {t("remove")}
            </Button>
          </div>
        </SettingsRow>
      ))}
    </SectionCard>
  );
}

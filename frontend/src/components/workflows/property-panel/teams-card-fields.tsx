"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";
import { NativeDisclosure } from "@/components/ui/native-disclosure";
import { unwrapOptional, type FieldEntry } from "./schema-model";

export function TeamsCardFields({
  fields,
  configured,
  renderField,
}: {
  fields: FieldEntry[];
  configured: boolean;
  renderField: (field: FieldEntry) => ReactNode;
}) {
  const t = useTranslations("workflows.teamsCard");
  const titles: Record<string, string> = {
    card_title: t("title"),
    card_completed: t("completed"),
    card_status: t("status"),
    card_subtitle: t("subtitle"),
    card_logo_url: t("logo"),
    card_link_label: t("linkLabel"),
    card_link_url: t("linkUrl"),
    card_details: t("details"),
    card_details_label: t("toggle"),
  };
  for (const index of [1, 2, 3]) {
    titles[`card_label_${index}`] = t("label", { index });
    titles[`card_value_${index}`] = t("value", { index });
  }
  return (
    <NativeDisclosure open={configured} className="space-y-3 rounded-lg border p-3">
      <summary className="cursor-pointer text-sm font-medium">{t("section")}</summary>
      <p className="text-muted-foreground text-xs">{t("hint")}</p>
      <div className="@container">
        <div className="grid gap-3 @sm:grid-cols-2">
          {fields.map((field) => (
            <div
              key={field.name}
              className={
                /^card_(label|value)_/.test(field.name) ? "min-w-0" : "min-w-0 @sm:col-span-2"
              }
            >
              {renderField({
                ...field,
                schema: {
                  ...unwrapOptional(field.schema),
                  title: titles[field.name] ?? field.schema.title,
                  "x-multiline": field.name === "card_details",
                },
              })}
            </div>
          ))}
        </div>
      </div>
    </NativeDisclosure>
  );
}

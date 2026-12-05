"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";
import { SettingsRow } from "@/components/settings/settings-section";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
} from "@/components/ui";
import {
  CHAT_HOME_ITEMS,
  type ChatHomeItem,
  type ChatHomeOptions,
  type ChatHomeOverrides,
} from "@/lib/console-experience-api";

/** Four separate choices, with inherited values named and deployment restrictions explained. */
export function ChatHomeControls({
  mode,
  value,
  defaults,
  availability,
  disabled = false,
  onChange,
}: {
  mode: "availability" | "inheritance";
  value: ChatHomeOverrides | null | undefined;
  defaults?: ChatHomeOptions;
  availability?: ChatHomeOptions;
  disabled?: boolean;
  onChange: (field: ChatHomeItem, value: boolean | null) => void;
}) {
  const t = useTranslations("consoleExperience");
  const id = useId();
  return (
    <div>
      {CHAT_HOME_ITEMS.map((field) => {
        const allowed = availability?.[field] !== false;
        const inherited = defaults?.[field] !== false;
        const fieldId = `${id}-${field}`;
        return (
          <SettingsRow
            key={field}
            htmlFor={fieldId}
            label={t(`items.${field}.label`)}
            description={t(`items.${field}.hint`)}
            descriptionId={`${fieldId}-hint`}
            control={
              mode === "availability" ? (
                <Switch
                  id={fieldId}
                  checked={value?.[field] !== false}
                  disabled={disabled}
                  onCheckedChange={(next) => onChange(field, next)}
                  aria-describedby={`${fieldId}-hint`}
                />
              ) : (
                <Select
                  value={
                    value?.[field] === null || value?.[field] === undefined
                      ? "inherit"
                      : value[field]
                        ? "show"
                        : "hide"
                  }
                  disabled={disabled || !allowed}
                  onValueChange={(next) =>
                    onChange(field, next === "inherit" ? null : next === "show")
                  }
                >
                  <SelectTrigger
                    id={fieldId}
                    className="w-56 max-w-full"
                    aria-describedby={`${fieldId}-hint`}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="inherit">
                      {t(inherited ? "inheritShown" : "inheritHidden")}
                    </SelectItem>
                    <SelectItem value="show">{t("show")}</SelectItem>
                    <SelectItem value="hide">{t("hide")}</SelectItem>
                  </SelectContent>
                </Select>
              )
            }
          >
            {!allowed && <p className="text-muted-foreground text-[13px]">{t("unavailable")}</p>}
          </SettingsRow>
        );
      })}
    </div>
  );
}

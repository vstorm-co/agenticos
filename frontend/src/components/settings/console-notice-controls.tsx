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
import type { ConsoleNotices } from "@/lib/console-experience-api";

const FIELDS = ["desktop_install_prompt", "product_notices"] as const;

export function ConsoleNoticeControls({
  value,
  ceiling,
  disabled,
  mode,
  onChange,
}: {
  value: ConsoleNotices | undefined;
  ceiling?: ConsoleNotices;
  disabled: boolean;
  mode: "availability" | "preference";
  onChange: (changes: ConsoleNotices) => void;
}) {
  const id = useId();
  const t = useTranslations("consoleExperience");
  return (
    <div>
      {FIELDS.map((field) => {
        const available = ceiling?.[field] !== false;
        return (
          <SettingsRow
            key={field}
            htmlFor={`${id}-${field}`}
            label={t(`presentation.${field}`)}
            description={t(`presentation.${field}Hint`)}
            descriptionId={`${id}-${field}-hint`}
            control={
              mode === "availability" ? (
                <Switch
                  id={`${id}-${field}`}
                  checked={value?.[field] !== false}
                  disabled={disabled || !available}
                  aria-describedby={`${id}-${field}-hint`}
                  onCheckedChange={(next) => onChange({ [field]: next })}
                />
              ) : (
                <Select
                  value={value?.[field] == null ? "inherit" : value[field] ? "show" : "hide"}
                  disabled={disabled || !available}
                  onValueChange={(next) =>
                    onChange({ [field]: next === "inherit" ? null : next === "show" })
                  }
                >
                  <SelectTrigger
                    id={`${id}-${field}`}
                    className="w-56 max-w-full"
                    aria-describedby={`${id}-${field}-hint`}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="inherit">
                      {t(available ? "inheritShown" : "inheritHidden")}
                    </SelectItem>
                    <SelectItem value="show">{t("show")}</SelectItem>
                    <SelectItem value="hide">{t("hide")}</SelectItem>
                  </SelectContent>
                </Select>
              )
            }
          >
            {!available && (
              <p className="text-muted-foreground text-[13px]">{t("presentation.restricted")}</p>
            )}
          </SettingsRow>
        );
      })}
    </div>
  );
}

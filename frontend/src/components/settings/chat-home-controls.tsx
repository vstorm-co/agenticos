"use client";

import { type ReactNode, useId } from "react";
import { useTranslations } from "next-intl";
import { SettingsRow } from "@/components/settings/settings-section";
import { Switch } from "@/components/ui";
import { InheritedSwitch } from "./inherited-switch";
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
  className,
  children,
  onChange,
}: {
  mode: "availability" | "inheritance";
  value: ChatHomeOverrides | null | undefined;
  defaults?: ChatHomeOptions;
  availability?: ChatHomeOptions;
  disabled?: boolean;
  className?: string;
  /** More rows of the same list, laid out with these. */
  children?: ReactNode;
  onChange: (field: ChatHomeItem, value: boolean | null) => void;
}) {
  const t = useTranslations("consoleExperience");
  const id = useId();
  return (
    <div className={className}>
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
                <InheritedSwitch
                  id={fieldId}
                  label={t(`items.${field}.label`)}
                  override={value?.[field]}
                  inherited={inherited && allowed}
                  disabled={disabled || !allowed}
                  describedBy={`${fieldId}-hint`}
                  onChange={(next) => onChange(field, next)}
                />
              )
            }
          >
            {!allowed && <p className="text-muted-foreground text-[13px]">{t("unavailable")}</p>}
          </SettingsRow>
        );
      })}
      {children}
    </div>
  );
}

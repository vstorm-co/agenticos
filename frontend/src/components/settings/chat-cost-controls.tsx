"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";
import {
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { SettingsRow } from "./settings-section";
import type { ChatCostPolicy, ChatCostVisibility } from "@/lib/console-experience-api";

const POLICIES: readonly ChatCostVisibility[] = ["everyone", "spend_privileged", "nobody"];

export function OrganizationChatCostControl({
  value,
  disabled,
  onChange,
  compact = false,
}: {
  value: ChatCostVisibility;
  compact?: boolean;
  disabled: boolean;
  onChange: (value: ChatCostVisibility) => void;
}) {
  const t = useTranslations("consoleExperience.costs");
  const id = useId();
  return (
    <div className={compact ? "w-60 max-w-full" : "space-y-2"} data-tour="organization-chat-costs">
      <Label htmlFor={id} className={compact ? "sr-only" : undefined}>
        {t("audience")}
      </Label>
      <Select
        value={value}
        disabled={disabled}
        onValueChange={(next) => {
          const policy = POLICIES.find((item) => item === next);
          if (policy) onChange(policy);
        }}
      >
        <SelectTrigger id={id}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {POLICIES.map((policy) => (
            <SelectItem key={policy} value={policy}>
              {t(policy)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

export function PersonalChatCostControl({
  policy,
  disabled,
  onChange,
}: {
  policy: ChatCostPolicy;
  disabled: boolean;
  onChange: (value: boolean | null) => void;
}) {
  const t = useTranslations("consoleExperience");
  const id = useId();
  return (
    <SettingsRow
      className="mt-4"
      tour="personal-chat-costs"
      label={t("costs.personalLabel")}
      htmlFor={id}
      description={policy.permitted ? undefined : t("costs.restricted")}
      descriptionId={`${id}-hint`}
      control={
        <Select
          value={policy.preference == null ? "inherit" : policy.preference ? "show" : "hide"}
          disabled={disabled || !policy.permitted}
          onValueChange={(next) => onChange(next === "inherit" ? null : next === "show")}
        >
          <SelectTrigger
            id={id}
            className="w-56 max-w-full"
            aria-describedby={policy.permitted ? undefined : `${id}-hint`}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="inherit">
              {t(policy.permitted ? "inheritShown" : "inheritHidden")}
            </SelectItem>
            <SelectItem value="show">{t("show")}</SelectItem>
            <SelectItem value="hide">{t("hide")}</SelectItem>
          </SelectContent>
        </Select>
      }
    />
  );
}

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
import { InheritedSwitch } from "./inherited-switch";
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
      tour="personal-chat-costs"
      label={t("costs.personalLabel")}
      htmlFor={id}
      description={policy.permitted ? undefined : t("costs.restricted")}
      descriptionId={`${id}-hint`}
      control={
        <InheritedSwitch
          id={id}
          label={t("costs.personalLabel")}
          override={policy.preference}
          inherited={policy.permitted && policy.effective}
          disabled={disabled || !policy.permitted}
          describedBy={policy.permitted ? undefined : `${id}-hint`}
          onChange={onChange}
        />
      }
    />
  );
}

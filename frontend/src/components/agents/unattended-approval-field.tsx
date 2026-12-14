"use client";

import { useTranslations } from "next-intl";

import { Label, Switch } from "@/components/ui";
import { ContextHelp } from "@/components/ui/context-help";
import type { UnattendedApproval } from "@/types/agents";

/**
 * What a call needing approval does in a run nobody follows (#3959).
 *
 * On waits for a person, which is what an agent that never set it does; off
 * refuses the call at once and lets the agent put its content in the answer.
 */
export function UnattendedApprovalField({
  value,
  onChange,
  disabled,
}: {
  value: UnattendedApproval | undefined;
  onChange: (value: UnattendedApproval) => void;
  disabled: boolean;
}) {
  const t = useTranslations("agents");
  return (
    <div className="flex items-center gap-3">
      <div className="flex min-w-0 flex-1 items-center gap-1">
        <Label htmlFor="unattended-approval">{t("unattendedApprovalWait")}</Label>
        <ContextHelp>{t("unattendedApprovalHint")}</ContextHelp>
      </div>
      <Switch
        id="unattended-approval"
        checked={value !== "continue"}
        disabled={disabled}
        onCheckedChange={(wait) => onChange(wait ? "wait" : "continue")}
      />
    </div>
  );
}

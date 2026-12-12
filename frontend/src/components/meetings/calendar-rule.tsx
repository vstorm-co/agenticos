"use client";

import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  FormField,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { useCalendarSettings } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import type { AutoJoin, CalendarSettingsWrite } from "@/lib/meetings-api";
import { AgentSelect } from "./agent-select";

const RULES: AutoJoin[] = ["off", "all", "not_one_on_one", "selected"];

/** Which calls on the person's calendar get a bot without being sent one, and from which agent. */
export function CalendarRule() {
  const t = useTranslations("meetings.calendar");
  const tErrors = useTranslations("errors");
  const { settings, save } = useCalendarSettings();
  const current: CalendarSettingsWrite = {
    auto_join: settings?.auto_join ?? "off",
    agent_id: settings?.agent_id ?? null,
    series_keys: settings?.series_keys ?? [],
  };
  const change = async (next: Partial<CalendarSettingsWrite>) => {
    // The series a `selected` rule follows are kept whatever else changes.
    try {
      await save.mutateAsync({ ...current, ...next });
      toast.success(t("saved"));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };

  return (
    <div className="grid gap-4 px-4 py-4 sm:grid-cols-2 sm:px-5">
      <FormField label={t("rule")} htmlFor="meetings-auto-join">
        <Select
          value={current.auto_join}
          onValueChange={(value) => {
            const rule = RULES.find((each) => each === value);
            if (rule) void change({ auto_join: rule });
          }}
          disabled={!settings || save.isPending}
        >
          <SelectTrigger id="meetings-auto-join">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {RULES.map((rule) => (
              <SelectItem key={rule} value={rule}>
                {t(`rules.${rule}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </FormField>
      <FormField label={t("agent")} htmlFor="meetings-rule-agent">
        <AgentSelect
          id="meetings-rule-agent"
          value={current.agent_id}
          onChange={(agentId) => void change({ agent_id: agentId })}
          disabled={!settings || save.isPending}
        />
      </FormField>
    </div>
  );
}

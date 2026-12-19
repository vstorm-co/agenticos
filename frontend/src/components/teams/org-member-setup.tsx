"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import {
  Button,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
} from "@/components/ui";
import { SettingsRow } from "@/components/settings/settings-section";
import { useAgents } from "@/hooks/use-agents";
import { useChanged } from "@/hooks/use-changed";
import { useModelProfiles } from "@/hooks/use-model-providers";
import { choosableForOthers } from "@/lib/model-profiles";
import type { MemberSetupPolicy } from "@/types/organization";

const DEFAULT_POLICY: MemberSetupPolicy = {
  hide_models: false,
  hide_first_task: false,
  start_agent_id: null,
  default_model_profile_id: null,
};

export function OrgMemberSetup({
  value,
  saving,
  onSave,
}: {
  value?: MemberSetupPolicy | null;
  saving: boolean;
  onSave: (value: MemberSetupPolicy) => void;
}) {
  const t = useTranslations("consoleExperience.memberSetup");
  const common = useTranslations("common");
  const id = useId();
  const saved = value ?? DEFAULT_POLICY;
  const [draft, setDraft] = useState(saved);
  if (useChanged(JSON.stringify(saved))) setDraft(saved);
  const { agents, isLoading } = useAgents();
  const { profiles, loaded } = useModelProfiles({ enabled: draft.hide_models });
  const shared = agents.filter(
    (agent) =>
      (agent.visibility === "org" || agent.visibility === "team") &&
      agent.status === "published" &&
      !agent.setup_required &&
      !agent.system_key,
  );
  const models = profiles.filter((profile) => choosableForOthers(profile, profiles));
  const changed = JSON.stringify(draft) !== JSON.stringify(saved);

  return (
    <form
      aria-label={t("title")}
      onSubmit={(event) => {
        event.preventDefault();
        if (changed && !saving) onSave(draft);
      }}
    >
      <SettingsRow
        tour="organization-member-setup"
        label={t("hideModels")}
        htmlFor={`${id}-models`}
        control={
          <Switch
            id={`${id}-models`}
            name="hide_models"
            checked={draft.hide_models}
            disabled={saving}
            onCheckedChange={(hide_models) => setDraft((current) => ({ ...current, hide_models }))}
          />
        }
      />
      {draft.hide_models && (
        <SettingsRow
          label={t("defaultModel")}
          description={t("defaultModelHint")}
          descriptionId={`${id}-model-hint`}
          htmlFor={`${id}-model`}
          control={
            <Select
              name="default_model_profile_id"
              value={draft.default_model_profile_id ?? "none"}
              disabled={saving || !loaded}
              onValueChange={(selected) =>
                setDraft((current) => ({
                  ...current,
                  default_model_profile_id: selected === "none" ? null : selected,
                }))
              }
            >
              <SelectTrigger
                id={`${id}-model`}
                aria-describedby={`${id}-model-hint`}
                className="w-56 max-w-full"
              >
                <SelectValue placeholder={t("unavailable")} />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="none">{t("useAgentModel")}</SelectItem>
                {models.map((profile) => (
                  <SelectItem key={profile.id} value={profile.id}>
                    {profile.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          }
        />
      )}
      <SettingsRow
        label={t("hideFirstTask")}
        htmlFor={`${id}-task`}
        control={
          <Switch
            id={`${id}-task`}
            name="hide_first_task"
            checked={draft.hide_first_task}
            disabled={saving}
            onCheckedChange={(hide_first_task) =>
              setDraft((current) => ({ ...current, hide_first_task }))
            }
          />
        }
      />
      <SettingsRow
        label={t("startAgent")}
        description={t("startAgentHint")}
        descriptionId={`${id}-agent-hint`}
        htmlFor={`${id}-agent`}
        control={
          <Select
            name="start_agent_id"
            value={draft.start_agent_id ?? "none"}
            disabled={saving || isLoading}
            onValueChange={(selected) =>
              setDraft((current) => ({
                ...current,
                start_agent_id: selected === "none" ? null : selected,
              }))
            }
          >
            <SelectTrigger
              id={`${id}-agent`}
              aria-describedby={`${id}-agent-hint`}
              className="w-56 max-w-full"
            >
              <SelectValue placeholder={t("unavailable")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="none">{t("chooseInChat")}</SelectItem>
              {shared.map((agent) => (
                <SelectItem key={agent.id} value={agent.id}>
                  {agent.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        }
      />
      <div className="flex justify-end">
        <Button type="submit" disabled={!changed || saving} aria-busy={saving || undefined}>
          {common("save")}
        </Button>
      </div>
    </form>
  );
}

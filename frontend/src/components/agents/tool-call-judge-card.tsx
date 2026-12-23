"use client";

import { Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { BuildSection } from "./build-section";
import { ContextHelp } from "@/components/ui/context-help";
import { ModelProfilePicker } from "@/components/agents/model-profile-picker";
import { Button, Input, Label, Switch, Textarea } from "@/components/ui";
import { useModelProviders } from "@/hooks";
import { usableForAgents } from "@/lib/model-profiles";
import type { ToolCallJudgeSpec } from "@/types/agents";

interface ToolCallJudgeCardProps {
  value: ToolCallJudgeSpec | null | undefined;
  onChange: (next: ToolCallJudgeSpec | null) => void;
}

/**
 * A second model that may refuse tool calls before they run or wait for a person.
 *
 * Off unless added. It only ever takes a call away, never approves one, which the
 * card says under its title. Rendered only for someone who may edit the agent.
 */
export function ToolCallJudgeCard({ value, onChange }: ToolCallJudgeCardProps) {
  const t = useTranslations("agents");
  const { profiles } = useModelProviders();
  // Saved as a draft straight away; publishing says what is still missing.
  const add = () =>
    onChange({
      name: "tool-call-judge",
      model_profile_id: profiles.find(usableForAgents)?.id ?? null,
      question: "",
      tools: null,
      include_conversation: false,
    });

  return (
    <BuildSection
      data-tour="agent-tool-call-judge"
      framed={false}
      title={t("toolCallJudgeTitle")}
      headerEnd={<ContextHelp>{t("toolCallJudgeDescription")}</ContextHelp>}
      summary={t("buildSummary.toolCallJudge", {
        state: value ? "on" : "off",
        count: value?.tools?.length ?? 0,
      })}
    >
      <div className="space-y-4">
        <p className="text-muted-foreground text-xs leading-relaxed">
          {value ? t("toolCallJudgeOnlyRefuses") : t("toolCallJudgeOff")}
        </p>
        {value ? (
          <JudgeFields value={value} onChange={onChange} />
        ) : (
          <Button variant="outline" size="sm" onClick={add}>
            <Plus className="size-4" aria-hidden />
            {t("addToolCallJudge")}
          </Button>
        )}
      </div>
    </BuildSection>
  );
}

function JudgeFields({
  value,
  onChange,
}: {
  value: ToolCallJudgeSpec;
  onChange: (next: ToolCallJudgeSpec | null) => void;
}) {
  const t = useTranslations("agents");
  const { profiles, profilesStatus } = useModelProviders();
  const stored = (value.tools ?? []).join("\n");
  const [toolsText, setToolsText] = useState(stored);
  // What was typed, while it still says the stored list; the stored list once it
  // changed from elsewhere, as when a draft is discarded.
  const shownTools = (toolNames(toolsText) ?? []).join("\n") === stored ? toolsText : stored;
  const update = (patch: Partial<ToolCallJudgeSpec>) => onChange({ ...value, ...patch });

  return (
    <div className="space-y-3">
      <div className="flex items-end gap-2">
        <div className="flex-1 space-y-1.5">
          <Label htmlFor="tool-call-judge-name">{t("reviewerName")}</Label>
          <Input
            id="tool-call-judge-name"
            value={value.name}
            onChange={(event) => update({ name: event.target.value })}
          />
        </div>
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("removeToolCallJudge")}
          onClick={() => onChange(null)}
        >
          <Trash2 className="size-4" aria-hidden />
        </Button>
      </div>
      <div className="space-y-1.5">
        <Label>{t("reviewerModel")}</Label>
        <ModelProfilePicker
          profiles={profiles}
          profilesStatus={profilesStatus}
          value={value.model_profile_id}
          emptyLabel={t("toolCallJudgeModelPlaceholder")}
          onChange={(id) => update({ model_profile_id: id })}
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="tool-call-judge-question">{t("toolCallJudgeQuestion")}</Label>
        <Textarea
          id="tool-call-judge-question"
          value={value.question}
          placeholder={t("toolCallJudgeQuestionPlaceholder")}
          onChange={(event) => update({ question: event.target.value })}
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="tool-call-judge-tools">{t("toolCallJudgeTools")}</Label>
        <Textarea
          id="tool-call-judge-tools"
          value={shownTools}
          onChange={(event) => {
            setToolsText(event.target.value);
            update({ tools: toolNames(event.target.value) });
          }}
        />
        <p className="text-muted-foreground text-xs">{t("toolCallJudgeToolsHint")}</p>
      </div>
      <div className="flex items-start justify-between gap-3">
        <div className="space-y-0.5">
          <Label htmlFor="tool-call-judge-conversation">{t("toolCallJudgeConversation")}</Label>
          <p className="text-muted-foreground text-xs leading-relaxed">
            {t("toolCallJudgeConversationHint")}
          </p>
        </div>
        <Switch
          id="tool-call-judge-conversation"
          checked={value.include_conversation}
          onCheckedChange={(include_conversation) => update({ include_conversation })}
        />
      </div>
    </div>
  );
}

/** One name per line, blank lines and repeats left out; none at all judges every call. */
function toolNames(text: string): string[] | null {
  const names = [...new Set(text.split("\n").map((line) => line.trim()))].filter(Boolean);
  return names.length ? names : null;
}

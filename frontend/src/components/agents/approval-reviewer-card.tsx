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
import type { ApprovalReviewerSpec } from "@/types/agents";

interface ApprovalReviewerCardProps {
  value: ApprovalReviewerSpec | null | undefined;
  onChange: (next: ApprovalReviewerSpec | null) => void;
}

/**
 * A second model that may approve calls of the listed tools inside a run.
 *
 * Off unless added, and said so on the card rather than only in its help: in the
 * platform's own measurement it let more unsafe calls through than the gate alone.
 * It never releases a call a person must decide, which the card says as well.
 * Rendered only for someone who may edit the agent.
 */
export function ApprovalReviewerCard({ value, onChange }: ApprovalReviewerCardProps) {
  const t = useTranslations("agents");
  const { profiles } = useModelProviders();
  // Saved as a draft straight away; publishing says what is still missing.
  const add = () =>
    onChange({
      name: "approval-reviewer",
      model_profile_id: profiles.find(usableForAgents)?.id ?? null,
      question: "",
      tools: [],
      include_conversation: false,
    });

  return (
    <BuildSection
      data-tour="agent-approval-reviewer"
      framed={false}
      title={t("approvalReviewerTitle")}
      headerEnd={<ContextHelp>{t("approvalReviewerDescription")}</ContextHelp>}
      summary={t("buildSummary.approvalReviewer", {
        state: value ? "on" : "off",
        count: value?.tools.length ?? 0,
      })}
    >
      <div className="space-y-4">
        <p className="text-muted-foreground text-xs leading-relaxed">
          {value ? t("approvalReviewerFloor") : t("approvalReviewerOff")}
        </p>
        {value ? (
          <ReviewerFields value={value} onChange={onChange} />
        ) : (
          <Button variant="outline" size="sm" onClick={add}>
            <Plus className="size-4" aria-hidden />
            {t("addApprovalReviewer")}
          </Button>
        )}
      </div>
    </BuildSection>
  );
}

function ReviewerFields({
  value,
  onChange,
}: {
  value: ApprovalReviewerSpec;
  onChange: (next: ApprovalReviewerSpec | null) => void;
}) {
  const t = useTranslations("agents");
  const { profiles, profilesStatus } = useModelProviders();
  const [toolsText, setToolsText] = useState(value.tools.join("\n"));
  // What was typed, while it still says the stored list; the stored list once it
  // changed from elsewhere, as when a draft is discarded.
  const shownTools =
    toolNames(toolsText).join("\n") === value.tools.join("\n") ? toolsText : value.tools.join("\n");
  const update = (patch: Partial<ApprovalReviewerSpec>) => onChange({ ...value, ...patch });

  return (
    <div className="space-y-3">
      <div className="flex items-end gap-2">
        <div className="flex-1 space-y-1.5">
          <Label htmlFor="approval-reviewer-name">{t("reviewerName")}</Label>
          <Input
            id="approval-reviewer-name"
            value={value.name}
            onChange={(event) => update({ name: event.target.value })}
          />
        </div>
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("removeApprovalReviewer")}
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
          onChange={(id) => update({ model_profile_id: id })}
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="approval-reviewer-question">{t("approvalReviewerQuestion")}</Label>
        <Textarea
          id="approval-reviewer-question"
          value={value.question}
          placeholder={t("approvalReviewerQuestionPlaceholder")}
          onChange={(event) => update({ question: event.target.value })}
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="approval-reviewer-tools">{t("approvalReviewerTools")}</Label>
        <Textarea
          id="approval-reviewer-tools"
          value={shownTools}
          onChange={(event) => {
            setToolsText(event.target.value);
            update({ tools: toolNames(event.target.value) });
          }}
        />
        <p className="text-muted-foreground text-xs">{t("approvalReviewerToolsHint")}</p>
      </div>
      <div className="flex items-start justify-between gap-3">
        <div className="space-y-0.5">
          <Label htmlFor="approval-reviewer-conversation">
            {t("approvalReviewerConversation")}
          </Label>
          <p className="text-muted-foreground text-xs leading-relaxed">
            {t("approvalReviewerConversationHint")}
          </p>
        </div>
        <Switch
          id="approval-reviewer-conversation"
          checked={value.include_conversation}
          onCheckedChange={(include_conversation) => update({ include_conversation })}
        />
      </div>
    </div>
  );
}

/** One name per line, blank lines and repeats left out. */
function toolNames(text: string): string[] {
  return [...new Set(text.split("\n").map((line) => line.trim()))].filter(Boolean);
}

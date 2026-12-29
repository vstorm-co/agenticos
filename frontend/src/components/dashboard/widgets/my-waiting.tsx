"use client";

import { useTranslations } from "next-intl";

import { useStackedWorkflowQuestions } from "@/components/inbox/workflow-questions-waiting";
import { usePermissions } from "@/hooks";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useSuggestions } from "@/hooks/use-suggestions";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";
import { Perm } from "@/types/permissions";
import { WaitingRows } from "../waiting-rows";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 5;

/** The first things waiting for the person, answered here; the Inbox holds the rest. */
export function MyWaitingWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.myDay");
  const { can } = usePermissions();
  const pending = usePendingApprovals();
  const questions = useWaitingChatQuestions();
  const asked = useWaitingWorkflowQuestions();
  const proposed = useSuggestions(can(Perm.agentsRun));
  const workflowQuestions = useStackedWorkflowQuestions(asked.items);
  const count = pending.count + questions.count + asked.count + proposed.suggestions.length;
  const reading = pending.isLoading || questions.isLoading || asked.isLoading || proposed.isLoading;

  return (
    <WidgetFrame
      title={title}
      suffix={count > SHOWN ? count : null}
      seeAll={seeAll}
      seeAllLabel={t("openInbox")}
      options={options}
    >
      {count > 0 ? (
        <WaitingRows
          limit={SHOWN}
          inbox={{
            questions: questions.items,
            workflowQuestions,
            steps: pending.steps,
            tools: pending.tools,
            suggestions: proposed.suggestions,
          }}
        />
      ) : reading ? (
        <WidgetSkeleton rows={3} />
      ) : (
        <WidgetEmpty widget="my-waiting" />
      )}
    </WidgetFrame>
  );
}

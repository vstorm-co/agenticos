"use client";

import { useTranslations } from "next-intl";

import { InboxCards } from "@/components/inbox/inbox-cards";
import { useStackedWorkflowQuestions } from "@/components/inbox/workflow-questions-waiting";
import { usePermissions } from "@/hooks/use-permissions";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useSuggestions } from "@/hooks/use-suggestions";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";
import { Perm } from "@/types/permissions";

import { WidgetFrame } from "../widget-frame";
import { WidgetEmptyBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 3;

/**
 * The first things somebody or something stands still for, answered in place;
 * the Inbox holds the rest. With nothing waiting it is `quiet`, which leaves it
 * off the page while the editor still shows what the card is.
 */
export function MyWaitingWidget({ title, hint, seeAll, options }: DashboardWidgetProps) {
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
      title={count > SHOWN ? `${title} · ${count}` : title}
      hint={hint}
      seeAll={seeAll}
      seeAllLabel={t("openInbox")}
      options={options}
      surface="plain"
      quiet={count === 0 && !reading}
    >
      {count > 0 ? (
        <InboxCards
          grid
          limit={SHOWN}
          inbox={{
            questions: questions.items,
            workflowQuestions,
            steps: pending.steps,
            tools: pending.tools,
            suggestions: proposed.suggestions,
            setup: [],
          }}
        />
      ) : reading ? (
        <WidgetSkeleton variant="gallery" />
      ) : (
        <WidgetEmptyBody title={t("nothingWaiting")} />
      )}
    </WidgetFrame>
  );
}

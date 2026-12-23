"use client";

import { useTranslations } from "next-intl";
import { useSuggestions } from "@/hooks/use-suggestions";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";

import { NavCount } from "./nav-count";

/** How many open items wait in the inbox: a number in the column, a dot on the rail. */
export function InboxCount({ collapsed }: { collapsed: boolean }) {
  const t = useTranslations("nav");
  const { suggestions } = useSuggestions();
  const approvals = usePendingApprovals();
  const questions = useWaitingChatQuestions();
  const workflowQuestions = useWaitingWorkflowQuestions();
  const waiting = suggestions.length + approvals.count + questions.count + workflowQuestions.count;
  return (
    <NavCount
      count={waiting}
      label={t("inboxCount", { count: waiting })}
      collapsed={collapsed}
      loud
    />
  );
}

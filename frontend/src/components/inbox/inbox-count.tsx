"use client";

import { useTranslations } from "next-intl";
import { useNotificationInbox } from "@/hooks/use-notifications";
import { useSuggestions } from "@/hooks/use-suggestions";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";

import { NavCount } from "./nav-count";

/** Marks the inbox while open items wait in it; how many is in the label. */
export function InboxCount({ collapsed }: { collapsed: boolean }) {
  const t = useTranslations("nav");
  const { suggestions } = useSuggestions();
  const approvals = usePendingApprovals();
  const questions = useWaitingChatQuestions();
  const workflowQuestions = useWaitingWorkflowQuestions();
  const { notifications } = useNotificationInbox(true, "waiting");
  const waiting =
    suggestions.length +
    approvals.count +
    questions.count +
    workflowQuestions.count +
    notifications.length;
  return (
    <NavCount
      count={waiting}
      label={t("inboxCount", { count: waiting })}
      collapsed={collapsed}
      loud
    />
  );
}

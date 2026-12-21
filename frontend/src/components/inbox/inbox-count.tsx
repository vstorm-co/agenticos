"use client";

import { useTranslations } from "next-intl";
import { useSuggestions } from "@/hooks/use-suggestions";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";

/** How many open items wait in the inbox: a number in the column, a dot on the rail. */
export function InboxCount({ collapsed }: { collapsed: boolean }) {
  const t = useTranslations("nav");
  const { suggestions } = useSuggestions();
  const approvals = usePendingApprovals();
  const questions = useWaitingChatQuestions();
  const workflowQuestions = useWaitingWorkflowQuestions();
  const waiting = suggestions.length + approvals.count + questions.count + workflowQuestions.count;
  if (waiting === 0) return null;
  const label = t("inboxCount", { count: waiting });
  return collapsed ? (
    <span
      className="bg-muted-foreground absolute top-1 right-1 h-1.5 w-1.5 rounded-full"
      aria-label={label}
    />
  ) : (
    <span
      className="text-muted-foreground shrink-0 px-1 text-xs font-medium tabular-nums"
      aria-label={label}
    >
      {waiting}
    </span>
  );
}

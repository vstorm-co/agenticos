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
      className="bg-badge ring-foreground/15 absolute top-1.5 right-1.5 size-[9px] rounded-full ring-1"
      aria-label={label}
    />
  ) : (
    <span
      className="bg-badge text-badge-foreground inline-flex h-5 min-w-5 shrink-0 items-center justify-center rounded-full px-1.5 text-xs font-semibold tabular-nums"
      aria-label={label}
    >
      {waiting}
    </span>
  );
}

"use client";

import { useStackedWorkflowQuestions } from "@/components/inbox/workflow-questions-waiting";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { usePermissions } from "@/hooks/use-permissions";
import { useSuggestions } from "@/hooks/use-suggestions";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";
import { Perm } from "@/types/permissions";

/** Everything that waits for the person: the queues `WaitingRows` draws, and how many it is. */
export function useWaitingInbox() {
  const { can } = usePermissions();
  const pending = usePendingApprovals();
  const questions = useWaitingChatQuestions();
  const asked = useWaitingWorkflowQuestions();
  const proposed = useSuggestions(can(Perm.agentsRun));
  const workflowQuestions = useStackedWorkflowQuestions(asked.items);
  return {
    inbox: {
      questions: questions.items,
      workflowQuestions,
      steps: pending.steps,
      tools: pending.tools,
      suggestions: proposed.suggestions,
    },
    count: pending.count + questions.count + asked.count + proposed.suggestions.length,
    isLoading: pending.isLoading || questions.isLoading || asked.isLoading || proposed.isLoading,
  };
}

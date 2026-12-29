"use client";

import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { usePermissions } from "@/hooks/use-permissions";
import { useSuggestions } from "@/hooks/use-suggestions";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";
import { Perm } from "@/types/permissions";

export type WaitingKind = "approvals" | "questions" | "suggestions";

/** What is personally waiting on the reader, rather than the organization's queues. */
export function waitingOn(counts: Record<WaitingKind, number>): [WaitingKind, number][] {
  return (
    [
      ["approvals", counts.approvals],
      ["questions", counts.questions],
      ["suggestions", counts.suggestions],
    ] satisfies [WaitingKind, number][]
  ).filter(([, count]) => count > 0);
}

/** How many of the reader's own `waitingRuns` wait for somebody else's decision. */
export function runsWaitingOnOthers(
  waitingRuns: number,
  reader: { decidesAll: boolean; runsToDecide: number },
): number {
  return reader.decidesAll ? 0 : Math.max(0, waitingRuns - reader.runsToDecide);
}

/** Shares the Briefing query; authoring queues and evaluation health belong to other views. */
export function useWaitingOnMe() {
  const { can, isLoaded } = usePermissions();
  const enabled = can(Perm.agentsRun);
  const approvals = usePendingApprovals();
  const proposals = useSuggestions(enabled);
  const questions = [useWaitingChatQuestions(), useWaitingWorkflowQuestions()];
  return {
    approvals: approvals.count,
    decidesAll: approvals.decidesAll,
    runsToDecide: new Set(approvals.tools.map((call) => call.run_id)).size,
    questions: questions.reduce((total, source) => total + source.count, 0),
    suggestions: enabled ? proposals.suggestions.length : 0,
    settled:
      isLoaded &&
      !approvals.isLoading &&
      approvals.error === null &&
      (!enabled || (!proposals.isLoading && proposals.error === null)) &&
      questions.every((source) => !source.isLoading && source.error === null),
    failed:
      approvals.error !== null ||
      (enabled && proposals.error !== null) ||
      questions.some((source) => source.error !== null),
    retry: () => {
      if (approvals.error !== null) void approvals.refetch();
      if (enabled && proposals.error !== null) void proposals.refetch();
      for (const source of questions) {
        if (source.error !== null) void source.refetch();
      }
    },
  };
}

"use client";

import { useDueSoon } from "@/hooks/use-housekeeping-findings";
import { usePermissions } from "@/hooks/use-permissions";
import { useSuggestions } from "@/hooks/use-suggestions";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";
import { ROUTES } from "@/lib/constants";
import { Perm } from "@/types/permissions";

export type WaitingKind = "approvals" | "questions" | "suggestions" | "deadlines";

/** What is personally waiting on the reader, rather than the organization's queues. */
export function waitingOn(
  approvals: number,
  others: { questions: number; suggestions: number; deadlines?: number },
): [WaitingKind, number][] {
  return (
    [
      ["approvals", approvals],
      ["questions", others.questions],
      ["suggestions", others.suggestions],
      ["deadlines", others.deadlines ?? 0],
    ] satisfies [WaitingKind, number][]
  ).filter(([, count]) => count > 0);
}

/** The list a planned action's resource is reviewed on. */
const DEADLINE_LISTS = {
  routine: `${ROUTES.ROUTINES}?show=review`,
  knowledge_base: `${ROUTES.RAG}?show=review`,
  api_key: `${ROUTES.SETTINGS_API_KEYS}?show=review`,
} as const;

/**
 * Shares the Briefing query; authoring queues and evaluation health belong to other views.
 * A planned pause or key revocation due within a week waits too, since a Keep still stops it;
 * `deadlinesHref` opens the list of the soonest one.
 */
export function useWaitingOnMe() {
  const { can, isLoaded } = usePermissions();
  const enabled = can(Perm.agentsRun);
  const proposals = useSuggestions(enabled);
  const questions = [useWaitingChatQuestions(), useWaitingWorkflowQuestions()];
  const deadlines = useDueSoon(isLoaded);
  const soonest = [...deadlines.due].sort((a, b) => a.due_at.localeCompare(b.due_at))[0];
  return {
    questions: questions.reduce((total, source) => total + source.count, 0),
    suggestions: enabled ? proposals.suggestions.length : 0,
    deadlines: deadlines.due.length,
    deadlinesHref: soonest ? DEADLINE_LISTS[soonest.resource_type] : ROUTES.ROUTINES,
    settled:
      isLoaded &&
      (!enabled || (!proposals.isLoading && proposals.error === null)) &&
      questions.every((source) => !source.isLoading && source.error === null) &&
      !deadlines.isLoading &&
      deadlines.error === null,
    failed:
      (enabled && proposals.error !== null) ||
      questions.some((source) => source.error !== null) ||
      deadlines.error !== null,
    retry: () => {
      if (enabled && proposals.error !== null) void proposals.refetch();
      for (const source of questions) {
        if (source.error !== null) void source.refetch();
      }
      if (deadlines.error !== null) deadlines.refetch();
    },
  };
}

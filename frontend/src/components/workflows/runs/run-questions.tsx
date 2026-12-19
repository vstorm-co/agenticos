"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { Button, QuestionPrompt } from "@/components/ui";
import { useWorkflowRunQuestions } from "@/hooks/use-workflow-questions";
import { toAskUserQuestions } from "@/lib/ask-user-questions";
import {
  WORKFLOW_QUESTION_ANCHOR_PREFIX,
  workflowQuestionAnchor,
} from "@/lib/workflows/run-questions";
import type { WorkflowQuestionRead, WorkflowQuestionResponses } from "@/lib/workflows/types";
import type { AskUserAnswer } from "@/types/chat";

/** The linked form can mount after the run page and its questions finish loading. */
function focusLinkedQuestion(form: HTMLDivElement | null) {
  if (form && window.location.hash === `#${form.id}`) {
    form.scrollIntoView({ block: "start" });
    form.focus({ preventScroll: true });
  }
}

/** One shared answer surface for the run page and its originating chat card. */
export function WorkflowRunQuestions({
  runId,
  linkable = false,
}: {
  runId: string;
  linkable?: boolean;
}) {
  const t = useTranslations("pages.workflows");
  const [linked] = useState(
    () =>
      linkable &&
      typeof window !== "undefined" &&
      window.location.hash.startsWith(`#${WORKFLOW_QUESTION_ANCHOR_PREFIX}`),
  );
  const { questions, error, refetch, answer } = useWorkflowRunQuestions(runId);
  if (error !== null) {
    return (
      <div role="alert" className="space-y-2 text-sm">
        <p>{t("runQuestionsFailed")}</p>
        <Button size="sm" variant="outline" onClick={() => void refetch()}>
          {t("runQuestionsRetry")}
        </Button>
      </div>
    );
  }
  if (questions.length === 0) return null;
  return (
    <div className="space-y-3">
      <p data-tour="workflow-run-questions" className="text-sm font-medium">
        {t("runQuestionsTitle")}
      </p>
      {questions.map((entry) => (
        <div
          key={`${entry.node_run_id}-${entry.questions.map((call) => call.tool_call_id).join("-")}`}
          id={linkable ? workflowQuestionAnchor(entry.node_run_id) : undefined}
          ref={linkable ? focusLinkedQuestion : undefined}
          tabIndex={linkable ? -1 : undefined}
          className="scroll-mt-4"
        >
          <QuestionPrompt
            questions={toAskUserQuestions(entry.questions.flatMap((call) => call.questions))}
            disabled={answer.isPending}
            {...(linked ? { autoFocus: false } : {})}
            onComplete={(answers) =>
              answer.mutate({
                workflowRunId: entry.workflow_run_id,
                nodeRunId: entry.node_run_id,
                responses: responsesFor(entry, answers),
              })
            }
          />
        </div>
      ))}
    </div>
  );
}

/** Parallel tool calls are answered together, under the original tool call ids. */
function responsesFor(
  entry: WorkflowQuestionRead,
  answers: AskUserAnswer[],
): WorkflowQuestionResponses {
  let offset = 0;
  return Object.fromEntries(
    entry.questions.map((call) => {
      const result = answers.slice(offset, offset + call.questions.length);
      offset += call.questions.length;
      return [call.tool_call_id, result] as const;
    }),
  );
}

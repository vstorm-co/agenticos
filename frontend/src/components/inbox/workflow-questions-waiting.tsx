"use client";

import { Workflow } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { shortRunId } from "@/components/workflows/runs/run-reference";
import type { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";
import { ROUTES } from "@/lib/constants";
import { getPathname } from "@/lib/locale-navigation";
import { formatDateTimeSeconds } from "@/lib/utils";
import { workflowQuestionAnchor } from "@/lib/workflows/run-questions";

import { EntryLink, EntryMark, InboxEntry, useEntry } from "./inbox-entry";

type WaitingQuestion = ReturnType<typeof useWaitingWorkflowQuestions>["items"][number];

/** Each question a workflow waits on, with where it was asked and where it is answered. */
export function useStackedWorkflowQuestions(
  items: WaitingQuestion[],
): { id: string; title: string; source: string; href: string }[] {
  const t = useTranslations("inbox.workflowQuestions");
  const locale = useLocale();
  return [...new Map(items.map((item) => [item.node_run_id, item])).values()].map((question) => ({
    id: question.node_run_id,
    title: question.workflow_name,
    source: t("source", {
      step: question.node_name ?? t("agentStep"),
      run: shortRunId(question.workflow_run_id),
      asked: formatDateTimeSeconds(question.asked_at, locale),
    }),
    href: `${getPathname({
      href: ROUTES.WORKFLOW_RUN_DETAIL(question.workflow_id, question.workflow_run_id),
      locale,
    })}#${workflowQuestionAnchor(question.node_run_id)}`,
  }));
}

export function WorkflowQuestionsWaiting({
  questions,
}: {
  questions: ReturnType<typeof useWaitingWorkflowQuestions>;
}) {
  const t = useTranslations("inbox.workflowQuestions");
  const general = useTranslations("inbox.questions");
  const rows = useStackedWorkflowQuestions(questions.items);

  return (
    <section aria-labelledby="inbox-workflow-questions">
      <h2 id="inbox-workflow-questions" data-tour="inbox-workflow-questions" className="sr-only">
        {t("title")}
      </h2>
      {questions.error && (
        <div className="flex flex-wrap items-center gap-2 pb-3 text-sm max-sm:px-3">
          <span>{t("failed")}</span>
          <Button
            variant="outline"
            size="sm"
            className="touch:min-h-11"
            onClick={() => void questions.refetch()}
          >
            {general("retry")}
          </Button>
        </div>
      )}
      <ul>
        {rows.map((question) => (
          <WorkflowQuestionEntry key={question.id} question={question} />
        ))}
      </ul>
      {questions.hasNextPage && (
        <div className="pb-3 max-sm:px-3">
          <Button
            variant="outline"
            size="sm"
            className="touch:min-h-11"
            disabled={questions.isFetching}
            onClick={() => void questions.fetchNextPage()}
          >
            {general("loadMore")}
          </Button>
        </div>
      )}
    </section>
  );
}

function WorkflowQuestionEntry({
  question,
}: {
  question: ReturnType<typeof useStackedWorkflowQuestions>[number];
}) {
  const t = useTranslations("inbox.workflowQuestions");
  const card = useTranslations("inbox.card");
  return (
    <InboxEntry
      mark={
        <EntryMark>
          <Workflow />
        </EntryMark>
      }
      title={question.title}
      source={question.source}
      fact={card("workflowWaits")}
      entry={useEntry(question.id)}
      actions={
        <Button asChild size="sm">
          <EntryLink
            href={question.href}
            prefetch={false}
            aria-label={t("open", { workflow: question.title, source: question.source })}
          >
            {t("answer")}
          </EntryLink>
        </Button>
      }
    />
  );
}

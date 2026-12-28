"use client";

import Link from "next/link";
import { Workflow } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { shortRunId } from "@/components/workflows/runs/run-reference";
import type { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";
import { ROUTES } from "@/lib/constants";
import { getPathname } from "@/lib/locale-navigation";
import { formatDateTimeSeconds } from "@/lib/utils";
import { workflowQuestionAnchor } from "@/lib/workflows/run-questions";
import styles from "./inbox-row.module.css";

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
    <section aria-labelledby="inbox-workflow-questions" className="border-b last:border-b-0">
      <h2
        id="inbox-workflow-questions"
        data-tour="inbox-workflow-questions"
        className="text-muted-foreground pt-4 pb-2 text-xs font-medium max-sm:px-3"
      >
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
      <ul className="list-rows pb-2">
        {rows.map((question) => (
          <li key={question.id}>
            <Link
              href={question.href}
              prefetch={false}
              aria-label={t("open", { workflow: question.title, source: question.source })}
              className={`${styles.row} list-row focus-visible:bg-muted/40 outline-offset-[-2px]`}
            >
              <span
                className={`${styles.mark} bg-muted/50 flex shrink-0 items-center justify-center rounded-lg`}
              >
                <Workflow className="text-muted-foreground size-4" aria-hidden />
              </span>
              <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className={styles.title}>{question.title}</span>
                <span className={styles.metadata}>{question.source}</span>
              </span>
              <span className={`${styles.actions} text-sm font-medium`}>{t("answer")}</span>
            </Link>
          </li>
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

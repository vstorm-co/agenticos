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

export function WorkflowQuestionsWaiting({
  questions,
}: {
  questions: ReturnType<typeof useWaitingWorkflowQuestions>;
}) {
  const t = useTranslations("inbox.workflowQuestions");
  const general = useTranslations("inbox.questions");
  const locale = useLocale();
  const rows = new Map(questions.items.map((item) => [item.node_run_id, item]));

  return (
    <section aria-labelledby="inbox-workflow-questions" className="border-b last:border-b-0">
      <h2
        id="inbox-workflow-questions"
        data-tour="inbox-workflow-questions"
        className="text-muted-foreground px-4 pt-4 pb-2 text-xs font-medium sm:px-5"
      >
        {t("title")}
      </h2>
      {questions.error && (
        <div className="flex flex-wrap items-center gap-2 px-4 pb-3 text-sm sm:px-5">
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
      <ul className="pb-2">
        {Array.from(rows.values(), (question) => {
          const source = t("source", {
            step: question.node_name ?? t("agentStep"),
            run: shortRunId(question.workflow_run_id),
            asked: formatDateTimeSeconds(question.asked_at, locale),
          });
          const runPath = getPathname({
            href: ROUTES.WORKFLOW_RUN_DETAIL(question.workflow_id, question.workflow_run_id),
            locale,
          });
          return (
            <li key={question.node_run_id}>
              <Link
                href={`${runPath}#${workflowQuestionAnchor(question.node_run_id)}`}
                prefetch={false}
                aria-label={t("open", { workflow: question.workflow_name, source })}
                className={`${styles.row} focus-visible:bg-muted/40 outline-offset-[-2px]`}
              >
                <span
                  className={`${styles.mark} bg-muted/50 flex shrink-0 items-center justify-center rounded-lg`}
                >
                  <Workflow className="text-muted-foreground size-4" aria-hidden />
                </span>
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className={styles.title}>{question.workflow_name}</span>
                  <span className={styles.metadata}>{source}</span>
                </span>
                <span className={`${styles.actions} text-sm font-medium`}>{t("answer")}</span>
              </Link>
            </li>
          );
        })}
      </ul>
      {questions.hasNextPage && (
        <div className="px-4 pb-3 sm:px-5">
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

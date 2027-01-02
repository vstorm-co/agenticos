"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { percent } from "@/components/evals/format";
import { sideName } from "@/components/evals/names";
import type { VersionStep } from "@/components/evals/version-steps";
import { DataTable, type Column } from "@/components/ui";
import { useAnswersBy } from "@/hooks/use-latest-answers";
import { ROUTES } from "@/lib/constants";
import { cn, formatDateTime } from "@/lib/utils";
import type { DatasetCase } from "@/types/datasets";
import { AnswerMark } from "./case-answer";
import { AddQuestion, useQuestion } from "./case-list";

/** Every question against every version: where a change helped, and what it broke. */
export function VersionResults({
  cases,
  steps,
  onOpen,
  onAdd,
}: {
  cases: DatasetCase[];
  /** The versions measured, oldest first. */
  steps: readonly VersionStep[];
  onOpen: (item: DatasetCase) => void;
  onAdd?: () => void;
}) {
  const t = useTranslations("datasets");
  const tEvals = useTranslations("evals");
  const locale = useLocale();
  const question = useQuestion();
  const answers = useAnswersBy(
    steps,
    cases.map((item) => item.case_id),
  );
  const columns: Column<DatasetCase>[] = [
    {
      key: "input",
      kind: "text",
      header: t("table.question"),
      className: "min-w-48",
      cell: (item) => (
        <>
          <span className="line-clamp-2 text-sm font-medium wrap-anywhere">{question(item)}</span>
          {!item.masked && (item.reference_answer ?? item.counter_example) && (
            <span className="text-muted-foreground mt-0.5 line-clamp-1 text-xs wrap-anywhere">
              {item.reference_answer ?? item.counter_example}
            </span>
          )}
        </>
      ),
    },
    ...steps.map(({ run, arm }, index): Column<DatasetCase> => {
      const name = sideName(arm, tEvals, run.proposal_check);
      return {
        key: run.id,
        kind: "choice",
        align: "center",
        className: "w-20",
        stackedLabel: name,
        header: (
          <Link
            href={`${ROUTES.AGENTS}/${run.agent_id}/evals/${run.id}`}
            title={formatDateTime(run.created_at, locale)}
            className="hover:text-foreground focus-visible:ring-ring rounded-sm outline-none focus-visible:ring-2"
          >
            {name}
          </Link>
        ),
        cell: (item) => {
          const answer = answers[index]?.get(item.case_id);
          return answer ? (
            <span className="inline-flex align-middle">
              <AnswerMark passed={answer.passed} />
            </span>
          ) : (
            <span className="text-muted-foreground" title={t("versions.notAsked")}>
              –
            </span>
          );
        },
      };
    }),
  ];
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 md:overflow-y-auto">
      <DataTable columns={columns} rows={cases} getRowKey={(item) => item.id} onRowClick={onOpen} />
      <dl className="flex flex-wrap items-center gap-y-2 ps-1 pe-9 text-sm font-medium">
        <dt className="min-w-28 flex-1 md:min-w-48">{t("versions.right")}</dt>
        {steps.map(({ run, rate }, index) => (
          <dd
            key={run.id}
            className={cn(
              "w-20 text-center tabular-nums",
              index < steps.length - 1 && "text-muted-foreground",
            )}
          >
            {percent(rate, locale)}
          </dd>
        ))}
      </dl>
      {onAdd && <AddQuestion onAdd={onAdd} />}
    </div>
  );
}

"use client";

import { useState } from "react";
import Link from "next/link";
import { AlertTriangle, ListChecks, ListX, ThumbsDown, ThumbsUp } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui";
import { useImprovementEvidence } from "@/hooks/use-improvements";
import { useDataset, useDatasetCases } from "@/hooks/use-datasets";
import { cn } from "@/lib/utils";
import { getErrorMessage } from "@/lib/api-error";
import type { Improvement } from "@/types/improvement";
import type { Dataset, DatasetCase } from "@/types/datasets";
import { WriteQuestions } from "./write-questions";
import { StepError } from "./step-error";
import { Details, Proportion, StateBadge } from "./widgets";
import { useReadOnly } from "./read-only";

export function StartSignals({ agentId, datasetId }: { agentId: string; datasetId: string }) {
  const t = useTranslations("improvement");
  const tErrors = useTranslations("errors");
  const sources = useImprovementEvidence(agentId, { datasetId: datasetId || null });
  const evidence = sources.evidence;
  const counts = { down: 0, liked: 0, failed: 0, training: 0, reviewed: 0 };
  for (const item of evidence?.items ?? []) {
    if (item.kind === "train_eval") {
      if (item.status === "train_eval_failure") counts.training++;
      else counts.reviewed++;
    } else if (item.rating < 0) counts.down++;
    else if (item.rating > 0) counts.liked++;
    else counts.failed++;
  }
  return (
    <section className="space-y-2" aria-label={t("sourceSignals")}>
      {sources.error ? (
        <p role="alert">{getErrorMessage(sources.error, tErrors)}</p>
      ) : sources.isLoading || !evidence || (sources.isFetching && evidence.items.length === 0) ? (
        <p role="status">{t("loading")}</p>
      ) : (
        <>
          <dl className="grid grid-cols-2 gap-2">
            {[
              {
                label: t("ratedSignals"),
                value: counts.down,
                icon: ThumbsDown,
              },
              {
                label: t("likedSignals"),
                value: counts.liked,
                icon: ThumbsUp,
              },
              {
                label: t("failedSignals"),
                value: counts.failed,
                icon: AlertTriangle,
              },
              ...(counts.training > 0
                ? [
                    {
                      label: t("trainSignals"),
                      value: counts.training,
                      icon: ListX,
                    },
                  ]
                : []),
              ...(counts.reviewed > 0
                ? [{ label: t("reviewedSignals"), value: counts.reviewed, icon: ListChecks }]
                : []),
            ].map(({ label, value, icon: Icon }) => (
              <div
                key={label}
                className={cn(
                  "flex flex-col gap-2 rounded-lg border p-3 sm:flex-row sm:items-center",
                  Icon === ListX && "col-span-2 flex-row items-center",
                )}
              >
                <dt className="text-muted-foreground flex min-w-0 flex-1 items-start gap-2 text-xs">
                  <Icon className="size-4 shrink-0" aria-hidden />
                  <span>{label}</span>
                </dt>
                <dd
                  className={cn(
                    "mt-auto text-2xl font-semibold tabular-nums sm:mt-0",
                    Icon === ListX && "mt-0",
                  )}
                >
                  {value}
                </dd>
              </div>
            ))}
          </dl>
          <p className="text-muted-foreground text-xs">
            {t("signalWindow", { count: evidence.items.length, limit: evidence.sample_limit })}
          </p>
          {evidence.items.length === 0 && (
            <p className="text-muted-foreground text-sm">{t("noLearningExamples")}</p>
          )}
        </>
      )}
    </section>
  );
}

const SOURCE_LIMIT = 100;

/** Rated answers become questions: a thumbs-down keeps the answer to avoid, a thumbs-up the good one. */
function sourceCounts(cases: DatasetCase[]) {
  const rated = cases.filter((item) => item.source === "conversation");
  const down = rated.filter((item) => item.counter_example !== null).length;
  const written = cases.filter((item) => item.source === "synthetic").length;
  return {
    down,
    liked: rated.length - down,
    written,
    other: cases.length - rated.length - written,
  };
}

const MORE_QUESTIONS = 5;

/** The share of questions each attempt keeps aside; a dataset that never set one keeps half. */
function holdoutShare(dataset: Dataset): string {
  return dataset.improvement_holdout_share ?? "0.5";
}

/**
 * How many more questions to write so the session has enough not used to write the
 * changes. The server's own count of what is missing decides it; a new question
 * lands on either side, so twice the shortfall is asked for.
 */
function questionsToWrite(session: Improvement): number {
  const missing = Number(session.iterations[0]?.verdict_detail?.missing_holdout ?? 0);
  return missing > 0 ? Math.max(MORE_QUESTIONS, missing * 2) : 0;
}

/** Each attempt draws its own share of the questions to keep aside, rounded half up. */
function drawnHoldout(share: string, total: number): number {
  return Math.floor(Number(share) * total + 0.5 + 1e-9);
}

/** The newest attempt that knows how many questions it is measured on. */
function countedAttempt(session: Improvement) {
  const last = session.iterations.filter((item) => typeof item.held_out === "number").at(-1);
  return last && { attempt: last.number, heldOut: last.held_out! };
}

/**
 * Where a question set's questions come from, and how many help write the changes
 * against how many are kept aside to check them. Before the session starts it is
 * about the first attempt's count from the estimate (the dataset's share until that
 * arrives); once it has, the count the newest attempt is measured on.
 */
export function QuestionSetFigures({
  cases,
  share,
  checked,
  expected,
}: {
  cases: DatasetCase[];
  share: string;
  checked?: { attempt: number; heldOut: number };
  expected?: number;
}) {
  const t = useTranslations("improvement");
  const sources = sourceCounts(cases);
  const holdout = checked ? checked.heldOut : (expected ?? drawnHoldout(share, cases.length));
  const train = Math.max(0, cases.length - holdout);
  const label = checked
    ? t("widgets.partitionAttempt", { train, holdout, attempt: checked.attempt })
    : expected !== undefined
      ? t("widgets.partitionStart", { train, holdout })
      : t("widgets.partitionAbout", { train, holdout });
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <figure className="space-y-3 rounded-xl border p-4">
        <figcaption className="text-sm font-medium">{t("widgets.whereFrom")}</figcaption>
        <Proportion
          label={t("questionSources", { count: cases.length, ...sources })}
          parts={[
            { label: t("widgets.fromRatedDown"), value: sources.down, fill: "var(--series-4)" },
            { label: t("widgets.fromLiked"), value: sources.liked, fill: "var(--series-2)" },
            { label: t("widgets.written"), value: sources.written, fill: "var(--series-1)" },
            { label: t("widgets.byHand"), value: sources.other, fill: "var(--series-5)" },
          ]}
        />
      </figure>
      <figure className="space-y-3 rounded-xl border p-4">
        <figcaption className="text-sm font-medium">{t("widgets.howUsed")}</figcaption>
        <Proportion
          label={label}
          parts={[
            { label: t("widgets.helpWrite"), value: train, fill: "var(--series-3)" },
            { label: t("widgets.keptAside"), value: holdout, fill: "var(--color-chart)" },
          ]}
        />
        <p className="text-muted-foreground text-xs">{label}</p>
      </figure>
    </div>
  );
}

/**
 * The question set a new session would test on, before it starts; `heldOut` is how
 * many the first attempt is measured on, from the session's estimate.
 */
export function StartQuestionSet({ datasetId, heldOut }: { datasetId: string; heldOut?: number }) {
  const t = useTranslations("improvement");
  const questions = useDatasetCases(datasetId, { limit: SOURCE_LIMIT });
  const { dataset } = useDataset(datasetId);
  if (questions.isLoading || questions.error || questions.total === 0) return null;
  return (
    <section className="space-y-3" data-tour="improvement-question-set">
      <h2 className="font-medium">{t("questionCount", { count: questions.total })}</h2>
      {dataset && questions.cases.length === questions.total && (
        <QuestionSetFigures
          cases={questions.cases}
          share={holdoutShare(dataset)}
          expected={heldOut}
        />
      )}
    </section>
  );
}

export function TestQuestions({
  session,
  reviewInitiallyOpen = false,
}: {
  session: Improvement;
  reviewInitiallyOpen?: boolean;
}) {
  const t = useTranslations("improvement");
  const [skip, setSkip] = useState(0);
  const [writtenTo, setWrittenTo] = useState<string | null>(null);
  const readOnly = useReadOnly();
  const more = questionsToWrite(session);
  const questions = useDatasetCases(session.dataset_id, {
    version: session.dataset_version,
    skip,
    limit: 20,
  });
  const all = useDatasetCases(session.dataset_id, {
    version: session.dataset_version,
    limit: SOURCE_LIMIT,
  });
  const { dataset } = useDataset(session.dataset_id);
  if (questions.error) return <StepError error={questions.error} retry={questions.refetch} />;
  if (questions.isLoading) return <p role="status">{t("loading")}</p>;
  const whole = all.cases.length === questions.total && questions.total > 0;
  return (
    <section className="space-y-6" data-tour="improvement-test-questions">
      <h2 className="text-base font-medium">{t("questionCount", { count: questions.total })}</h2>
      {whole && dataset && (
        <QuestionSetFigures
          cases={all.cases}
          share={holdoutShare(dataset)}
          checked={countedAttempt(session)}
        />
      )}
      <p className="text-muted-foreground text-sm">{t("pinnedQuestions")}</p>
      {more > 0 && (
        <div className="border-warning/35 bg-warning/5 space-y-3 rounded-xl border p-4 text-sm">
          <StateBadge tone="warn">{t("widgets.tooFew")}</StateBadge>
          <p>
            {t("tooFewHeldOut", {
              needed: Number(session.iterations[0]?.verdict_detail?.missing_holdout),
            })}
          </p>
          {writtenTo ? (
            <Link
              className="underline underline-offset-4"
              href={`/agents/${session.agent_id}/improve/new?dataset=${writtenTo}`}
            >
              {t("startWithNewQuestions")}
            </Link>
          ) : (
            !readOnly && (
              <WriteQuestions agentId={session.agent_id} more={more} onReady={setWrittenTo} />
            )
          )}
        </div>
      )}
      <Details summary={t("reviewQuestions")} initiallyOpen={reviewInitiallyOpen}>
        <ul className="divide-y">
          {questions.cases.map((item) => (
            <li key={item.id} className="space-y-2 py-3 text-sm">
              <p className="font-medium break-words">{item.input}</p>
              <p className="text-muted-foreground text-xs">
                {t(item.improvement_partition === "train" ? "trainQuestion" : "holdoutQuestion")}
              </p>
              {item.reference_answer && (
                <p className="break-words whitespace-pre-wrap">
                  {t("goodAnswer", { answer: item.reference_answer })}
                </p>
              )}
              {item.counter_example && (
                <p className="break-words whitespace-pre-wrap">
                  {t("answerToAvoid", { answer: item.counter_example })}
                </p>
              )}
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={skip === 0}
            onClick={() => setSkip(Math.max(0, skip - 20))}
          >
            {t("sourcePreviousQuestions")}
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={skip + 20 >= questions.total}
            onClick={() => setSkip(skip + 20)}
          >
            {t("sourceNextQuestions")}
          </Button>
        </div>
      </Details>
      <Link
        className="text-sm underline underline-offset-4"
        href={`/datasets/${session.dataset_id}`}
      >
        {t("editQuestions")}
      </Link>
    </section>
  );
}

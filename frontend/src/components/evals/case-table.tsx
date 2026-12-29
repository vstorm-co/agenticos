"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";

import { ErrorState, LoadingState } from "@/components/states";
import {
  Badge,
  Button,
  ListCard,
  PaginationBar,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { isLive, useEvalCases } from "@/hooks/use-eval-runs";
import { getErrorMessage } from "@/lib/api-error";
import { FILTER_CONTROL } from "@/components/ui/control-styles";
import { FilterChip } from "@/components/ui/filter-chip";
import { SidePanel, SplitView, useStackedLayout } from "@/components/ui/side-panel";
import { cn } from "@/lib/utils";
import type {
  EvalComparison,
  CaseFlip,
  CaseOutcomeFilter,
  EvalAttempt,
  EvalRun,
  EvalRunArm,
} from "@/types/eval-runs";
import { CaseDetail } from "./case-detail";
import { sideName, type SideCheck } from "./names";
import { VerdictBadge, VerdictIcon, type VerdictTone } from "./verdict-badge";

export const ALL = "all";
const PAGE = 25;
const OUTCOMES: CaseOutcomeFilter[] = ["passed", "failed", "undecided"];

export function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger aria-label={label} className={cn(FILTER_CONTROL, "w-44")}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

const FLIP_TONE: Record<Exclude<CaseFlip["flip"], "unchanged">, VerdictTone> = {
  regression: "fail",
  fixed: "pass",
  incomplete: "undecided",
};

type DotState = "passed" | "failed" | "undecided" | "incomplete" | "pending";

const STATE_TONE: Record<DotState, VerdictTone> = {
  passed: "pass",
  failed: "fail",
  undecided: "undecided",
  incomplete: "error",
  pending: "undecided",
};

function dotState(attempt: EvalAttempt | undefined): DotState {
  if (attempt === undefined || attempt.status === "pending" || attempt.status === "running") {
    return "pending";
  }
  if (attempt.state === "failed") return "failed";
  if (attempt.status === "failed" || attempt.status === "skipped") return "incomplete";
  if (attempt.outcome === null) return "undecided";
  return attempt.outcome ? "passed" : "failed";
}

/** Whether a person's review overturned what the scorers concluded. */
function corrected(attempt: EvalAttempt): boolean {
  const score = attempt.score;
  return score !== null && score.human_passed !== null && score.human_passed !== score.passed;
}

/** Each side's settled outcome, or its first answer while a comparison is unavailable. */
function AnswerStates({
  attempts,
  arms,
  check,
  comparison,
  flip,
}: {
  comparison: EvalComparison | undefined;
  flip: CaseFlip | undefined;
  attempts: EvalAttempt[];
  arms: EvalRunArm[];
  check: SideCheck | null | undefined;
}) {
  const t = useTranslations("evals");
  return (
    <span className="flex shrink-0 items-center gap-1">
      {arms.map((arm) => {
        const first = attempts.find(
          (attempt) => attempt.arm_id === arm.id && attempt.attempt === 0,
        );
        const settled =
          flip && comparison
            ? arm.id === comparison.candidate.arm_id
              ? { outcome: flip.candidate }
              : arm.id === comparison.baseline?.arm_id
                ? { outcome: flip.baseline }
                : undefined
            : undefined;
        const firstState = dotState(first);
        const state =
          settled &&
          firstState !== "incomplete" &&
          firstState !== "pending" &&
          firstState !== "undecided"
            ? settled.outcome === null
              ? "undecided"
              : settled.outcome
                ? "passed"
                : "failed"
            : firstState;
        const label = t("cases.dot", {
          side: t("sideModel", { name: sideName(arm, t, check), model: arm.model_label }),
          state,
        });
        return (
          <span key={arm.id} title={label} className="flex items-center gap-1.5">
            {arms.length > 1 && (
              <span className="text-muted-foreground text-xs">
                {arms.length === 2 && arms.some((item) => item.role === "baseline")
                  ? t(arm.role === "baseline" ? "plain.before" : "plain.after")
                  : sideName(arm, t, check)}
              </span>
            )}
            <span role="img" aria-label={label}>
              <VerdictIcon tone={STATE_TONE[state]} />
            </span>
          </span>
        );
      })}
    </span>
  );
}

/** How an answer changed against the baseline, as the page's filter puts it. */
export type CaseChange = "worse" | "better" | "wrong";

const CHANGED: Record<CaseChange, (flip: CaseFlip) => boolean> = {
  worse: (flip) => flip.flip === "regression",
  better: (flip) => flip.flip === "fixed",
  wrong: (flip) => flip.flip === "unchanged" && flip.candidate === false,
};

/** The cases that changed the way asked, in the comparison's own order. */
export function casesChanged(comparison: EvalComparison | undefined, change: CaseChange): string[] {
  return (comparison?.cases ?? []).filter(CHANGED[change]).map((flip) => flip.case_id);
}

function ChangeFilter({
  comparison,
  total,
  value,
  onChange,
}: {
  comparison: EvalComparison;
  total: number;
  value: CaseChange | null;
  onChange: (change: CaseChange | null) => void;
}) {
  const t = useTranslations("evals.cases");
  return (
    <div role="group" aria-label={t("changes")} className="flex flex-wrap gap-2">
      <FilterChip active={value === null} onClick={() => onChange(null)}>
        {t("change.all", { count: total })}
      </FilterChip>
      {(["worse", "better", "wrong"] as const).map((change) => {
        const { length } = casesChanged(comparison, change);
        return (
          (length > 0 || value === change) && (
            <FilterChip key={change} active={value === change} onClick={() => onChange(change)}>
              {t(`change.${change}`, { count: length })}
            </FilterChip>
          )
        );
      })}
    </div>
  );
}

/**
 * The run's cases, narrowed by outcome and by the tag the run view is read
 * under, each with how it moved against the baseline; the one chosen is read beside
 * the list, every arm's answer under what the case expects.
 */
export function CaseTable({
  run,
  arm,
  comparison,
  tag,
  caseIds,
  changedTotal,
  opened = null,
  onShowAll,
  change,
  onChange,
  outcome,
  onOutcomeChange,
  controls,
}: {
  controls?: ReactNode;
  run: EvalRun;
  /** Which of the changed answers are listed; null for all of them. */
  change: CaseChange | null;
  onChange: (change: CaseChange | null) => void;
  outcome: CaseOutcomeFilter | null;
  onOutcomeChange: (outcome: CaseOutcomeFilter | null) => void;
  /** The candidate whose first answers the outcome filter reads. */
  arm: string | null;
  /** How the sides compare once both have answered; none while the run answers. */
  comparison: EvalComparison | undefined;
  tag: string | null;
  /** Only these cases - the ones that changed one way, or the one asked for - until `onShowAll`. */
  caseIds: string[] | null;
  /** How many cases changed that way, when `caseIds` holds only the first of them. */
  changedTotal: number;
  /** The case to show open on arrival - one a link from elsewhere names. */
  opened?: string | null;
  onShowAll: () => void;
}) {
  const trainIds = new Set(run.proposal_check?.measurement?.train_case_ids ?? []);
  const holdoutIds = new Set(run.proposal_check?.measurement?.holdout_case_ids ?? []);
  const excludedIds = new Set(run.proposal_check?.measurement?.excluded_case_ids ?? []);
  const t = useTranslations("evals.cases");
  const tErrors = useTranslations("errors");
  const [skip, setSkip] = useState(0);
  const stacked = useStackedLayout();
  // Undefined until the reader chooses: beside the list the first answer is open then,
  // and over it - on a phone - nothing is. Null once they closed the panel.
  const [open, setOpen] = useState<string | null | undefined>(
    opened ?? (caseIds?.length === 1 ? caseIds[0] : undefined),
  );
  // Page three of one tag's or one side's cases is not page three of another's.
  // Compared as a value: the ids arrive as a new array on every render.
  const scope = JSON.stringify([arm, tag, caseIds, outcome]);
  const [seenScope, setSeenScope] = useState(scope);
  if (seenScope !== scope) {
    setSeenScope(scope);
    setSkip(0);
    setOpen((caseIds?.length === 1 ? caseIds[0] : opened) ?? undefined);
  }
  const live = isLive(run.status);
  const { cases, total, isLoading, error, refetch } = useEvalCases(run.id, {
    arm,
    outcome,
    tag,
    caseIds,
    skip,
    limit: PAGE,
    live,
  });
  // The poll that sees the run end stops this one, which may not have read the
  // last answers yet: read them once more.
  const wasLive = useRef(live);
  useEffect(() => {
    if (wasLive.current && !live) void refetch();
    wasLive.current = live;
  }, [live, refetch]);
  const tSide = useTranslations("evals");
  // Each flip with the side its case is undecided on - the one whose answer
  // reached no verdict.
  const flipOf = new Map<string, CaseFlip & { side: string }>();
  if (comparison !== undefined) {
    const { candidate, baseline } = comparison;
    for (const flip of comparison.cases) {
      const side = flip.candidate === null || baseline === null ? candidate : baseline;
      flipOf.set(flip.case_id, { ...flip, side: sideName(side, tSide, run.proposal_check) });
    }
  }

  const shown =
    cases.find((item) => item.case_id === open) ??
    (open === undefined && !stacked ? cases[0] : undefined);
  const arms = [...run.arms].sort(
    (a, b) => Number(b.role === "baseline") - Number(a.role === "baseline"),
  );
  const askedOne = opened !== null && caseIds?.[0] === opened;
  const undecided =
    (comparison?.candidate_summary.ungraded ?? 0) + (comparison?.candidate_summary.incomplete ?? 0);
  const paired = comparison !== undefined && comparison.baseline !== null;

  return (
    <SplitView
      panel={
        shown && (
          <SidePanel
            title={shown.input}
            onClose={() => setOpen(null)}
            className="w-[28rem] xl:w-[36rem]"
          >
            <CaseDetail
              attempts={shown.attempts}
              arms={run.arms}
              check={run.proposal_check}
              expectation={shown.expectation}
              datasetId={run.dataset_id}
              caseId={shown.case_id}
            />
          </SidePanel>
        )
      }
    >
      <ListCard
        namedByPage
        title={t("title", { count: total })}
        counted={isLoading || error ? null : t("title", { count: total })}
        contentClassName="space-y-3 px-0 py-3"
        controls={
          <>
            {(!paired || outcome !== null || undecided > 0) && (
              <FilterSelect
                label={t("outcomeFilter")}
                value={outcome ?? ALL}
                onChange={(value) => {
                  onOutcomeChange(OUTCOMES.find((item) => item === value) ?? null);
                  setSkip(0);
                }}
                options={[ALL, ...OUTCOMES].map((value) => ({
                  value,
                  label: t(`outcome.${value}`),
                }))}
              />
            )}
            {controls}
          </>
        }
      >
        {paired && (
          <ChangeFilter
            comparison={comparison}
            total={run.cases}
            value={change}
            onChange={onChange}
          />
        )}
        {caseIds !== null && (askedOne || changedTotal > caseIds.length) && (
          <p className="text-muted-foreground mb-2 flex flex-wrap items-center gap-2 text-sm">
            {askedOne
              ? t("askedOnly")
              : t("changedFirst", { count: caseIds.length, total: changedTotal })}
            <Button size="sm" variant="ghost" onClick={onShowAll}>
              {t("showAll")}
            </Button>
          </p>
        )}
        {isLoading ? (
          <LoadingState variant="skeleton-list" rows={4} />
        ) : error ? (
          <ErrorState description={getErrorMessage(error, tErrors)} />
        ) : (
          <ul className="list-rows">
            {cases.map((item) => {
              const flip = flipOf.get(item.case_id);
              const expanded = shown?.case_id === item.case_id;
              return (
                <li key={item.case_id}>
                  <button
                    type="button"
                    aria-expanded={expanded}
                    onClick={() => setOpen(expanded ? null : item.case_id)}
                    className={cn(
                      "list-row flex min-h-14 w-full flex-wrap items-center gap-x-3 gap-y-2 py-3 text-left",
                      expanded && "bg-accent/60",
                    )}
                  >
                    {trainIds.has(item.case_id) && (
                      <Badge variant="outline">{t("partition.train")}</Badge>
                    )}
                    {holdoutIds.has(item.case_id) && (
                      <Badge variant="secondary">{t("partition.holdout")}</Badge>
                    )}
                    {excludedIds.has(item.case_id) && (
                      <Badge variant="outline">{t("partition.excluded")}</Badge>
                    )}
                    <span className="line-clamp-2 min-w-0 flex-1 text-sm font-medium break-words">
                      {item.input}
                    </span>
                    <span className="max-sm:basis-full">
                      <AnswerStates
                        comparison={comparison}
                        flip={flip}
                        attempts={item.attempts}
                        arms={arms}
                        check={run.proposal_check}
                      />
                    </span>
                    {item.attempts.some(corrected) && (
                      <Badge variant="outline">{t("corrected")}</Badge>
                    )}
                    {flip && flip.flip !== "unchanged" && (
                      <VerdictBadge
                        tone={FLIP_TONE[flip.flip]}
                        title={flip.candidate_error ?? undefined}
                      >
                        {flip.flip === "regression" && flip.candidate_error !== null
                          ? t("flip.crashed", { confirmed: String(flip.confirmed) })
                          : t(`flip.${flip.flip}`, {
                              confirmed: String(flip.confirmed),
                              side: flip.side,
                            })}
                      </VerdictBadge>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        <PaginationBar
          page={skip / PAGE}
          pageSize={PAGE}
          total={total}
          onPage={(page) => setSkip(page * PAGE)}
        />
      </ListCard>
    </SplitView>
  );
}

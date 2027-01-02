import { useQueries } from "@tanstack/react-query";

import { evalCasesQuery, useDatasetEvalRuns } from "@/hooks/use-eval-runs";
import type { EvalAttempt, EvalCase, EvalRun, EvalRunArm } from "@/types/eval-runs";

/** What an agent said to one question the last time it was asked. */
export interface LatestAnswer {
  agentId: string;
  /** Null when nobody and nothing has decided yet. */
  passed: boolean | null;
  answer: string | null;
  error: string | null;
}

/** One side of one run: whose answers to read. */
export interface AnsweredBy {
  run: EvalRun;
  arm: EvalRunArm;
}

/** The answer a case settled on: the newest attempt that got as far as an answer. */
function settled(attempts: readonly EvalAttempt[]): EvalAttempt | undefined {
  return attempts.reduce<EvalAttempt | undefined>(
    (best, one) => (best === undefined || one.attempt > best.attempt ? one : best),
    undefined,
  );
}

function answersOf({ run, arm }: AnsweredBy, cases: readonly EvalCase[]) {
  const answers = new Map<string, LatestAnswer>();
  for (const one of cases) {
    const attempt = settled(one.attempts.filter((entry) => entry.arm_id === arm.id));
    if (attempt === undefined) continue;
    answers.set(one.case_id, {
      agentId: run.agent_id,
      passed: attempt.outcome,
      answer: attempt.answer,
      error: attempt.error,
    });
  }
  return answers;
}

/**
 * Whether a run asked one question of a dataset that holds more: "Ask it again".
 * It says how that question goes now, and nothing about the dataset or a version.
 */
export function askedOne(run: Pick<EvalRun, "cases">, caseCount: number): boolean {
  return run.cases === 1 && caseCount > 1;
}

/**
 * How each of these sides answered these cases, in the order the sides are given.
 *
 * Only the cases on screen are asked for: a dataset holds more questions than a
 * page, and a run holds every one of them.
 */
export function useAnswersBy(
  sides: readonly AnsweredBy[],
  caseIds: string[],
): Map<string, LatestAnswer>[] {
  const results = useQueries({
    queries: sides.map(({ run, arm }) =>
      evalCasesQuery(run.id, {
        caseIds,
        arm: arm.id,
        limit: Math.max(1, caseIds.length),
        enabled: caseIds.length > 0,
      }),
    ),
  });
  return sides.map((side, index) => answersOf(side, results[index]?.data?.items ?? []));
}

/**
 * The newest answers to these cases, keyed by case: the newest finished run of the
 * dataset, and what was asked again since. The tested side answers, never the
 * baseline it was compared with.
 */
export function useLatestAnswers(
  datasetId: string,
  caseIds: string[],
  { enabled = true, caseCount = 0 }: { enabled?: boolean; caseCount?: number } = {},
): Map<string, LatestAnswer> {
  const { runs } = useDatasetEvalRuns(datasetId, { limit: 10, enabled });
  const finished = runs.filter((run) => run.status === "completed");
  const whole = finished.findIndex((run) => !askedOne(run, caseCount));
  const newest = whole < 0 ? finished : finished.slice(0, whole + 1);
  const sides = newest.flatMap((run) => {
    const arm = run.arms.find((one) => one.role === "candidate");
    return arm === undefined || run.agent_id !== newest.at(-1)?.agent_id ? [] : [{ run, arm }];
  });
  const answers = useAnswersBy(enabled ? sides : [], caseIds);
  // Oldest first, so what was asked last is what stays.
  return new Map(answers.reverse().flatMap((one) => [...one]));
}

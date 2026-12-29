import { useDatasetEvalRuns, useEvalCases } from "@/hooks/use-eval-runs";
import type { EvalAttempt } from "@/types/eval-runs";

/** What an agent said to one question the last time it was asked. */
export interface LatestAnswer {
  agentId: string;
  /** Null when nobody and nothing has decided yet. */
  passed: boolean | null;
  answer: string | null;
  error: string | null;
}

/** The answer a case settled on: the newest attempt that got as far as an answer. */
function settled(attempts: readonly EvalAttempt[]): EvalAttempt | undefined {
  return attempts.reduce<EvalAttempt | undefined>(
    (best, one) => (best === undefined || one.attempt > best.attempt ? one : best),
    undefined,
  );
}

/**
 * The newest finished run's answers to these cases, keyed by case.
 *
 * Only the cases on screen are asked for: a dataset holds more questions than a
 * page, and a run holds every one of them. The tested side answers, never the
 * baseline it was compared with.
 */
export function useLatestAnswers(
  datasetId: string,
  caseIds: string[],
  { enabled = true }: { enabled?: boolean } = {},
): Map<string, LatestAnswer> {
  const { runs } = useDatasetEvalRuns(datasetId, { limit: 10, enabled });
  const run = runs.find((one) => one.status === "completed");
  const arm = run?.arms.find((one) => one.role === "candidate");
  const { cases } = useEvalCases(run?.id ?? "", {
    caseIds,
    arm: arm?.id ?? null,
    limit: Math.max(1, caseIds.length),
    enabled: enabled && arm !== undefined && caseIds.length > 0,
  });
  const answers = new Map<string, LatestAnswer>();
  if (run === undefined || arm === undefined) return answers;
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

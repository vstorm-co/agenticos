"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { ContinueSession } from "@/components/improvement/continue-session";
import { useReadOnly } from "@/components/improvement/read-only";
import { Button, Checkbox, Label } from "@/components/ui";
import { useSkillAccept } from "@/hooks/use-skill-improvement";
import { useReturnToMain } from "@/hooks/use-skill-merge";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { isMerge } from "@/lib/improvement-steps";
import type { CheckOutcome, SkillCheck } from "@/types/skill-checks";
import type {
  MergeOutcome,
  SkillImprovement,
  SkillImprovementForked,
} from "@/types/skill-improvement";
import type { ReturnedToMain } from "@/types/skill-merge";
import { AddTestQuestions } from "./add-test-questions";
import { CheckAgain } from "./check-again";
import { ForkDialog } from "./fork-dialog";
import { MainAloneAcknowledge, unmeasured } from "./main-alone";
import { MergeAgain } from "./merge-again";

/**
 * Whether a decision was refused because the line got a newer version or new agents
 * since the check - the refusals Check again answers, or for a merge, starting it again.
 * Other 409s, such as a check decided elsewhere, are only said.
 */
function movedLine(failure: unknown): boolean {
  return (
    failure instanceof ApiError &&
    (failure.code === "LINE_MOVED" ||
      (failure.code === "CONCURRENT_CHANGE" &&
        (failure.details?.version !== undefined || failure.details?.agents !== undefined)))
  );
}

/**
 * The outcomes that change the line, each held until the person confirms it. A fork
 * leaves the line as it is and is confirmed in its own dialog.
 */
const WRITES: (CheckOutcome | MergeOutcome)[] = [
  "apply",
  "apply_and_pin",
  "catch_up",
  "return_to_main",
];

/** A check as judged: a review of a case judges it again and keeps its id. */
function judged(check: SkillCheck): string {
  return `${check.id}:${check.result_hash}`;
}

/**
 * What to do with a measured attempt. The check decides what may be done: applying
 * when nobody is worse, pinning the agents it made worse when somebody is, improving
 * further, or discarding it - and on main, whatever it found, saving it as a fork for
 * the agents the person picks. A reader who may
 * not edit the skill sees the verdict and none of the decisions. A result whose line or
 * agents moved since its check offers Check again in place of the decisions it no longer
 * backs. A catch-up takes the merge into the fork, or - when main alone made nobody worse
 * - returns the fork's agents to main instead.
 */
export function SkillAccept({
  session,
  check,
  onStarted,
  onReturned,
  onForked,
}: {
  session: SkillImprovement;
  check: SkillCheck;
  onStarted: () => void;
  /** What returning the fork's agents to main did, which outlives this view. */
  onReturned?: (returned: ReturnedToMain) => void;
  /** What forking the change did, which outlives this view. */
  onForked?: (forked: SkillImprovementForked) => void;
}) {
  const t = useTranslations("skillImprovement.accept");
  const tErrors = useTranslations("errors");
  const tImprovement = useTranslations("improvement");
  const locale = useLocale();
  const readOnly = useReadOnly();
  const { apply, fork } = useSkillAccept(session.skill_id, session.id);
  const returnToMain = useReturnToMain(session.skill_id, session.id);
  const busy = apply.isPending || fork.isPending || returnToMain.isPending;
  const catchUp = session.purpose === "catch_up";
  const list = new Intl.ListFormat(locale, { type: "conjunction" });
  const names = (state: string) =>
    list.format(check.agents.filter((row) => row.state === state).map((row) => row.agent.name));
  const unknown =
    check.agents.filter((row) => row.state === "unknown").length + check.hidden_unknown;
  const unknownNames = names("unknown");
  const alone = session.main_alone_check;
  // A confirmation or an acknowledgement holds for the results, as judged, that were on
  // screen when it was given.
  const reviewed = alone ? `${judged(check)}|${judged(alone)}` : judged(check);
  const [acknowledgedFor, setAcknowledgedFor] = useState<string | null>(null);
  const acknowledged = acknowledgedFor === judged(check);
  const [aloneAcknowledgedFor, setAloneAcknowledgedFor] = useState<string | null>(null);
  const aloneAcknowledged = !!alone && aloneAcknowledgedFor === judged(alone);
  const aloneUnknown = unmeasured(alone);
  const [confirmedFor, setConfirmedFor] = useState<string | null>(null);
  const confirmed = confirmedFor === reviewed;
  const [refusal, setRefusal] = useState<string | null>(null);
  const [lineMoved, setLineMoved] = useState(false);
  const blockedOnFork =
    check.verdict === "blocked" &&
    session.fork_id !== null &&
    !session.outcomes.includes("apply_and_pin") &&
    !session.outcomes.includes("fork_for_helped");
  const writes = session.outcomes.some((outcome) => WRITES.includes(outcome));
  const held = !confirmed || (unknown > 0 && !acknowledged);
  const recheck = session.stale === true || lineMoved;

  /** Runs a decision; resolves to why it was refused, or null once it went through. */
  async function decide(write: () => Promise<unknown>): Promise<string | null> {
    setRefusal(null);
    try {
      await write();
      return null;
    } catch (failure) {
      if (movedLine(failure)) setLineMoved(true);
      const changed = failure instanceof ApiError && failure.details?.reviewed_check_id;
      if (changed) setConfirmedFor(null);
      const refused = changed ? tImprovement("acceptChanged") : getErrorMessage(failure, tErrors);
      setRefusal(refused);
      return refused;
    }
  }
  const applyIt = (pinWorse: boolean) =>
    decide(() =>
      apply.mutateAsync({
        check_id: check.id,
        result_hash: check.result_hash,
        acknowledge_unknown: acknowledged,
        pin_worse: pinWorse,
      }),
    );

  const decisions = (
    <>
      {session.outcomes.includes("apply") && (
        <Button disabled={held} loading={busy} onClick={() => void applyIt(false)}>
          {t("apply", { line: session.line_name })}
        </Button>
      )}
      {session.outcomes.includes("apply_and_pin") && (
        <Button variant="outline" disabled={held} loading={busy} onClick={() => void applyIt(true)}>
          {t("applyAndPin", { names: names("worse") })}
        </Button>
      )}
      {session.outcomes.includes("fork_for_helped") && (
        <ForkDialog
          skillId={session.skill_id}
          check={check}
          attempt={session.iteration}
          disabled={unknown > 0 && !acknowledged}
          busy={busy}
          onFork={(choice) =>
            decide(async () => {
              const done = await fork.mutateAsync({
                ...choice,
                check_id: check.id,
                result_hash: check.result_hash,
                acknowledge_unknown: acknowledged,
              });
              onForked?.(done);
            })
          }
        />
      )}
      {session.outcomes.includes("catch_up") && (
        <Button disabled={held} loading={busy} onClick={() => void applyIt(false)}>
          {t("catchUp", { line: session.line_name })}
        </Button>
      )}
      {session.outcomes.includes("return_to_main") && (
        <Button
          variant="outline"
          disabled={!confirmed || !alone || (aloneUnknown > 0 && !aloneAcknowledged)}
          loading={busy}
          onClick={() =>
            void decide(async () => {
              const done = await returnToMain.mutateAsync({
                checkId: alone!.id,
                resultHash: alone!.result_hash,
                acknowledgeUnknown: aloneAcknowledged,
              });
              onReturned?.(done.returned);
            })
          }
        >
          {t("returnToMain", { line: session.line_name })}
        </Button>
      )}
    </>
  );

  return (
    <section className="space-y-4 rounded-xl border p-6" data-tour="skill-improvement-accept">
      <h2 className="font-medium">{t("title")}</h2>
      {check.verdict !== null && (
        <p className="text-sm">{t(`${catchUp ? "catchUpVerdict" : "verdict"}.${check.verdict}`)}</p>
      )}
      {check.warnings.map((warning) => (
        <p key={warning} className="text-warning text-sm">
          {t(`warning.${warning}`)}
        </p>
      ))}
      {blockedOnFork && <p className="text-muted-foreground text-sm">{t("forkLineOnly")}</p>}
      {readOnly ? null : (
        <>
          {!recheck && unknown > 0 && (
            <div className="space-y-2 rounded-lg border p-3">
              <div className="flex items-start gap-2">
                <Checkbox
                  id="skill-accept-unknown"
                  checked={acknowledged}
                  onCheckedChange={(checked) =>
                    setAcknowledgedFor(checked === true ? judged(check) : null)
                  }
                />
                <Label htmlFor="skill-accept-unknown" className="leading-snug font-normal">
                  {t("acknowledge", {
                    count: unknown,
                    names: unknownNames,
                    named: unknownNames === "" ? "no" : "yes",
                  })}
                </Label>
              </div>
              <AddTestQuestions skillId={session.skill_id} />
            </div>
          )}
          {!recheck && aloneUnknown > 0 && alone && session.outcomes.includes("return_to_main") && (
            <MainAloneAcknowledge
              check={alone}
              checked={aloneAcknowledged}
              onChange={(checked) => setAloneAcknowledgedFor(checked ? judged(alone) : null)}
            />
          )}
          {!recheck && writes && (
            <div className="flex items-start gap-2">
              <Checkbox
                id="skill-accept-confirm"
                checked={confirmed}
                onCheckedChange={(checked) => setConfirmedFor(checked === true ? reviewed : null)}
              />
              <Label htmlFor="skill-accept-confirm" className="leading-snug font-normal">
                {tImprovement("confirmation")}
              </Label>
            </div>
          )}
          {refusal !== null && (
            <p role="alert" className="text-destructive-ink text-sm">
              {refusal}
            </p>
          )}
          {recheck &&
            (isMerge(session) ? (
              <MergeAgain session={session} />
            ) : (
              <CheckAgain session={session} onStarted={onStarted} />
            ))}
          <ContinueSession
            session={session}
            lead={recheck ? undefined : decisions}
            emphasis={{ again: "outline", end: "ghost" }}
            onStarted={onStarted}
          />
        </>
      )}
    </section>
  );
}

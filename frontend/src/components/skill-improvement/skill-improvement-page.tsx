"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { AttemptChanges } from "@/components/improvement/attempt-changes";
import { AttemptHistory } from "@/components/improvement/attempt-history";
import { ContinueSession } from "@/components/improvement/continue-session";
import { ImprovementShell, WorkingNote } from "@/components/improvement/improvement-shell";
import { type ReadOnlyReason } from "@/components/improvement/read-only";
import { AcceptedChanges, TriedChanges } from "@/components/improvement/tried-changes";
import { ErrorState, LoadingState } from "@/components/states";
import { Button, Card, ListCard } from "@/components/ui";
import { useSkill } from "@/hooks";
import { useImprovement } from "@/hooks/use-improvements";
import { usePermissions } from "@/hooks/use-permissions";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { useSkillMerge } from "@/hooks/use-skill-merge";
import {
  isActive,
  isClosed,
  isMerge,
  isReachable,
  standing,
  stopOf,
} from "@/lib/improvement-steps";
import { Perm } from "@/types/permissions";
import type { SkillImprovement, SkillImprovementForked } from "@/types/skill-improvement";
import type { MergeKind, ReturnedToMain } from "@/types/skill-merge";
import { CheckAgain } from "./check-again";
import { CheckAgents } from "./check-agents";
import { CheckEstimate } from "./check-estimate";
import { MainAloneChoice, MainAloneResult } from "./main-alone";
import { MergeAgain } from "./merge-again";
import { MergeChanges } from "./merge-changes";
import { MergeStart } from "./merge-start";
import { ForkedSummary } from "./forked-summary";
import { SkillImprovementHeader } from "./improvement-header";
import { ReturnedSummary } from "./returned-summary";
import { SkillAccept } from "./skill-accept";
import { SkillStart } from "./skill-start";
import { SkillUnderstand } from "./skill-understand";
import { SkillVariantSearch } from "./skill-variant-search";

/**
 * Improving a skill, step by step, on the line the person chose: the agent Improve
 * wizard's frame, with every step's result told agent by agent.
 */
export function SkillImprovementPage({
  skillId,
  sessionId,
  forkId,
  fromRun = null,
  merge = null,
}: {
  skillId: string;
  sessionId: string;
  /** For a new session, the line to improve; null is main. */
  forkId: string | null;
  /** For a new session, the agent session that handed its skill problems over. */
  fromRun?: string | null;
  /** For a new session on a fork, merging it with main instead of improving it. */
  merge?: MergeKind | null;
}) {
  const t = useTranslations("skillImprovement");
  const common = useTranslations("common");
  const tErrors = useTranslations("errors");
  const { skill, isLoading, error, refetch } = useSkill(skillId);
  const permissions = usePermissions();
  if (isLoading) return <LoadingState variant="pending" />;
  if (error || !skill)
    return (
      <ErrorState
        description={getErrorMessage(error, tErrors)}
        cta={{ label: common("retry"), onClick: () => void refetch() }}
      />
    );
  const header = (
    <SkillImprovementHeader
      skillId={skillId}
      skillName={skill.name}
      merge={
        sessionId === "new" && merge !== null && forkId !== null ? { kind: merge, forkId } : null
      }
    />
  );
  const canViewRuns = permissions.can(Perm.runsView);
  // Until the set is in, a missing permission is unknown rather than refused.
  const permissionsUnknown = !canViewRuns && !permissions.isLoaded;
  // A session is read from the line agents' runs; starting one changes the skill too.
  if (permissionsUnknown || !canViewRuns || (!skill.can_edit && sessionId === "new"))
    return (
      <div className="w-full space-y-6 pb-16">
        {header}
        {permissionsUnknown && permissions.error ? (
          <ErrorState
            description={getErrorMessage(permissions.error, tErrors)}
            cta={{ label: common("retry"), onClick: () => void permissions.refetch() }}
          />
        ) : permissionsUnknown ? (
          <LoadingState variant="pending" />
        ) : (
          <>
            <p role="alert">{t("permission")}</p>
            <Link
              className="text-sm underline underline-offset-4"
              href={ROUTES.SKILL_DETAIL(skillId)}
            >
              {t("openSkill")}
            </Link>
          </>
        )}
      </div>
    );
  return (
    <div className="w-full space-y-6 pb-16">
      {sessionId === "new" && header}
      {sessionId === "new" && merge !== null && forkId !== null ? (
        <MergeStart skillId={skillId} forkId={forkId} kind={merge} />
      ) : sessionId === "new" ? (
        <SkillStart skillId={skillId} forkId={forkId} fromRun={fromRun} />
      ) : (
        <SkillSession
          skillId={skillId}
          skillName={skill.name}
          sessionId={sessionId}
          canEdit={skill.can_edit === true}
        />
      )}
    </div>
  );
}

function SkillSession({
  skillId,
  skillName,
  sessionId,
  canEdit,
}: {
  skillId: string;
  skillName: string;
  sessionId: string;
  canEdit: boolean;
}) {
  const t = useTranslations("skillImprovement");
  const tImprovement = useTranslations("improvement");
  const tErrors = useTranslations("errors");
  const actions = useImprovement({ skillId }, sessionId);
  const [wordingOpen, setWordingOpen] = useState(false);
  const [mainAlone, setMainAlone] = useState(true);
  // Kept here: returning to main closes the session, which takes Accept off the screen.
  const [returned, setReturned] = useState<ReturnedToMain | null>(null);
  const [forked, setForked] = useState<SkillImprovementForked | null>(null);
  const session = actions.session as SkillImprovement | undefined;
  const merging = session !== undefined && isMerge(session);
  // Read once the session stops at Changes; while it works, the model is still writing.
  const { merge } = useSkillMerge(skillId, sessionId, {
    at: session ? standing(session) : "",
    enabled: merging && !isActive(session),
  });
  const catchUp = session?.purpose === "catch_up";
  const body = useMemo(
    () => (catchUp ? { main_alone: mainAlone } : undefined),
    [catchUp, mainAlone],
  );
  const unread = <SkillImprovementHeader skillId={skillId} skillName={skillName} />;
  if (actions.isLoading)
    return (
      <>
        {unread}
        <LoadingState variant="pending" />
      </>
    );
  if (actions.error || !session)
    return (
      <>
        {unread}
        <ErrorState
          description={getErrorMessage(actions.error, tErrors)}
          cta={{ label: tImprovement("retryRead"), onClick: () => void actions.refetch() }}
        />
      </>
    );
  const readOnly: ReadOnlyReason | null = isClosed(session)
    ? "finished"
    : canEdit && !session.text_hidden
      ? null
      : "viewOnly";
  const withheld = <p className="text-muted-foreground text-sm">{t("textHidden")}</p>;
  const check = session.check;
  const chosen = session.iterations.find((round) => round.id === session.best_iteration_id);
  const measured = check ? (
    <CheckAgents check={check} />
  ) : (
    <WorkingNote>{t("checkWaiting")}</WorkingNote>
  );
  return (
    <>
      <SkillImprovementHeader
        skillId={skillId}
        skillName={skillName}
        actions={
          <Button variant="outline" asChild>
            <Link href={ROUTES.SKILL_DETAIL(skillId)}>{t("openSkill")}</Link>
          </Button>
        }
        merge={
          session.purpose === "catch_up"
            ? { kind: "catch_up", forkId: session.fork_id }
            : session.purpose === "to_main"
              ? { kind: "to_main", forkId: session.source_fork_id ?? null }
              : null
        }
      />
      <ImprovementShell
        session={session}
        readOnly={readOnly}
        closeHref={ROUTES.SKILL_DETAIL(skillId)}
        attempts={
          <section className="space-y-4">
            <h2 className="text-sm font-medium">{tImprovement("attemptsTitle")}</h2>
            <ul className="divide-y rounded-xl border">
              {session.iterations.map((round) => (
                <li key={round.id} className="p-4 text-sm">
                  {tImprovement("triedAttempt", {
                    number: round.number,
                    verdict: round.verdict ?? (round.batch_id ? "unmeasured" : "none"),
                    dropped: round.dropped.length,
                  })}
                </li>
              ))}
            </ul>
          </section>
        }
        wordingOpen={wordingOpen}
        nextStepDetail={(quote) => (
          <>
            <CheckEstimate quote={quote} />
            {catchUp && (
              <MainAloneChoice quote={quote} checked={mainAlone} onChange={setMainAlone} />
            )}
          </>
        )}
        nextStep={
          merging
            ? {
                hint: t(`mergeHint.${session.purpose}`),
                blocked: session.stale
                  ? t("mergeAgain.moved")
                  : !merge
                    ? t("mergeReading")
                    : merge.unresolved
                      ? t("settleFirst", { count: merge.unresolved })
                      : undefined,
                body,
                revision: merge?.updated_at ?? null,
              }
            : undefined
        }
        panel={({ step, views, goTo, followCurrent }) => (
          <>
            {step !== "result" && (
              <p className="text-muted-foreground text-xs">
                {t("line", { line: session.line_name })}
              </p>
            )}
            {step === "understand" &&
              (views.understand.content === "working" ? (
                <WorkingNote>{t("understandWorking")}</WorkingNote>
              ) : (
                <SkillUnderstand session={session} />
              ))}
            {step === "changes" && merging ? (
              isActive(session) && views.changes.content === "working" ? (
                <WorkingNote>{t("mergeWorking")}</WorkingNote>
              ) : (
                <>
                  {session.stale && readOnly === null && <MergeAgain session={session} />}
                  <MergeChanges
                    session={session}
                    editable={readOnly === null && stopOf(session) === "changes" && !session.stale}
                  />
                </>
              )
            ) : (
              step === "changes" &&
              (stopOf(session) === "changes" ? (
                <section className="space-y-4">
                  {session.stale && (
                    <p role="status" className="text-warning text-sm">
                      {t("staleChanges")}
                    </p>
                  )}
                  <AttemptHistory session={session} />
                  <h2 className="font-medium">
                    {tImprovement("round", {
                      number: session.iteration,
                      max: session.max_iterations,
                    })}
                  </h2>
                  <SkillVariantSearch session={session} choosable={readOnly === null} />
                  {session.text_hidden ? (
                    withheld
                  ) : (
                    <AttemptChanges
                      session={session}
                      editable={readOnly === null}
                      onEditing={setWordingOpen}
                    />
                  )}
                </section>
              ) : isActive(session) && views.changes.content === "working" ? (
                <>
                  <WorkingNote>
                    {session.stage === "searching"
                      ? t("searchWorking")
                      : tImprovement("changesWorking")}
                  </WorkingNote>
                  <SkillVariantSearch session={session} choosable={false} />
                </>
              ) : (
                <>
                  <SkillVariantSearch session={session} choosable={false} />
                  {session.iterations.some((attempt) => attempt.text_hidden) ? (
                    withheld
                  ) : (
                    <TriedChanges session={session} />
                  )}
                </>
              ))
            )}
            {step === "check" && (
              <section className="space-y-4">
                <h2 className="font-medium">{t("checkTitle")}</h2>
                {measured}
                <MainAloneResult session={session} />
              </section>
            )}
            {step === "result" && (
              <section className="space-y-4">
                <Card className="space-y-2 p-(--card-pad)">
                  <h2 className="text-base font-medium">{t("workspace.title")}</h2>
                  <p className="text-muted-foreground text-sm">{t("workspace.hint")}</p>
                  <p className="text-sm font-medium">
                    {tImprovement(
                      `status.${session.status === "accepted" ? "skillAccepted" : session.status}`,
                      { outcome: session.outcome ?? "other" },
                    )}
                  </p>
                </Card>
                <div className="grid min-w-0 items-start gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
                  <section className="min-w-0 space-y-4">
                    <h2 className="text-base font-medium">{t("workspace.agents")}</h2>
                    {measured}
                  </section>
                  {(check || chosen?.batch_id) && (
                    <ListCard title={t("workspace.skillText")}>
                      {session.text_hidden ? (
                        withheld
                      ) : chosen?.batch_id ? (
                        <AcceptedChanges session={session} round={chosen} report />
                      ) : (
                        check && (
                          <div className="max-h-96 space-y-3 overflow-y-auto text-sm leading-relaxed wrap-anywhere">
                            <p className="text-muted-foreground">{check.candidate.description}</p>
                            {/* Source, not rendered: a rendered view hides reference
                                definitions and shows a link's label without its address. */}
                            <pre className="bg-muted/40 rounded-md p-2 font-mono text-xs break-words whitespace-pre-wrap">
                              {check.candidate.content}
                            </pre>
                          </div>
                        )
                      )}
                    </ListCard>
                  )}
                </div>
                <MainAloneResult session={session} />
                {session.stale &&
                  readOnly === null &&
                  (merging ? (
                    <MergeAgain session={session} />
                  ) : (
                    <CheckAgain session={session} onStarted={followCurrent} />
                  ))}
                {readOnly === null && isReachable(views.accept) ? (
                  <Button onClick={() => goTo("accept")}>{t("toAccept")}</Button>
                ) : (
                  readOnly === null && (
                    <ContinueSession
                      session={session}
                      emphasis={{ again: "default", end: "outline" }}
                      onStarted={followCurrent}
                    />
                  )
                )}
              </section>
            )}
            {step === "accept" &&
              (check && !isClosed(session) ? (
                <SkillAccept
                  session={session}
                  check={check}
                  onStarted={followCurrent}
                  onReturned={setReturned}
                  onForked={setForked}
                />
              ) : (
                <>
                  <p className="text-sm">{t("acceptClosed")}</p>
                  {returned && <ReturnedSummary returned={returned} />}
                  {forked && <ForkedSummary forked={forked} />}
                </>
              ))}
          </>
        )}
      />
    </>
  );
}

"use client";

import { Spinner } from "@/components/ui/spinner";
import { FilteredEventDiagnostic } from "./filtered-event-diagnostic";
import { useEffect, useState } from "react";
import { Check, ChevronRight, CircleDashed, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";

import { useMoney } from "@/components/providers/currency-provider";
import { PartialBadge } from "@/components/runs/partial-badge";
import { ErrorState, LoadingState } from "@/components/states";
import {
  Button,
  Pager,
  Sheet,
  SheetClose,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui";
import { useRuns } from "@/hooks";
import { useTriggerActivation, useTriggerAttempts } from "@/hooks/use-triggers";
import { useStopParkedRun } from "@/hooks/use-stop-parked-run";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import type { AgentRun } from "@/types/runs";
import type { Trigger, TriggerAttemptList } from "@/types/triggers";

const POLL_WHILE_WAITING_MS = 3000;
/** What one page of fires holds. The server's own ceiling for a run listing. */
const PAGE = 50;

/**
 * Every time a trigger has fired: when, how it went, and a way into the run.
 *
 * **A list of runs, not a transcript.** It was the chat's own `MessageList` over
 * the run-log conversation, which reads well for one fire and badly for forty
 * identical ones: the prompt is the same every time, so the only thing
 * distinguishing two fires is the reply, and a failed run's half-answer looks
 * exactly like a complete one.
 *
 * Read through `GET /runs?trigger_id=` so independent execution chats and
 * shared history both show the complete routine history.
 *
 * `activationId` identifies the requested "Run now" fire, or is null. A fire is
 * dispatched after the request commits, so for a second there is no row for it:
 * the list shows a starting row and polls until one appears.
 */
export function TriggerRunsView({
  trigger,
  activationId,
  jobId = null,
}: {
  trigger: Trigger;
  activationId: string | null;
  jobId?: string | null;
}) {
  const t = useTranslations("triggers");
  const locale = useLocale();
  const [page, setPage] = useState(0);
  const [lastActivationId, setLastActivationId] = useState(activationId);
  if (lastActivationId !== activationId) {
    setLastActivationId(activationId);
    if (activationId !== null) setPage(0);
  }
  const [settledActivationId, setSettledActivationId] = useState<string | null>(null);
  const locallySettled = activationId !== null && settledActivationId === activationId;
  const receipt = useTriggerActivation(trigger, activationId, jobId, !locallySettled);
  const settled =
    locallySettled ||
    (activationId !== null && receipt.data !== undefined && receipt.data.state !== "pending");
  const waiting = activationId !== null && !settled && receipt.error === null;
  const query = useTriggerAttempts(trigger, page, waiting);
  const attempts = query.data;
  const recordedAttempt = attempts?.items.some((attempt) => attempt.activation_id === activationId);
  if (activationId !== null && settledActivationId !== activationId && recordedAttempt) {
    setSettledActivationId(activationId);
  }
  return (
    <div className="flex h-full min-h-0 flex-col">
      {!locallySettled && receipt.error && (
        <ErrorState
          title={t("runsCouldNotBeRead")}
          className="m-6"
          cta={{ label: t("attemptsRetry"), onClick: () => void receipt.refetch() }}
        />
      )}
      {receipt.data?.state === "not_started" && (
        <p className="text-muted-foreground p-6 text-sm">{t("fireNotStarted")}</p>
      )}
      {query.error ? (
        <ErrorState
          title={t("attemptsError")}
          className="m-6"
          cta={{ label: t("attemptsRetry"), onClick: () => void query.refetch() }}
        />
      ) : attempts && attempts.total > 0 ? (
        <AttemptHistory attempts={attempts} page={page} onPage={setPage} locale={locale} />
      ) : null}
      <FilteredEventDiagnostic trigger={trigger} />
      <div className="min-h-0 flex-1">
        <RunHistory
          trigger={trigger}
          activationId={settled ? null : activationId}
          onSettled={setSettledActivationId}
          polling={waiting}
        />
      </div>
    </div>
  );
}

function AttemptHistory({
  attempts,
  page,
  onPage,
  locale,
}: {
  attempts: TriggerAttemptList;
  page: number;
  onPage: (page: number) => void;
  locale: string;
}) {
  const t = useTranslations("triggers");
  return (
    <section className="border-border max-h-64 shrink-0 overflow-y-auto border-b px-6 py-3">
      <h3 className="text-sm font-medium">{t("attemptsTitle")}</h3>
      <p className="text-muted-foreground mt-1 text-xs">{t("attemptsHint")}</p>
      <ul className="mt-2 space-y-3" aria-live="polite" aria-relevant="additions">
        {attempts.items.map((attempt) => (
          <li key={attempt.id} className="flex items-start gap-2 text-sm">
            <X className="text-destructive mt-0.5 size-4 shrink-0" aria-hidden />
            <div className="min-w-0">
              <p>
                {t(`attemptStatus.${attempt.status}`)} ·{" "}
                <time dateTime={attempt.occurred_at}>
                  {new Date(attempt.occurred_at).toLocaleString(locale, {
                    dateStyle: "medium",
                    timeStyle: "short",
                  })}
                </time>
              </p>
              <p className="text-muted-foreground text-xs">{t(`attemptStage.${attempt.stage}`)}</p>
              <p className="mt-1 text-xs break-words">{t(`attemptReason.${attempt.reason}`)}</p>
            </div>
          </li>
        ))}
      </ul>
      {attempts.total > 10 && (
        <div role="group" aria-label={t("attemptsTitle")} className="mt-2">
          <Pager
            page={page}
            pageCount={Math.ceil(attempts.total / 10)}
            matched={attempts.total}
            total={attempts.total}
            onPage={onPage}
            counted={t("attemptCount", { count: attempts.total })}
          />
        </div>
      )}
    </section>
  );
}

function RunHistory({
  trigger,
  activationId,
  onSettled,
  polling,
}: {
  trigger: Trigger;
  activationId: string | null;
  onSettled: (fire: string) => void;
  polling: boolean;
}) {
  const t = useTranslations("triggers");
  const [page, setPage] = useState(0);

  const { runs, total, isLoading, error } = useRuns(undefined, {
    triggerId: trigger.id,
    skip: page * PAGE,
    // Poll until a new history identity records the dispatched fire.
    ...(polling ? { refetchIntervalMs: POLL_WHILE_WAITING_MS } : {}),
  });
  const recorded =
    activationId !== null && runs.some((run) => run.routine_activation_id === activationId);
  useEffect(() => {
    if (recorded) onSettled(activationId);
  }, [onSettled, activationId, recorded]);

  if (isLoading) {
    return <LoadingState variant="skeleton-table" columns={1} rows={4} className="m-6" />;
  }
  if (error !== null) {
    return <ErrorState title={t("runsCouldNotBeRead")} className="m-6" />;
  }

  // A row for the fire that has been dispatched and has not recorded itself yet:
  // without it, pressing Run now on a trigger with no history answers with "not
  // run yet" for a few seconds, which is the opposite of what just happened.
  const starting = polling && activationId !== null && !recorded;

  if (runs.length === 0 && !starting) {
    return <p className="text-muted-foreground p-6 text-sm">{t("noMessagesDescription")}</p>;
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <ul className="min-h-0 flex-1 overflow-y-auto py-1">
        {starting && (
          <li className="text-muted-foreground flex items-center gap-2 px-5 py-3 text-sm">
            <Spinner className="h-4 w-4" />
            {t("fireStarting")}
          </li>
        )}
        {runs.map((run) => (
          <FireRow key={run.id} run={run} trigger={trigger} />
        ))}
      </ul>
      {total > PAGE && (
        <div className="px-5 py-3">
          <Pager
            page={page}
            pageCount={Math.ceil(total / PAGE)}
            matched={total}
            total={total}
            onPage={setPage}
            counted={t("fireCount", { count: total })}
          />
        </div>
      )}
    </div>
  );
}

const STOPPED = new Set<AgentRun["status"]>([
  "failed",
  "budget_exceeded",
  "guardrail_blocked",
  "loop_stopped",
]);

/**
 * One fire: when it ran, how it went and what it cost. The whole row is the way in:
 * to its chat, or to the run where this person has no chat to read.
 */
function FireRow({ run, trigger }: { run: AgentRun; trigger: Trigger }) {
  const me = useAuthStore((state) => state.user?.id ?? null);
  const canOpenChat =
    Boolean(trigger.project_id) ||
    run.conversation_id === trigger.conversation_id ||
    (me !== null && run.user_id === me);
  const chat = canOpenChat ? run.conversation_id : null;
  const t = useTranslations("triggers");
  const { canStop, stop } = useStopParkedRun(
    run.id,
    run.status === "awaiting_approval" || run.status === "awaiting_answer",
  );
  const locale = useLocale();
  const money = useMoney();
  // Every way a run ends without finishing its work.
  const failed = STOPPED.has(run.status);
  const Mark = failed ? X : run.status === "completed" ? Check : CircleDashed;

  return (
    <li className="flex items-center gap-2 px-2">
      <Link
        href={chat ? `${ROUTES.CHAT}?id=${chat}` : `${ROUTES.RUNS}?run=${run.id}`}
        className="group/fire hover:bg-foreground/5 focus-visible:ring-ring flex min-h-11 min-w-0 flex-1 items-center gap-3 rounded-xl px-3 py-2 text-sm transition-colors outline-none focus-visible:ring-2"
      >
        <Mark
          className={cn("size-4 shrink-0", failed ? "text-foreground" : "text-muted-foreground")}
          aria-hidden
        />
        <span className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2">
          {run.started_at !== null && (
            <time dateTime={run.started_at} className="tabular-nums">
              {new Date(run.started_at).toLocaleString(locale, {
                dateStyle: "medium",
                timeStyle: "short",
              })}
            </time>
          )}
          <span className={failed ? "text-foreground" : "text-muted-foreground"}>
            {t(`fireStatus.${run.status}`)}
          </span>
          <PartialBadge reason={run.partial_reason} status={run.status} />
        </span>
        <span className="text-muted-foreground shrink-0 text-xs tabular-nums">
          {money.format(run.cost_usd, locale)}
        </span>
        <span className="text-muted-foreground group-hover/fire:text-foreground flex shrink-0 items-center gap-1 text-xs font-medium transition-colors">
          {chat && t("openExecutionChat")}
          <ChevronRight className="size-3.5" aria-hidden />
        </span>
      </Link>
      {canStop && (
        <Button variant="outline" size="sm" disabled={stop.isPending} onClick={() => stop.mutate()}>
          {t("stopWaitingRun")}
        </Button>
      )}
    </li>
  );
}

/**
 * The runs list in a right-hand drawer, opened from a trigger row.
 *
 * Opaque, unlike the navigation sheets that share the primitive: `panel-strong`
 * is right for a panel somebody glances at over a page they still want to see,
 * and wrong for one they read - behind translucency the rows of the list
 * underneath print through the middle of it. The same argument the dialog
 * primitive already carries for a centred modal.
 */
export function TriggerRunsSheet({
  trigger,
  activationId,
  jobId = null,
  open,
  onOpenChange,
}: {
  trigger: Trigger;
  activationId: string | null;
  jobId?: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("triggers");
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="bg-background w-full sm:max-w-xl">
        <SheetHeader className="px-6">
          <SheetTitle className="text-sm">
            {trigger.name ?? trigger.agent_name ?? t("runsTitle")}
          </SheetTitle>
          <SheetClose onClick={() => onOpenChange(false)} />
        </SheetHeader>
        {open && <TriggerRunsView trigger={trigger} activationId={activationId} jobId={jobId} />}
      </SheetContent>
    </Sheet>
  );
}

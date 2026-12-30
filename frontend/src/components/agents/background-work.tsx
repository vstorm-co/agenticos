"use client";

import { useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { AlertTriangle, CalendarClock } from "lucide-react";

import { RunStatusBadge } from "@/components/agents/status-badge";
import { surfaceLabel } from "@/components/runs/surface-icon";
import { ListCard, ListCardEmpty } from "@/components/ui";
import { useRuns } from "@/hooks/use-runs";
import { useTriggers } from "@/hooks/use-triggers";
import { useWatches } from "@/hooks/use-watches";
import { ROUTES } from "@/lib/constants";
import { systemRoleLabel } from "@/lib/runs/system-role";
import { timeAgo } from "@/lib/utils";
import type { Watch } from "@/lib/watches-api";
import type { Trigger } from "@/types/triggers";
import type { AgentRun, RunStatus } from "@/types/runs";

/** How many of the latest unattended runs the card lists. */
export const RECENT_BACKGROUND_RUNS = 8;

/** Ended on something somebody may need to look at; a cancel was somebody's choice. */
const PROBLEMS: RunStatus[] = ["failed", "budget_exceeded", "guardrail_blocked", "loop_stopped"];

/** Seven days back, to the minute: one key per minute instead of one per render. */
function weekAgo(): string {
  const minute = 60_000;
  return new Date(Math.floor(Date.now() / minute) * minute - 7 * 24 * 60 * minute).toISOString();
}

export type BackgroundIssue =
  | {
      kind: "routineStopped" | "routineSetup" | "routineBudget" | "routineFailing";
      trigger: Trigger;
    }
  | { kind: "watchStopped" | "watchFailing"; watch: Watch }
  | { kind: "runsFailed"; count: number };

/**
 * What in an agent's unattended work wants a person: a routine or a watch that
 * stopped, cannot run, ran out of budget or keeps failing, and the runs that
 * ended on a problem this week.
 */
export function backgroundIssues(
  triggers: Trigger[],
  watches: Watch[],
  failedRuns: number,
): BackgroundIssue[] {
  const issues: BackgroundIssue[] = [];
  for (const trigger of triggers) {
    if (trigger.auto_stopped_at) issues.push({ kind: "routineStopped", trigger });
    else if (trigger.setup_required) issues.push({ kind: "routineSetup", trigger });
    else if (trigger.paused_for_budget) issues.push({ kind: "routineBudget", trigger });
    else if ((trigger.consecutive_failures ?? 0) > 0)
      issues.push({ kind: "routineFailing", trigger });
  }
  for (const watch of watches) {
    if (watch.auto_stopped_at || watch.stopped) issues.push({ kind: "watchStopped", watch });
    else if ((watch.consecutive_failures ?? 0) > 0) issues.push({ kind: "watchFailing", watch });
  }
  if (failedRuns > 0) issues.push({ kind: "runsFailed", count: failedRuns });
  return issues;
}

/**
 * What an agent does with nobody at the keyboard, on its page's Background tab:
 * what needs attention first, then the routines and watches (`children`, the
 * `TriggersPanel`), then its latest unattended runs.
 *
 * Every run the reader may see, not only their own: the agent's page answers
 * "what is this agent doing", where the chat sidebar answers "what is it doing
 * for me".
 */
export function BackgroundWork({
  agentId,
  canViewRuns,
  children,
}: {
  agentId: string;
  canViewRuns: boolean;
  /** The routines and watches themselves, between what needs attention and what ran. */
  children?: ReactNode;
}) {
  const t = useTranslations("agentBackground");
  const tActivity = useTranslations("pages.runs");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { triggers } = useTriggers(agentId);
  const { watches } = useWatches();
  const since = weekAgo();
  const [platformWorkShown, setPlatformWorkShown] = useState(false);
  const latest = useRef<HTMLDivElement>(null);
  const scheduled = useRuns(agentId, { enabled: canViewRuns, surface: "schedule" });
  const proactive = useRuns(agentId, {
    enabled: canViewRuns,
    surface: "proactive",
    includeBackground: platformWorkShown ? undefined : false,
  });
  const checks = useRuns(agentId, { enabled: canViewRuns, surface: "watch_check" });
  const failed = useRuns(agentId, {
    enabled: canViewRuns,
    surface: "schedule",
    statuses: PROBLEMS,
    startedFrom: since,
  });

  const mine = watches.filter((watch) => watch.agent_id === agentId);
  const issues = backgroundIssues(triggers, mine, canViewRuns ? failed.total : 0);
  const routineName = new Map(triggers.map((trigger) => [trigger.id, trigger.name]));
  const answered = !scheduled.isLoading && !proactive.isLoading && !checks.isLoading;
  const unattended = [...scheduled.runs, ...proactive.runs, ...checks.runs];
  // This surface records nothing but platform work, so it is asked for only once the
  // agent turns out to have no unattended runs of its own.
  const followUps = useRuns(agentId, {
    enabled: canViewRuns && (platformWorkShown || (answered && unattended.length === 0)),
    surface: "follow_ups",
  });
  if (platformWorkShown) unattended.push(...followUps.runs);
  const runs: AgentRun[] = [...new Map(unattended.map((run) => [run.id, run])).values()]
    .sort((a, b) => Date.parse(b.started_at ?? "") - Date.parse(a.started_at ?? ""))
    .slice(0, RECENT_BACKGROUND_RUNS);
  const loading = !answered || followUps.isLoading;
  const onlyPlatformWork = (proactive.backgroundLeftOut?.run_count ?? 0) + followUps.total > 0;

  const issueText = (issue: BackgroundIssue): string => {
    switch (issue.kind) {
      case "runsFailed":
        return t("issue.runsFailed", { count: issue.count });
      case "watchStopped":
      case "watchFailing":
        return t(`issue.${issue.kind}`, { name: issue.watch.title });
      default:
        return t(`issue.${issue.kind}`, { name: issue.trigger.name ?? t("unnamedRoutine") });
    }
  };

  const runName = (run: AgentRun): string => {
    const role = systemRoleLabel(run.system_role, tActivity);
    if (role !== null) return role;
    const routine = run.trigger_id && routineName.get(run.trigger_id);
    if (routine) return routine;
    return run.surface === "schedule" ? t("routineRun") : surfaceLabel(run.surface_name, tActivity);
  };

  return (
    <div className="space-y-4" data-agent-background data-tour="agent-background">
      {issues.length > 0 && (
        <section
          aria-labelledby="background-issues"
          className="border-warning/40 bg-warning/5 rounded-xl border p-4"
        >
          <h3 id="background-issues" className="flex items-center gap-2 text-sm font-medium">
            <AlertTriangle className="text-warning-ink size-4" aria-hidden />
            {t("issuesTitle")}
          </h3>
          <ul className="text-muted-foreground mt-2 list-disc space-y-1 pl-6 text-sm">
            {issues.map((issue, index) => (
              <li key={index}>
                {issue.kind === "runsFailed" ? (
                  <Link
                    className="underline-offset-2 hover:underline"
                    href={`${ROUTES.RUNS}?agent=${agentId}`}
                  >
                    {issueText(issue)}
                  </Link>
                ) : (
                  issueText(issue)
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      {children}
      {canViewRuns && (
        <ListCard
          ref={latest}
          tabIndex={-1}
          title={t("recentTitle")}
          counted={loading ? null : undefined}
          empty={!loading && runs.length === 0}
        >
          {!loading && runs.length === 0 ? (
            onlyPlatformWork ? (
              <ListCardEmpty
                icon={CalendarClock}
                title={tActivity("onlyPlatformWork")}
                description={t("recentEmptyHint")}
                cta={{
                  label: tActivity("showPlatformWork"),
                  onClick: () => {
                    setPlatformWorkShown(true);
                    // The rows replace this button, so focus moves to the card that holds them.
                    latest.current?.focus();
                  },
                }}
              />
            ) : (
              <ListCardEmpty
                icon={CalendarClock}
                title={t("recentEmpty")}
                description={t("recentEmptyHint")}
              />
            )
          ) : (
            <ul className="divide-y">
              {runs.map((run) => (
                <li key={run.id}>
                  <Link
                    href={`${ROUTES.RUNS}?run=${run.id}`}
                    className="hover:bg-muted/60 flex items-center gap-3 px-4 py-2.5 text-sm"
                    data-background-run={run.id}
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block truncate">{runName(run)}</span>
                      {(run.found_nothing || run.preview) && (
                        <span className="text-muted-foreground block truncate text-xs">
                          {run.found_nothing ? tActivity("nothingNew") : run.preview}
                        </span>
                      )}
                    </span>
                    <RunStatusBadge status={run.status} />
                    {run.started_at && (
                      <span className="text-muted-foreground shrink-0 text-xs tabular-nums">
                        {timeAgo(run.started_at, tTime, locale)}
                      </span>
                    )}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </ListCard>
      )}
    </div>
  );
}

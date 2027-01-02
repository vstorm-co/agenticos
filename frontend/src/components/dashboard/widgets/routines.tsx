"use client";

import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { StatusList, type StatusRow, type StatusTone } from "../primitives/status-list";
import { WidgetFrame } from "../widget-frame";

import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { AgentFace } from "../agent-face";
import { ROUTES } from "@/lib/constants";
import type { DashboardWidgetProps } from "./types";
import { usePermissions, useRuns } from "@/hooks";
import { useOrgTriggers } from "@/hooks/use-org-triggers";
import { useRoutinesReadiness } from "@/hooks/use-routine-readiness";
import type { RoutineBlocker } from "@/lib/routine-readiness-api";
import { isProblem } from "@/lib/runs/filter-params";
import { cadenceText } from "@/lib/trigger-format";
import { Perm } from "@/types/permissions";
import type { Translate } from "@/lib/agent-step-captions";
import type { AgentRun } from "@/types/runs";
import type { Trigger } from "@/types/triggers";

/** How many routines the card lists before it defers to the page. */
const SHOWN = 4;

/**
 * What runs with nobody at the keyboard, and how the last one went.
 *
 * The seam #594 asks for: triggers and the arrangeable dashboard were built on
 * branches that could not see each other, so the one addable card that would
 * surface `/routines` did not exist and an organization's unattended work was
 * visible only to whoever went looking for it.
 *
 * **Two reads, joined here, and no new endpoint.** The org-wide `GET /triggers`
 * carries the definitions - cadence, whether it is paused, when it fires next,
 * and the id of the run its last fire started. What that run *did* is the run's
 * own row, so the recent unattended runs are read once and joined on
 * `last_run_id`. A per-row fetch would be one request per card row.
 *
 * The runs half is conditional on `runs:view`, which the triggers half does not
 * need (`GET /triggers` asks for `agents:view`). So a reader who may see agents
 * but not runs gets the routines and their next fire, rather than a card that
 * 403s on a permission it never needed - and the widget's own gate is the
 * permission its *primary* data demands.
 *
 * Whether the next activation would run at all is a third read, the routine list's
 * own readiness check, for the live routines only - a paused one already says so.
 * A routine that will not run sorts first and says why in its pill, because it is
 * the row a glance at this card is for.
 *
 * A schedule and an event trigger are told apart by `trigger_type`, never by the
 * run's surface: an event-fired run is stamped `SCHEDULE` too, so a
 * surface-based split would put both families in one bucket.
 */
export function RoutinesWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.routines");
  // The cadence sentence belongs to the triggers namespace, where the trigger
  // row and the chat's own summary read it from - one wording for "every 15
  // minutes" across the product rather than a second copy under this card.
  const tt = useTranslations("triggers");
  const locale = useLocale();
  const money = useMoney();
  const { can } = usePermissions();
  const mayReadRuns = can(Perm.runsView);
  const { triggers, isLoading, isError, refetch } = useOrgTriggers();
  const { runs } = useRuns(undefined, { surface: "schedule", enabled: mayReadRuns });
  const readiness = useRoutinesReadiness(triggers.filter((trigger) => trigger.is_active));
  const reasons = (trigger: Trigger) => (trigger.is_active ? readiness(trigger) : []);
  useNextFireTick(triggers);

  if (isLoading) {
    return (
      <WidgetFrame title={title} seeAll={seeAll} options={options}>
        <WidgetSkeleton />
      </WidgetFrame>
    );
  }

  const lastRun = new Map(runs.map((run) => [run.id, run]));
  // Blocked first, paused last, between them the ones that fire soonest: a card of
  // six rows should hold what needs a person and what is about to happen, and a
  // paused routine is neither. An event trigger has no next fire at all, so it
  // sorts after the schedules and before the paused - it is live, it is simply
  // not on a clock.
  const rows = [...triggers]
    .sort(
      (left, right) =>
        rank(left, reasons(left)) - rank(right, reasons(right)) || due(left) - due(right),
    )
    .slice(0, SHOWN)
    .map((trigger) =>
      row(trigger, reasons(trigger), lastRun.get(trigger.last_run_id ?? ""), t, tt, locale, (usd) =>
        money.format(usd, locale),
      ),
    );

  return (
    <WidgetFrame title={title} seeAll={seeAll} seeAllLabel={t("all")} options={options}>
      {isError ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : rows.length === 0 ? (
        <WidgetEmpty widget="routines" />
      ) : (
        <StatusList next="routines" rows={rows} />
      )}
    </WidgetFrame>
  );
}

/** Blocked, live, an event trigger, then paused - see the sort above. */
function rank(trigger: Trigger, reasons: RoutineBlocker[]): number {
  if (!trigger.is_active) return 2;
  if (reasons.some((reason) => reason.severity === "blocked")) return -1;
  return trigger.next_fire_at === null ? 1 : 0;
}

function due(trigger: Trigger): number {
  return trigger.next_fire_at === null ? 0 : new Date(trigger.next_fire_at).getTime();
}

/**
 * One routine as a status row.
 *
 * The pill is the *outcome*, because that is the question a glance asks: a
 * routine that has been failing every hour for a day looks exactly like a
 * healthy one if the card only says when it next fires. When it next fires and
 * what the last run cost go in the subtitle beside the cadence, where they are
 * legible without competing.
 */
function row(
  trigger: Trigger,
  reasons: RoutineBlocker[],
  run: AgentRun | undefined,
  t: Translate,
  tt: Translate,
  locale: string,
  cost: (usd: string) => string,
): StatusRow {
  const [pill, tone] = verdict(trigger, reasons, run, t, tt);
  return {
    id: trigger.id,
    label: trigger.name ?? trigger.agent_name ?? t("unnamed"),
    sub: [
      cadenceText(trigger, tt),
      nextFireText(trigger, t, locale),
      run ? t("cost", { cost: cost(run.cost_usd) }) : null,
    ]
      .filter((part) => part !== null)
      .join(" · "),
    icon: <AgentFace agentId={trigger.agent_id} className="size-8" />,
    href: `${ROUTES.ROUTINES}?routine=${trigger.id}`,
    pill,
    tone,
  };
}

/** The upcoming fire of a live schedule, in ms - null when there is none, or
 * when the instant has passed: a `next_fire_at` in the past is a fire the
 * heartbeat has yet to claim, and "next" about it would assert a future that
 * already failed to happen, loudest exactly when the worker is down. */
function upcomingFireMs(trigger: Trigger): number | null {
  if (
    !trigger.is_active ||
    trigger.next_fire_at === null ||
    (trigger.waiting_device_count ?? 0) > 0
  )
    return null;
  const at = new Date(trigger.next_fire_at).getTime();
  return at >= Date.now() ? at : null;
}

/**
 * "next Aug 22, 09:00 (Europe/Warsaw)" for a live schedule whose next fire is still ahead.
 *
 * In the schedule's own zone, because the cadence beside it is ("Daily at 09:00
 * (Europe/Warsaw)") - an instant in the viewer's zone next to a cadence in another
 * reads as a contradiction hours wide. The
 * year appears only when the fire is outside the current one: a 999-day
 * interval can put it years out, where "Feb 29" alone names the wrong February.
 */
function nextFireText(trigger: Trigger, t: Translate, locale: string): string | null {
  const upcoming = upcomingFireMs(trigger);
  if (upcoming === null) return null;
  const at = new Date(upcoming);
  const zone = trigger.time_zone ?? "UTC";
  const shown = at.toLocaleString(locale, {
    timeZone: zone,
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    ...(at.getUTCFullYear() === new Date().getUTCFullYear() ? {} : { year: "numeric" as const }),
  });
  return t("nextFire", { at: shown, zone });
}

/** setTimeout's ceiling; a longer delay wraps and fires at once. */
const MAX_DELAY_MS = 2 ** 31 - 1;

/**
 * Re-render when the soonest upcoming fire comes due, so a card left on screen
 * drops its "next" caption the moment it stops being true. The data stays as
 * fresh as the query; only the clock half of the caption is ours to keep
 * honest. A fire further out than setTimeout's ceiling just re-arms early.
 */
function useNextFireTick(triggers: Trigger[]): void {
  const [, setTick] = useState(0);
  const soonest = triggers.reduce<number | null>((min, trigger) => {
    const upcoming = upcomingFireMs(trigger);
    if (upcoming === null) return min;
    return min === null ? upcoming : Math.min(min, upcoming);
  }, null);
  useEffect(() => {
    if (soonest === null) return;
    const delay = Math.min(Math.max(soonest - Date.now(), 0) + 1_000, MAX_DELAY_MS);
    const timer = setTimeout(() => setTick((tick) => tick + 1), delay);
    return () => clearTimeout(timer);
  }, [soonest]);
}

/**
 * Why it will not run outranks how it last went; a run that will stop for a person
 * is said only when the last outcome is no worse news.
 */
function verdict(
  trigger: Trigger,
  reasons: RoutineBlocker[],
  run: AgentRun | undefined,
  t: Translate,
  tt: Translate,
): [string, StatusTone] {
  const blocked = reasons.find((reason) => reason.severity === "blocked");
  if (blocked) return [t(`reason.${blocked.code}`), "err"];
  const [pill, tone] = outcome(trigger, run, t, tt);
  const attention = reasons.find((reason) => reason.severity === "attention");
  if (attention && (tone === "ok" || tone === "neutral"))
    return [t(`reason.${attention.code}`), "warn"];
  const unknown = reasons.find((reason) => reason.code === "readiness_unavailable");
  if (unknown && (tone === "ok" || tone === "neutral"))
    return [tt(`blockers.${unknown.code}`), "neutral"];
  return [pill, tone];
}

function outcome(
  trigger: Trigger,
  run: AgentRun | undefined,
  t: Translate,
  tt: Translate,
): [string, StatusTone] {
  if (!trigger.is_active) return [t("paused"), "neutral"];
  if ((trigger.waiting_device_count ?? 0) > 0)
    return [tt("local.waitingDevice", { count: trigger.waiting_device_count ?? 0 }), "warn"];
  if (trigger.last_fired_at === null) return [t("neverRun"), "neutral"];
  // Fired, but the run it started is not in the page of recent ones - it is older
  // than the page reaches, or this reader may not read runs at all. Saying
  // "succeeded" would be a guess and saying "failed" a worse one.
  if (run === undefined) return [t("fired"), "neutral"];
  if (isProblem(run.status)) return [t(`status.${run.status}`), "err"];
  if (run.down_rated) return [t("ratedDown"), "warn"];
  // Completed is the run's status, not a verdict on its answer: one that wrapped up
  // short is something to look at, not "ok".
  if (run.status === "completed" && run.partial_reason != null) return [t("partial"), "warn"];
  if (run.status === "completed") return [t("succeeded"), "ok"];
  return [t(`status.${run.status}`), "neutral"];
}

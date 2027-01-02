"use client";

import { useState } from "react";
import { useFormatter, useLocale, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useMoney } from "@/components/providers/currency-provider";
import {
  RoutineAccessDialog,
  type RoutineAccessTab,
} from "@/components/triggers/routine-access-dialog";
import { RoutineBlockers } from "@/components/triggers/routine-blockers";
import { TriggerFormDialog } from "@/components/triggers/trigger-form-dialog";
import { TriggerMark } from "@/components/triggers/trigger-row";
import { TriggerRunsSheet } from "@/components/triggers/trigger-runs-view";
import { TriggerSummary } from "@/components/triggers/trigger-summary";
import { Badge, Button, Switch } from "@/components/ui";
import { useAgent } from "@/hooks/use-agents";
import { useTriggers } from "@/hooks/use-triggers";
import { nextFires, type NextFire } from "@/lib/next-fires";
import { stopsRunNow, type RoutineBlocker } from "@/lib/routine-readiness-api";
import { scheduleSummary, WEEKDAYS } from "@/lib/trigger-format";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import type { Trigger } from "@/types/triggers";
import { ResultCard, ResultFooter, ResultHeader, ResultRow, ResultRows } from "./result-card";

/**
 * A routine the turn made or changed: when it runs, who runs it and where the
 * answer goes, with the switch that turns it off.
 *
 * The rules are the routine row's: only the person it acts as resumes it or
 * reviews its access, and a routine waiting for setup opens that review instead.
 */
export function RoutineCard({
  trigger,
  blockers,
}: {
  trigger: Trigger;
  blockers: RoutineBlocker[];
}) {
  const t = useTranslations("chat.resultCards");
  const words = useTranslations("triggers");
  const locale = useLocale();
  const money = useMoney();
  const me = useAuthStore((state) => state.user);
  const { setActive, runNow } = useTriggers(trigger.agent_id);
  // An agent's own routine list leaves the agent out; every other one names it.
  const { agent } = useAgent(trigger.agent_name ? null : trigger.agent_id);
  const agentName = trigger.agent_name ?? agent?.name;
  const [reviewing, setReviewing] = useState<RoutineAccessTab | null>(null);
  const [editing, setEditing] = useState(false);
  const [viewing, setViewing] = useState(false);
  const [fired, setFired] = useState<{ activationId: string | null; jobId: string | null }>({
    activationId: null,
    jobId: null,
  });
  const isOwner = me?.id === trigger.created_by_user_id && !me?.impersonation;
  const mayResume = !trigger.runs_as_creator || isOwner;
  const runDisabled = !trigger.is_active || blockers.some(stopsRunNow) || runNow.isPending;
  const name = trigger.name ?? trigger.agent_name ?? t("routine.untitled");
  const fires = trigger.is_active && !trigger.paused_for_budget ? nextFires(trigger, 7) : [];
  // Days of the week say it all only for a routine that repeats by them.
  const kind = scheduleSummary(trigger).kind;
  const week = fires.length > 0 && (kind === "cronDaily" || kind === "cronWeekly");

  function toggle(on: boolean) {
    if (on && trigger.setup_required) setReviewing("tools");
    else setActive.mutate({ triggerId: trigger.id, isActive: on });
  }

  function openRuns() {
    setFired({ activationId: null, jobId: null });
    setViewing(true);
  }

  return (
    <ResultCard label={name}>
      <ResultHeader
        mark={
          <span className="bg-muted text-foreground/70 grid size-9 shrink-0 place-items-center rounded-lg">
            <TriggerMark trigger={trigger} className="size-4.5" />
          </span>
        }
        title={name}
        subtitle={<TriggerSummary trigger={trigger} />}
        action={
          trigger.can_manage && (trigger.is_active || mayResume) ? (
            <Switch
              checked={trigger.is_active}
              disabled={setActive.isPending}
              aria-label={t("routine.active", { name })}
              onCheckedChange={toggle}
            />
          ) : (
            <Badge variant={trigger.is_active ? "success" : "secondary"}>
              {trigger.is_active ? t("routine.on") : words("paused")}
            </Badge>
          )
        }
      />
      {week ? (
        <RoutineWeek fires={fires} />
      ) : (
        fires.length > 0 && (
          <ol className="grid grid-cols-3 gap-2 px-4 pb-4">
            {fires.slice(0, 3).map((fire, index) => (
              <Fire key={index} fire={fire} next={index === 0} />
            ))}
          </ol>
        )
      )}
      {trigger.prompt && (
        <p className="text-muted-foreground line-clamp-2 px-4 pb-4 text-sm">{trigger.prompt}</p>
      )}
      {blockers.length > 0 && (
        <div className="px-4 pb-4">
          <RoutineBlockers
            blockers={blockers}
            paused={!trigger.is_active}
            canReview={isOwner}
            onReview={setReviewing}
            onOpenRuns={openRuns}
          />
        </div>
      )}
      <ResultRows>
        {agentName && (
          <ResultRow>
            <span className="text-muted-foreground flex-1">{t("routine.agent")}</span>
            <AgentAvatar
              agentId={trigger.agent_id}
              slug={trigger.agent_slug ?? agent?.slug ?? agentName}
              hasAvatar={trigger.agent_has_avatar ?? agent?.has_avatar}
              colorSlot={trigger.agent_avatar_color ?? agent?.avatar_color}
              size="sm"
              className="size-6"
            />
            <span className="min-w-0 truncate font-medium">{agentName}</span>
          </ResultRow>
        )}
        <ResultRow>
          <span className="text-muted-foreground flex-1">{t("routine.answer")}</span>
          <span className="min-w-0 truncate font-medium">
            {t(`routine.answerTo.${trigger.answer_to ?? "run_log"}`)}
          </span>
        </ResultRow>
        {trigger.monthly_budget_usd != null && (
          <ResultRow>
            <span className="text-muted-foreground flex-1">{t("routine.spent")}</span>
            <span className="font-medium tabular-nums">
              {t("routine.spentOf", {
                spent: money.cost(trigger.spent_this_month ?? 0, locale),
                limit: money.cost(trigger.monthly_budget_usd, locale),
              })}
            </span>
          </ResultRow>
        )}
      </ResultRows>
      <ResultFooter>
        {trigger.can_manage && (
          <>
            <Button
              size="sm"
              disabled={runDisabled}
              onClick={() =>
                runNow.mutate(trigger.id, {
                  onSuccess: (pending) => {
                    setFired({ activationId: pending.activation_id, jobId: pending.job_id });
                    setViewing(true);
                  },
                })
              }
            >
              {words("runNow")}
            </Button>
            <Button size="sm" variant="secondary" onClick={() => setEditing(true)}>
              {t("routine.change")}
            </Button>
          </>
        )}
        <Button size="sm" variant="ghost" className="ml-auto" onClick={openRuns}>
          {t("routine.runs")}
        </Button>
      </ResultFooter>
      {reviewing && (
        <RoutineAccessDialog
          trigger={trigger}
          initialTab={reviewing}
          onClose={() => setReviewing(null)}
          onSaved={
            trigger.setup_required
              ? async () => {
                  await setActive.mutateAsync({ triggerId: trigger.id, isActive: true });
                }
              : undefined
          }
        />
      )}
      {editing && (
        <TriggerFormDialog
          agentId={trigger.agent_id}
          open
          trigger={trigger}
          onOpenChange={(open) => !open && setEditing(false)}
        />
      )}
      <TriggerRunsSheet
        trigger={trigger}
        activationId={fired.activationId}
        jobId={fired.jobId}
        open={viewing}
        onOpenChange={setViewing}
      />
    </ResultCard>
  );
}

/** The week as seven dots, the days it runs filled in, under when it runs next. */
function RoutineWeek({ fires }: { fires: NextFire[] }) {
  const t = useTranslations("chat.resultCards");
  const locale = useLocale();
  const format = useFormatter();
  const days = fires.flatMap((fire) => (fire.kind === "day" ? [fire] : []));
  const next = days[0];
  if (!next) return null;
  const on = new Set(days.map(({ day }) => day.getUTCDay()));
  const now = new Date();
  const ahead = Math.round(
    (next.day.getTime() - Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())) / 86_400_000,
  );
  const when =
    ahead === 0 || ahead === 1
      ? new Intl.RelativeTimeFormat(locale, { numeric: "auto" }).format(ahead, "day")
      : format.dateTime(next.day, { weekday: "long", timeZone: "UTC" });
  // 4 January 1970 was a Sunday, cron's day 0.
  const name = (value: number, weekday: "short" | "long") =>
    format.dateTime(new Date(Date.UTC(1970, 0, 4 + value)), { weekday, timeZone: "UTC" });
  return (
    <div className="px-4 pb-4">
      <p className="text-sm font-medium">{t("routine.nextWhen", { when, time: next.time })}</p>
      <ol className="mt-3 flex max-w-sm justify-between gap-1">
        {WEEKDAYS.map(({ value }) => (
          <li
            key={value}
            data-week-dot
            aria-label={on.has(value) ? name(value, "long") : undefined}
            aria-hidden={!on.has(value) || undefined}
            className={cn(
              "grid size-10 place-items-center rounded-full text-xs",
              on.has(value)
                ? "bg-foreground text-background font-medium"
                : "bg-muted text-muted-foreground",
            )}
          >
            {name(value, "short")}
          </li>
        ))}
      </ol>
    </div>
  );
}

function Fire({ fire, next }: { fire: NextFire; next: boolean }) {
  const t = useTranslations("chat.resultCards");
  const format = useFormatter();
  const day =
    fire.kind === "day"
      ? format.dateTime(fire.day, {
          weekday: "short",
          day: "numeric",
          month: "short",
          timeZone: "UTC",
        })
      : format.dateTime(fire.at, { weekday: "short", day: "numeric", month: "short" });
  const time = fire.kind === "day" ? fire.time : format.dateTime(fire.at, { timeStyle: "short" });
  return (
    <li
      className={cn(
        "min-w-0 rounded-xl px-3 py-3",
        next ? "bg-foreground text-background" : "bg-muted/50",
      )}
    >
      <p className="truncate text-sm font-medium">{day}</p>
      <p className={cn("mt-0.5 truncate text-xs", !next && "text-muted-foreground")}>
        {next ? t("routine.next", { time }) : time}
      </p>
    </li>
  );
}

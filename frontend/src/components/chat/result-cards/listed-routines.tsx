"use client";

import { useState } from "react";
import Link from "next/link";
import { CalendarClock } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { TriggerFormDialog } from "@/components/triggers/trigger-form-dialog";
import { TriggerSummary } from "@/components/triggers/trigger-summary";
import { Button, Switch } from "@/components/ui";
import { useOrgTriggers } from "@/hooks/use-org-triggers";
import { usePermissions } from "@/hooks/use-permissions";
import { useRoutinesReadiness } from "@/hooks/use-routine-readiness";
import { useRuns } from "@/hooks/use-runs";
import { useTriggers } from "@/hooks/use-triggers";
import { ROUTES } from "@/lib/constants";
import { namedAt, namedIn, type Listing } from "@/lib/listed-results";
import type { RoutineBlocker } from "@/lib/routine-readiness-api";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import { Perm } from "@/types/permissions";
import type { AgentRun, RunStatus } from "@/types/runs";
import type { Trigger } from "@/types/triggers";
import {
  ResultCard,
  ResultFooter,
  ResultHeader,
  ResultMark,
  ResultRow,
  ResultRows,
} from "./result-card";

/** Ended without the answer it was started for. */
const FAILED: ReadonlySet<RunStatus> = new Set(["failed", "budget_exceeded", "loop_stopped"]);

/** More than this is the Routines page. */
const SHOWN = 6;

/** The routines an answer names: when each runs, how it last went, and its switch. */
export function ListedRoutines({ listing, answer }: { listing: Listing; answer: string }) {
  const t = useTranslations("chat.resultCards");
  const { can } = usePermissions();
  const { triggers } = useOrgTriggers();
  const { runs } = useRuns(undefined, { surface: "schedule", enabled: can(Perm.runsView) });
  const listed = triggers.filter((trigger) => listing.names.has(trigger.id));
  const nameOf = (trigger: Trigger) => trigger.name ?? trigger.agent_name ?? "";
  const named = listed
    .filter((trigger) => namedIn(answer, nameOf(trigger)))
    .sort((a, b) => namedAt(answer, nameOf(a)) - namedAt(answer, nameOf(b)));
  // An answer that counts them without naming any is about all of them.
  const about = named.length > 0 ? named : listed.length <= SHOWN ? listed : [];
  const shown = about.slice(0, SHOWN);
  const readiness = useRoutinesReadiness(shown.filter((trigger) => trigger.is_active));
  if (shown.length === 0) return null;
  const on = shown.filter((trigger) => trigger.is_active).length;
  const lastRun = new Map(runs.map((run) => [run.id, run]));
  return (
    <ResultCard label={t("routines.title")}>
      <ResultHeader
        mark={<ResultMark icon={CalendarClock} />}
        title={t("routines.title")}
        subtitle={t("routines.count", { on, off: shown.length - on })}
      />
      <ResultRows>
        {shown.map((trigger) => (
          <RoutineLine
            key={trigger.id}
            trigger={trigger}
            blockers={trigger.is_active ? readiness(trigger) : []}
            run={lastRun.get(trigger.last_run_id ?? "")}
          />
        ))}
      </ResultRows>
      {listing.total > shown.length && (
        <ResultFooter>
          <span className="text-muted-foreground text-[13px]">
            {t("routines.of", { shown: shown.length, total: listing.total })}
          </span>
          <Button asChild size="sm" variant="ghost" className="ml-auto">
            <Link href={ROUTES.ROUTINES}>{t("routines.all")}</Link>
          </Button>
        </ResultFooter>
      )}
    </ResultCard>
  );
}

function RoutineLine({
  trigger,
  blockers,
  run,
}: {
  trigger: Trigger;
  blockers: RoutineBlocker[];
  run: AgentRun | undefined;
}) {
  const t = useTranslations("chat.resultCards");
  const why = useTranslations("triggers.blockers");
  const format = useFormatter();
  const me = useAuthStore((state) => state.user);
  const { setActive } = useTriggers(trigger.agent_id);
  const [editing, setEditing] = useState(false);
  const name = trigger.name ?? trigger.agent_name ?? t("routine.untitled");
  // The routine row's rule: only the person it acts as turns it back on, and one
  // still waiting for its setup is finished on the Routines page.
  const isOwner = me?.id === trigger.created_by_user_id && !me?.impersonation;
  const mayTurn =
    trigger.can_manage &&
    (trigger.is_active || ((!trigger.runs_as_creator || isOwner) && !trigger.setup_required));
  const blocked = blockers.find((blocker) => blocker.severity === "blocked");
  const day = (at: string) => format.dateTime(new Date(at), { day: "numeric", month: "short" });
  const ended = run?.ended_at ?? run?.started_at ?? null;
  const failed = run !== undefined && FAILED.has(run.status);
  const outcome =
    !ended || (!failed && run?.status !== "completed")
      ? null
      : t(failed ? "routines.failed" : "routines.succeeded", { when: day(ended) });
  return (
    <ResultRow>
      <AgentAvatar
        agentId={trigger.agent_id}
        slug={trigger.agent_slug ?? name}
        hasAvatar={trigger.agent_has_avatar}
        colorSlot={trigger.agent_avatar_color}
        size="sm"
      />
      <span className={cn("min-w-0 flex-1", !trigger.is_active && "opacity-60")}>
        <span className="block truncate font-medium">{name}</span>
        <span className="text-muted-foreground block text-[13px]">
          <TriggerSummary trigger={trigger} />
          {trigger.is_active && !blocked && trigger.next_fire_at && (
            <>, {t("routines.next", { when: day(trigger.next_fire_at) })}</>
          )}
        </span>
        {(blocked || outcome) && (
          <span
            className={cn(
              "block text-[13px]",
              blocked || failed ? "text-destructive-ink" : "text-muted-foreground",
            )}
          >
            {blocked ? why(blocked.code, { count: blocked.count ?? 0, held: "yes" }) : outcome}
          </span>
        )}
      </span>
      {blocked?.code === "budget_exhausted" && trigger.can_manage && (
        <Button size="sm" variant="secondary" onClick={() => setEditing(true)}>
          {t("routines.raiseBudget")}
        </Button>
      )}
      <Switch
        checked={trigger.is_active}
        disabled={!mayTurn || setActive.isPending}
        aria-label={t("routine.active", { name })}
        onCheckedChange={(isActive) => setActive.mutate({ triggerId: trigger.id, isActive })}
      />
      {editing && (
        <TriggerFormDialog
          agentId={trigger.agent_id}
          open
          trigger={trigger}
          onOpenChange={(open) => !open && setEditing(false)}
        />
      )}
    </ResultRow>
  );
}

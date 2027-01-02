"use client";

import { UndoRow } from "@/components/ui/undo-row";
import { useRemovalStore } from "@/stores/removal-store";
import { useId, useState } from "react";
import { CalendarClock, Pencil, ShieldCheck, Trash2, Zap } from "lucide-react";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { BrandIcon, isBrandName } from "@/components/icons/brand-icon";
import { EventSourceMark } from "@/components/triggers/event-source-mark";
import { RoutineAutoPause } from "@/components/triggers/failure-policy-field";
import { TriggerFormDialog } from "@/components/triggers/trigger-form-dialog";
import type { OpenedRuns } from "@/components/triggers/routine-panel";
import { TriggerRunsSheet } from "@/components/triggers/trigger-runs-view";
import { TriggerSummary } from "@/components/triggers/trigger-summary";
import { ActionTooltip, Badge, Button, Switch, TooltipProvider } from "@/components/ui";
import {
  RoutineAccessDialog,
  type RoutineAccessTab,
} from "@/components/triggers/routine-access-dialog";
import { RecentDots } from "@/components/triggers/recent-dots";
import { RoutineBlockers } from "@/components/triggers/routine-blockers";
import { useAuthStore } from "@/stores";
import { useRoutineOwner } from "@/hooks/use-routine-owner";
import { useTriggers } from "@/hooks/use-triggers";
import { listedBlockers, stopsRunNow, type RoutineBlocker } from "@/lib/routine-readiness-api";
import { cn } from "@/lib/utils";
import type { Trigger } from "@/types/triggers";

/**
 * The mark every row leads with, so a mixed list stays aligned: a schedule gets
 * the clock, and an event trigger its provenance - a portal keeps its own brand
 * (Slack, Notion, whichever the preset is for), a raw trigger draws its event
 * source's mark from the shared lookup, so the row and the "Fires on" picker
 * never disagree.
 */
export function TriggerMark({ trigger, className }: { trigger: Trigger; className?: string }) {
  if (trigger.trigger_type !== "event") {
    return <CalendarClock aria-hidden className={className} />;
  }
  if (trigger.portal_key && isBrandName(trigger.portal_key)) {
    return <BrandIcon name={trigger.portal_key} aria-hidden className={className} />;
  }
  if (trigger.event_source) {
    return <EventSourceMark source={trigger.event_source} className={className} />;
  }
  return <Zap aria-hidden className={className} />;
}

interface TriggerRowProps {
  trigger: Trigger;
  /**
   * Whether to name the agent this trigger belongs to. The org-wide surfaces show
   * a trigger away from its agent's page and need to name it; the agent's own
   * panel does not, because the agent is the page.
   */
  showAgent?: boolean;
  /**
   * Why its next activation would not run, from the list's one readiness read
   * (`useRoutinesReadiness`). Without it, only what the listing itself proves.
   */
  blockers?: RoutineBlocker[];
  /** Shows the runs in the list's own panel; without it the row opens a drawer. */
  onOpenRuns?: (opened: OpenedRuns) => void;
  className?: string;
}

/**
 * One trigger, with its actions, wherever a list of them is shown.
 *
 * Its own `useTriggers` keyed on the trigger's agent, so a list spanning many
 * agents can act on each row - a single hook would only reach one agent's writes.
 * The row is the shared shape behind the Activity tab and the sidebar section, so
 * a pause looks and behaves the same in both.
 *
 * The controls gate on the row's own `can_manage`, resolved per trigger by the
 * server, so a Viewer holding an explicit run grant on one agent manages that
 * agent's triggers here without a role-level check hiding them first.
 */
export function TriggerRow({
  trigger,
  showAgent = false,
  blockers: read,
  onOpenRuns,
  className,
}: TriggerRowProps) {
  const t = useTranslations("triggers");
  const owner = useRoutineOwner()(trigger);
  const me = useAuthStore((state) => state.user?.id);
  const [reviewing, setReviewing] = useState<RoutineAccessTab | null>(null);
  const { setActive, runNow, remove } = useTriggers(trigger.agent_id);
  const impersonating = useAuthStore((state) => Boolean(state.user?.impersonation));
  // Only its creator resumes a routine that acts as them - not an administrator acting as
  // the creator; anyone who manages it may pause it.
  const actsForSomeoneElse =
    trigger.runs_as_creator && (me !== trigger.created_by_user_id || impersonating);
  const [editing, setEditing] = useState(false);
  const undoable = useRemovalStore((state) => state.remove);
  const [viewing, setViewing] = useState(false);
  const marksId = useId();
  const dim = !trigger.is_active && "opacity-60 grayscale";
  const blockers = read ?? listedBlockers(trigger);
  const blocked = blockers.some((blocker) => blocker.severity === "blocked");
  const attention = blockers.some((blocker) => blocker.severity === "attention");
  const unknown = blockers.some((blocker) => blocker.severity === "unknown");
  const isOwner = me != null && me === trigger.created_by_user_id && !impersonating;
  // A parked previous run holds the schedule, not a manual run, so Run now stays.
  const runDisabled =
    !trigger.is_active ||
    blockers.some(stopsRunNow) ||
    runNow.isPending ||
    (trigger.waiting_device_count ?? 0) > 0;
  // Compare history identities rather than clocks from the browser and worker.
  const [activationId, setActivationId] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);

  function openRuns() {
    if (onOpenRuns) return onOpenRuns({ activationId: null, jobId: null });
    setActivationId(null);
    setJobId(null);
    setViewing(true);
  }

  function fireAndWatch() {
    runNow.mutate(trigger.id, {
      onSuccess: (pending) => {
        if (onOpenRuns)
          return onOpenRuns({ activationId: pending.activation_id, jobId: pending.job_id });
        setActivationId(pending.activation_id);
        setJobId(pending.job_id);
        setViewing(true);
      },
    });
  }

  return (
    // A chat result can be narrow on a wide screen: size the card by its own container.
    // A row of a list, not a box: paused reads as greyed out, and an active routine
    // that will not run, or will stop on a person, says so on a line of its own.
    <UndoRow
      removalKey={`routine:${trigger.id}`}
      name={trigger.name ?? trigger.agent_name ?? t("runsTitle")}
    >
      <article
        data-state={
          !trigger.is_active
            ? "paused"
            : blocked
              ? "blocked"
              : attention
                ? "attention"
                : unknown
                  ? "unknown"
                  : "ready"
        }
        className={cn(
          "group @container/routine flex w-full min-w-0 flex-wrap items-center gap-x-3 gap-y-2",
          className,
        )}
      >
        <button
          type="button"
          onClick={openRuns}
          aria-label={t("viewRuns")}
          aria-describedby={marksId}
          className="flex w-full min-w-0 flex-1 basis-full items-center gap-3 rounded-lg text-left @min-[25rem]/routine:basis-0"
        >
          {/* The kind of routine in a tile, with the agent that runs it tucked into
            its corner - one mark to scan down the list rather than two loose icons. */}
          <span
            className={cn(
              "bg-muted relative flex h-10 w-10 shrink-0 items-center justify-center rounded-lg",
              dim,
            )}
          >
            <TriggerMark trigger={trigger} className="text-muted-foreground h-5 w-5" />
            {showAgent && trigger.agent_name && (
              <AgentAvatar
                agentId={trigger.agent_id}
                slug={trigger.agent_slug ?? ""}
                hasAvatar={trigger.agent_has_avatar ?? false}
                colorSlot={trigger.agent_avatar_color}
                size="sm"
                className="ring-card absolute -right-1.5 -bottom-1.5 h-5 w-5 ring-2"
              />
            )}
          </span>
          <div className="min-w-0 flex-1 space-y-0.5">
            {/* The routine's own name leads - it was the smallest text in the row,
              under the cadence it is only a property of. Its state sits beside it, where
              the eye already is; at the far end of a wide row it read as one more button. */}
            <div id={marksId} className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
              {(trigger.name || (showAgent && trigger.agent_name)) && (
                <p className={cn("text-sm font-medium [overflow-wrap:anywhere]", dim)}>
                  {trigger.name ?? trigger.agent_name}
                </p>
              )}
              {trigger.last_delivery_status === "pending" && (
                <Badge variant="outline">{t("deliveryPending")}</Badge>
              )}
              {trigger.last_delivery_status === "unavailable" && (
                <Badge variant="secondary">{t("deliveryUnavailable")}</Badge>
              )}
              {trigger.access_mode === "trust_agent" && (
                <Badge variant="warning">{t("access.trustsAgent")}</Badge>
              )}
              {(trigger.waiting_device_count ?? 0) > 0 && (
                <Badge variant="secondary">
                  {t("local.waitingDevice", { count: trigger.waiting_device_count ?? 0 })}
                </Badge>
              )}
              <RoutineAutoPause
                stoppedAt={trigger.auto_stopped_at}
                count={trigger.consecutive_failures}
              />
              {!trigger.is_active && !trigger.auto_stopped_at && !trigger.setup_required && (
                <Badge variant="secondary">{t("paused")}</Badge>
              )}
            </div>
            {/* Running text, not a wrapping flex row: a row broke after the dot and
              left "Finance Analyst ·" alone on a phone's first line. */}
            <p
              className={cn("text-muted-foreground min-w-0 text-xs [overflow-wrap:anywhere]", dim)}
            >
              {trigger.name && showAgent && trigger.agent_name && (
                <>
                  <span className="text-foreground/80">{trigger.agent_name}</span>
                  <span aria-hidden> · </span>
                </>
              )}
              <TriggerSummary trigger={trigger} />
              {owner && (
                <>
                  <span aria-hidden> · </span>
                  <span className="text-foreground/80">{owner}</span>
                </>
              )}
            </p>
            <p
              className={cn(
                "text-muted-foreground/80 line-clamp-1 text-xs [overflow-wrap:anywhere]",
                dim,
              )}
            >
              {trigger.prompt}
            </p>
          </div>
        </button>
        <RecentDots outcomes={trigger.recent_outcomes ?? []} />
        <div className="flex min-w-0 basis-full flex-wrap items-center gap-2 empty:hidden @min-[25rem]/routine:basis-auto @min-[48rem]/routine:max-w-[50%]">
          {trigger.can_manage && (
            <TooltipProvider>
              <div className="relative ml-auto flex shrink-0 flex-wrap items-center gap-0.5">
                {/* Beside an open panel the row is too narrow for these to keep a
                    place of their own, so under the pointer they lie over its text. */}
                <div className="hover-reveal [@media(hover:hover)]:@min-[25rem]/routine:@max-[48rem]/routine:bg-popover flex items-center gap-0.5 rounded-lg [@media(hover:hover)]:@min-[25rem]/routine:@max-[48rem]/routine:absolute [@media(hover:hover)]:@min-[25rem]/routine:@max-[48rem]/routine:end-full [@media(hover:hover)]:@min-[25rem]/routine:@max-[48rem]/routine:border">
                  {isOwner && (
                    <ActionTooltip label={t("access.label")}>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8"
                        data-tour="routine-access"
                        aria-label={t("access.label")}
                        onClick={() => setReviewing("tools")}
                      >
                        <ShieldCheck className="h-4 w-4" />
                      </Button>
                    </ActionTooltip>
                  )}
                  <ActionTooltip label={t("edit")}>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-8 w-8"
                      aria-label={t("edit")}
                      onClick={() => setEditing(true)}
                    >
                      <Pencil className="h-4 w-4" />
                    </Button>
                  </ActionTooltip>
                  <ActionTooltip label={t("delete")}>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-8 w-8"
                      aria-label={t("delete")}
                      disabled={remove.isPending}
                      onClick={() =>
                        undoable(`routine:${trigger.id}`, () => remove.mutateAsync(trigger.id))
                      }
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </ActionTooltip>
                </div>
                <ActionTooltip label={t("runNow")} disabled={runDisabled}>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-8 w-8"
                    aria-label={t("runNow")}
                    disabled={runDisabled}
                    onClick={fireAndWatch}
                    data-tour="routine-run-now"
                  >
                    <Zap className="h-4 w-4" />
                  </Button>
                </ActionTooltip>
                {(trigger.is_active || !actsForSomeoneElse) && (
                  <ActionTooltip label={trigger.is_active ? t("pause") : t("resume")}>
                    <Switch
                      className="ml-2"
                      checked={trigger.is_active}
                      aria-label={t("keepRunning", {
                        name: trigger.name ?? trigger.agent_name ?? t("runsTitle"),
                      })}
                      disabled={setActive.isPending}
                      onCheckedChange={(on) => {
                        if (on && trigger.setup_required) setReviewing("tools");
                        else setActive.mutate({ triggerId: trigger.id, isActive: on });
                      }}
                    />
                  </ActionTooltip>
                )}
              </div>
            </TooltipProvider>
          )}
        </div>
        <RoutineBlockers
          blockers={blockers}
          paused={!trigger.is_active}
          canReview={isOwner}
          onReview={setReviewing}
          onOpenRuns={openRuns}
        />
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
            onOpenChange={(next) => !next && setEditing(false)}
          />
        )}
        <TriggerRunsSheet
          trigger={trigger}
          activationId={activationId}
          jobId={jobId}
          open={viewing}
          onOpenChange={(next) => {
            setViewing(next);
            if (!next) {
              setActivationId(null);
              setJobId(null);
            }
          }}
        />
      </article>
    </UndoRow>
  );
}

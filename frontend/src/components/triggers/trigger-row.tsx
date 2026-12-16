"use client";

import { useId, useState, type ReactNode } from "react";
import {
  Archive,
  ArchiveRestore,
  CalendarClock,
  Pause,
  Pencil,
  Play,
  ShieldCheck,
  Trash2,
  Zap,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import {
  FindingActions,
  FindingBadge,
  PausedByHousekeeping,
  PlannedActionBadge,
  PlannedActionMenu,
  type FindingAction,
} from "@/components/housekeeping";
import { BrandIcon, isBrandName } from "@/components/icons/brand-icon";
import { EventSourceMark } from "@/components/triggers/event-source-mark";
import { RoutineAutoPause } from "@/components/triggers/failure-policy-field";
import { TriggerFormDialog } from "@/components/triggers/trigger-form-dialog";
import { TriggerRunsSheet } from "@/components/triggers/trigger-runs-view";
import { TriggerSummary } from "@/components/triggers/trigger-summary";
import { Badge, Button, ConfirmDialog, ActionTooltip, TooltipProvider } from "@/components/ui";
import {
  RoutineAccessDialog,
  type RoutineAccessTab,
} from "@/components/triggers/routine-access-dialog";
import { RoutineBlockers } from "@/components/triggers/routine-blockers";
import { useCanWatch } from "@/components/watches/watches-card";
import { WatchDialog } from "@/components/watches/watch-dialog";
import { TransferOwnerButton } from "@/components/sharing/transfer-owner-button";
import { useAuthStore } from "@/stores";
import { usePermissions } from "@/hooks/use-permissions";
import { useTriggers } from "@/hooks/use-triggers";
import type { HousekeepingFinding, PlannedPause } from "@/lib/housekeeping-api";
import { listedBlockers, stopsRunNow, type RoutineBlocker } from "@/lib/routine-readiness-api";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import type { Trigger } from "@/types/triggers";

/**
 * The mark every row leads with, so a mixed list stays aligned: a schedule gets
 * the clock, and an event trigger its provenance - a portal keeps its own brand
 * (Slack, Notion, whichever the preset is for), a raw trigger draws its event
 * source's mark from the shared lookup, so the row and the "Fires on" picker
 * never disagree.
 */
function TriggerMark({ trigger, className }: { trigger: Trigger; className?: string }) {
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
  /** The open housekeeping suggestion about this routine, if any. */
  finding?: HousekeepingFinding;
  /** The pause housekeeping's policy announced or made for this routine, if any. */
  plannedPause?: PlannedPause;
}

function proposedSeconds(finding: HousekeepingFinding | undefined): number | null {
  const value = finding?.params.proposed_interval_seconds;
  return typeof value === "number" ? value : null;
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
  finding,
  plannedPause,
}: TriggerRowProps) {
  const t = useTranslations("triggers");
  const th = useTranslations("housekeeping");
  const me = useAuthStore((state) => state.user?.id);
  const [reviewing, setReviewing] = useState<RoutineAccessTab | null>(null);
  const titleId = useId();
  const { setActive, runNow, remove, archive, unarchive } = useTriggers(trigger.agent_id);
  const archived = trigger.archived_at != null;
  const impersonating = useAuthStore((state) => Boolean(state.user?.impersonation));
  // Only its creator resumes a routine that acts as them - not an administrator acting as
  // the creator; anyone who manages it may pause it.
  const actsForSomeoneElse =
    trigger.runs_as_creator && (me !== trigger.created_by_user_id || impersonating);
  const [editing, setEditing] = useState(false);
  const [proposedCadence, setProposedCadence] = useState<number | null>(null);
  const [switchingToWatch, setSwitchingToWatch] = useState(false);
  const canWatch = useCanWatch();
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deletingByName, setDeletingByName] = useState(false);
  const [viewing, setViewing] = useState(false);
  const { can } = usePermissions();
  // The run list needs runs:view and its attempts the agent's configuration.
  const mayReadRuns = can(Perm.runsView) || can(Perm.agentsConfiguration);
  const blockers = read ?? listedBlockers(trigger);
  const blocked = blockers.some((blocker) => blocker.severity === "blocked");
  const attention = blockers.some((blocker) => blocker.severity === "attention");
  const unknown = blockers.some((blocker) => blocker.severity === "unknown");
  const isOwner = me != null && me === trigger.created_by_user_id && !impersonating;
  // A parked previous run holds the schedule, not a manual run, so Run now stays.
  // A paused routine runs once by hand and stays paused, for whoever may resume it.
  const runDisabled =
    (!trigger.is_active &&
      (trigger.setup_required || trigger.auto_stopped_at != null || actsForSomeoneElse)) ||
    blockers.some(stopsRunNow) ||
    runNow.isPending ||
    (trigger.waiting_device_count ?? 0) > 0;
  // Compare history identities rather than clocks from the browser and worker.
  const [activationId, setActivationId] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);

  function openRuns() {
    setActivationId(null);
    setJobId(null);
    setViewing(true);
  }

  function fireAndWatch() {
    runNow.mutate(trigger.id, {
      onSuccess: (pending) => {
        setActivationId(pending.activation_id);
        setJobId(pending.job_id);
        setViewing(mayReadRuns);
      },
    });
  }

  const proposed = proposedSeconds(finding);
  const pause: FindingAction = {
    key: "pause",
    label: th("actions.pause"),
    onSelect: () => setActive.mutate({ triggerId: trigger.id, isActive: false }),
  };
  const archiveAction: FindingAction = {
    key: "archive",
    label: th("actions.archive"),
    onSelect: () => archive.mutate(trigger.id),
  };
  const changeFrequency: FindingAction[] =
    proposed !== null && trigger.trigger_type === "schedule"
      ? [
          {
            key: "frequency",
            label: th("actions.changeFrequency"),
            onSelect: () => {
              setProposedCadence(proposed);
              setEditing(true);
            },
          },
        ]
      : [];
  const pending = trigger.is_active && plannedPause?.done_at === null ? plannedPause : undefined;
  // A paused routine reads as paused; its chip is still something to act on. An
  // archived one is marked once, by its chip or its badge, and is not greyed.
  const dim = !trigger.is_active && !archived && "opacity-60 grayscale";
  const hasTitle = Boolean(trigger.name || (showAgent && trigger.agent_name) || finding);
  const suggested: FindingAction[] = !trigger.can_manage
    ? []
    : finding?.reason_key === "archived_long"
      ? [
          {
            key: "delete",
            label: th("actions.delete"),
            destructive: true,
            onSelect: () => setDeletingByName(true),
          },
        ]
      : finding?.reason_key === "paused_long"
        ? [archiveAction]
        : finding?.reason_key === "fires_more_than_read"
          ? [
              ...changeFrequency,
              ...(actsForSomeoneElse
                ? []
                : [{ ...pause, key: "manual", label: th("actions.runManually") }]),
            ]
          : finding?.reason_key === "same_answer"
            ? [
                ...changeFrequency,
                ...(canWatch
                  ? [
                      {
                        key: "watch",
                        label: th("actions.switchToWatch"),
                        onSelect: () => setSwitchingToWatch(true),
                      },
                    ]
                  : []),
              ]
            : [...(trigger.is_active ? [pause] : []), archiveAction];
  const reviewActions =
    pending && trigger.can_manage && !suggested.some((action) => action.key === "pause")
      ? [pause, ...suggested]
      : suggested;
  const watchMinutes = finding?.params.watch_interval_minutes;

  return (
    // A chat result can be narrow on a wide screen: size the card by its own container.
    // Paused reads as greyed out whatever else is true; an active routine that will
    // not run is red, and one whose runs will stop on a person is amber.
    <article
      data-state={
        archived
          ? "archived"
          : !trigger.is_active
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
        "@container/routine flex w-full min-w-0 flex-wrap items-center gap-3 rounded-xl border p-3 transition-colors",
        archived
          ? "border-foreground/8 bg-card hover:border-foreground/20"
          : !trigger.is_active
            ? "border-foreground/8 bg-muted/40 hover:border-foreground/20"
            : blocked
              ? "border-destructive/40 bg-destructive/5 hover:border-destructive/60"
              : attention
                ? "border-warning/40 bg-warning/5 hover:border-warning/60"
                : "border-foreground/8 bg-card hover:border-foreground/20",
      )}
    >
      <RowOpener
        onOpen={mayReadRuns ? openRuns : null}
        label={t("viewRuns")}
        describedBy={hasTitle ? titleId : undefined}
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
              under the cadence it is only a property of. */}
          {hasTitle && (
            <div id={titleId} className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
              {(trigger.name || (showAgent && trigger.agent_name)) && (
                <p className={cn("text-sm font-medium [overflow-wrap:anywhere]", dim)}>
                  {trigger.name ?? trigger.agent_name}
                </p>
              )}
              {finding && <FindingBadge finding={finding} />}
              {finding && pending && (
                <PlannedActionBadge planned={pending} resourceType="routine" />
              )}
            </div>
          )}
          {/* Running text, not a wrapping flex row: a row broke after the dot and
              left "Finance Analyst ·" alone on a phone's first line. */}
          <p className={cn("text-muted-foreground min-w-0 text-xs [overflow-wrap:anywhere]", dim)}>
            {trigger.name && showAgent && trigger.agent_name && (
              <>
                <span className="text-foreground/80">{trigger.agent_name}</span>
                <span aria-hidden> · </span>
              </>
            )}
            <TriggerSummary trigger={trigger} />
          </p>
          <p
            className={cn(
              "text-muted-foreground/80 line-clamp-2 text-xs [overflow-wrap:anywhere]",
              dim,
            )}
          >
            {trigger.prompt}
          </p>
        </div>
      </RowOpener>
      {trigger.last_delivery_status === "pending" && (
        <Badge variant="outline">{t("deliveryPending")}</Badge>
      )}
      {trigger.last_delivery_status === "unavailable" && (
        <Badge variant="secondary">{t("deliveryUnavailable")}</Badge>
      )}
      <div className="flex min-w-0 basis-full flex-wrap items-center gap-2 empty:hidden @min-[48rem]/routine:max-w-[50%] @min-[48rem]/routine:basis-auto">
        {trigger.runs_as_creator && <Badge variant="outline">{t("actsAsCreator")}</Badge>}
        {trigger.access_mode === "trust_agent" && (
          <Badge variant="warning">{t("access.trustsAgent")}</Badge>
        )}
        {(trigger.waiting_device_count ?? 0) > 0 && (
          <Badge variant="secondary">
            {t("local.waitingDevice", { count: trigger.waiting_device_count ?? 0 })}
          </Badge>
        )}
        {!archived && (
          <RoutineAutoPause
            stoppedAt={trigger.auto_stopped_at}
            count={trigger.consecutive_failures}
          />
        )}
        {archived && finding?.reason_key !== "archived_long" && (
          <Badge variant="secondary">{t("archivedBadge")}</Badge>
        )}
        {!archived && !trigger.is_active && !trigger.auto_stopped_at && !trigger.setup_required && (
          <Badge variant="secondary">{t("paused")}</Badge>
        )}
        {!archived && !trigger.is_active && plannedPause?.done_at && (
          <PausedByHousekeeping at={plannedPause.done_at} />
        )}
        <div
          data-row-actions
          className="ml-auto flex shrink-0 flex-wrap items-center justify-end gap-2 empty:hidden"
        >
          {finding && (
            <FindingActions
              finding={finding}
              actions={reviewActions}
              plannedPause={pending ?? null}
            />
          )}
          {!finding && pending && (
            <PlannedActionMenu
              planned={pending}
              onPauseNow={trigger.can_manage ? pause.onSelect : undefined}
            />
          )}
          {trigger.can_manage && archived && (
            <TooltipProvider>
              <div className="flex shrink-0 flex-wrap items-center gap-0.5">
                <ActionTooltip label={t("restore")}>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-8 w-8"
                    aria-label={t("restore")}
                    disabled={unarchive.isPending}
                    onClick={() => unarchive.mutate(trigger.id)}
                  >
                    <ArchiveRestore className="h-4 w-4" />
                  </Button>
                </ActionTooltip>
                <ActionTooltip label={t("delete")}>
                  <Button
                    variant="destructive-ghost"
                    size="icon"
                    className="h-8 w-8"
                    aria-label={t("delete")}
                    disabled={remove.isPending}
                    onClick={() => setConfirmingDelete(true)}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </ActionTooltip>
              </div>
            </TooltipProvider>
          )}
          {trigger.can_manage && !archived && (
            <TooltipProvider>
              <div className="flex shrink-0 flex-wrap items-center gap-0.5">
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
                {(trigger.is_active || !actsForSomeoneElse) && (
                  <ActionTooltip label={trigger.is_active ? t("pause") : t("resume")}>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-8 w-8"
                      aria-label={trigger.is_active ? t("pause") : t("resume")}
                      disabled={setActive.isPending}
                      onClick={() => {
                        if (!trigger.is_active && trigger.setup_required) setReviewing("tools");
                        else
                          setActive.mutate({ triggerId: trigger.id, isActive: !trigger.is_active });
                      }}
                    >
                      {trigger.is_active ? (
                        <Pause className="h-4 w-4" />
                      ) : (
                        <Play className="h-4 w-4" />
                      )}
                    </Button>
                  </ActionTooltip>
                )}
                <TransferOwnerButton
                  target={{ kind: "routine", agentId: trigger.agent_id, id: trigger.id }}
                  ownerId={trigger.created_by_user_id}
                />
                <ActionTooltip label={t("archive")}>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-8 w-8"
                    aria-label={t("archive")}
                    disabled={archive.isPending}
                    onClick={() => archive.mutate(trigger.id)}
                  >
                    <Archive className="h-4 w-4" />
                  </Button>
                </ActionTooltip>
                <ActionTooltip label={t("delete")}>
                  <Button
                    variant="destructive-ghost"
                    size="icon"
                    className="h-8 w-8"
                    aria-label={t("delete")}
                    disabled={remove.isPending}
                    onClick={() => setConfirmingDelete(true)}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </ActionTooltip>
              </div>
            </TooltipProvider>
          )}
        </div>
      </div>
      {!archived && (
        <RoutineBlockers
          blockers={blockers}
          paused={!trigger.is_active}
          canReview={isOwner}
          onReview={setReviewing}
          onOpenRuns={mayReadRuns ? openRuns : null}
        />
      )}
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
          proposedCadence={proposedCadence ?? undefined}
          onOpenChange={(next) => {
            if (next) return;
            setEditing(false);
            setProposedCadence(null);
          }}
        />
      )}
      {switchingToWatch && (
        <WatchDialog
          open
          agentId={trigger.agent_id}
          initialTask={{ title: trigger.name ?? "", instructions: trigger.prompt }}
          initialIntervalMinutes={typeof watchMinutes === "number" ? watchMinutes : undefined}
          onOpenChange={(next) => !next && setSwitchingToWatch(false)}
          onCreated={() => setActive.mutate({ triggerId: trigger.id, isActive: false })}
        />
      )}
      <ConfirmDialog
        open={deletingByName}
        onOpenChange={setDeletingByName}
        title={th("delete.title", { name: trigger.name ?? trigger.agent_name ?? "" })}
        description={th("delete.routineDescription")}
        confirmLabel={th("delete.confirm")}
        destructive
        onConfirm={() => remove.mutate(trigger.id)}
      />
      <ConfirmDialog
        open={confirmingDelete}
        onOpenChange={setConfirmingDelete}
        title={t("deleteTitle")}
        description={t("deleteConfirm")}
        confirmLabel={t("delete")}
        destructive
        onConfirm={() => remove.mutate(trigger.id)}
      />
      {mayReadRuns && (
        <TriggerRunsSheet
          trigger={trigger}
          activationId={activationId}
          jobId={jobId}
          open={viewing}
          review={
            finding || pending
              ? {
                  finding,
                  plannedPause: pending ?? null,
                  actions: reviewActions,
                  onPauseNow: trigger.can_manage ? pause.onSelect : undefined,
                }
              : undefined
          }
          onOpenChange={(next) => {
            setViewing(next);
            if (!next) {
              setActivationId(null);
              setJobId(null);
            }
          }}
        />
      )}
    </article>
  );
}

/**
 * The row's name, chips and cadence: a button opening the runs for whoever may read
 * them, and the same content without one for anyone else.
 */
function RowOpener({
  onOpen,
  label,
  describedBy,
  children,
}: {
  onOpen: (() => void) | null;
  label: string;
  describedBy: string | undefined;
  children: ReactNode;
}) {
  const className =
    "-m-1 flex w-full min-w-0 flex-1 basis-full items-center gap-3 rounded-lg p-1 text-left @min-[48rem]/routine:basis-0";
  if (onOpen === null) return <div className={className}>{children}</div>;
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={label}
      // The label replaces the content, so the name and its chips are read as the description.
      aria-describedby={describedBy}
      className={cn(className, "hover:bg-muted/40 transition-colors")}
    >
      {children}
    </button>
  );
}

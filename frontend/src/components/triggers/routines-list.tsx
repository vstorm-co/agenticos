"use client";

import { useState, type ReactNode } from "react";
import { ListFilters } from "@/components/ui/list-filters";
import { PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { PhoneResourceDetails } from "@/components/ui/phone-resource-details";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { cadenceText } from "@/lib/trigger-format";
import { AlertTriangle, Eye, CalendarClock, Search } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import {
  FindingActions,
  FindingBadge,
  HousekeepingBanner,
  ReviewFilter,
  type FindingAction,
} from "@/components/housekeeping";
import { ErrorState, LoadingState } from "@/components/states";
import {
  Button,
  ConfirmDialog,
  ListCard,
  ListCardEmpty,
  Pager,
  SearchInput,
  useListControls,
} from "@/components/ui";
import { WatchRow } from "@/components/watches/watches-card";
import { WatchDialog } from "@/components/watches/watch-dialog";
import { useMcpConnections } from "@/hooks";
import {
  useHousekeepingFindings,
  usePlannedPauses,
  useRowFindings,
  type ReviewableRow,
} from "@/hooks/use-housekeeping-findings";
import { useUrlState } from "@/hooks/use-url-state";
import { useOrgTriggers } from "@/hooks/use-org-triggers";
import { useRoutinesReadiness } from "@/hooks/use-routine-readiness";
import { useTriggers } from "@/hooks/use-triggers";
import { useWatches } from "@/hooks/use-watches";
import { getErrorMessage } from "@/lib/api-error";
import { setUrlParam } from "@/lib/utils";
import type { Watch } from "@/lib/watches-api";
import type { Trigger } from "@/types/triggers";
import { TriggerMark, TriggerRow } from "./trigger-row";

type Routine = { kind: "task"; row: Trigger } | { kind: "monitor"; row: Watch };

/**
 * What the list shows: what is in use (running or paused), what housekeeping
 * suggests reviewing, or what was put away.
 */
type Shown = "all" | "review" | "archived";

const SHOWN: readonly Shown[] = ["all", "review", "archived"];
const ROUTINE_TYPES = ["routine", "watch"] as const;

interface RoutinesListProps {
  /** The way to start a first routine, for a caller who may; offered inside the empty list. */
  emptyAction?: { label: string; onClick: () => void };
}

export function RoutinesList(props: RoutinesListProps) {
  const params = useSearchParams();
  const routineId = params.get("routine") || null;
  const watchId = params.get("watch") || null;
  const agentId = params.get("agent") || null;
  return (
    <RoutineResults
      key={`${routineId ?? ""}:${watchId ?? ""}:${agentId ?? ""}`}
      routineId={routineId}
      watchId={watchId}
      agentId={agentId}
      {...props}
    />
  );
}

function RoutineResults({
  emptyAction,
  routineId,
  watchId,
  agentId,
}: RoutinesListProps & {
  routineId: string | null;
  watchId: string | null;
  agentId: string | null;
}) {
  const phone = usePhoneLayout();
  const t = useTranslations("triggers");
  const tw = useTranslations("watches");
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const ui = useTranslations("ui");
  const th = useTranslations("housekeeping");
  const orgTasks = useOrgTriggers(agentId === null, true);
  const agentTasks = useTriggers(agentId);
  const tasks = agentId === null ? orgTasks : agentTasks;
  const monitoring = useWatches({ includeArchived: true, enabled: routineId === null });
  const { connections } = useMcpConnections();
  const [editing, setEditing] = useState<Watch | null>(null);
  const [deletingWatch, setDeletingWatch] = useState<Watch | null>(null);
  const filtered = routineId !== null || watchId !== null || agentId !== null;
  const [shownParam, setShownParam] = useUrlState("show");
  const shown: Shown = SHOWN.find((value) => value === shownParam) ?? "all";
  const setShown = (next: Shown) => setShownParam(next === "all" ? null : next);
  const openFinding = useRowFindings(ROUTINE_TYPES);
  const plannedPauseOf = usePlannedPauses("routine");
  const suggestions = useHousekeepingFindings(ROUTINE_TYPES);
  const reviewing = shown === "review" && routineId === null && watchId === null;
  const inView = (resourceType: "routine" | "watch", row: ReviewableRow) =>
    shown === "review"
      ? openFinding(resourceType, row) !== undefined
      : (row.archived_at != null) === (shown === "archived");
  const allTasks =
    agentId === null ? orgTasks.triggers : [...agentTasks.triggers, ...agentTasks.archived];
  const taskRows = allTasks.filter((row) =>
    watchId !== null ? false : routineId === null ? inView("routine", row) : row.id === routineId,
  );
  const watchRows =
    routineId === null
      ? monitoring.watches.filter(
          (row) =>
            (watchId === null ? inView("watch", row) : row.id === watchId) &&
            (agentId === null || row.agent_id === agentId),
        )
      : [];
  const items: Routine[] = [
    ...taskRows.map((row): Routine => ({ kind: "task", row })),
    ...watchRows.map((row): Routine => ({ kind: "monitor", row })),
  ];
  const list = useListControls({
    items,
    matches: (item, query) =>
      (item.kind === "task"
        ? [item.row.name, item.row.agent_name, item.row.prompt]
        : [item.row.title, item.row.instructions, item.row.connection_name]
      ).some((value) => (value ?? "").toLowerCase().includes(query)),
  });
  // One readiness read for the routines this page shows, not one per row.
  const readiness = useRoutinesReadiness(
    list.visible.flatMap((item) => (item.kind === "task" ? [item.row] : [])),
  );
  const error =
    tasks.error ??
    (routineId === null ? monitoring.error : null) ??
    (reviewing ? suggestions.error : null);
  const loading =
    tasks.isLoading ||
    (routineId === null && monitoring.isLoading) ||
    (reviewing && suggestions.isLoading);
  const act = async (work: () => Promise<unknown>, message: string) => {
    try {
      await work();
      toast.success(message);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };
  const watchActions = (watch: Watch): FindingAction[] => {
    const archived = watch.archived_at != null;
    return [
      ...(watch.is_active && !archived
        ? [
            {
              key: "pause",
              label: th("actions.pause"),
              onSelect: () =>
                void act(
                  () => monitoring.update({ id: watch.id, changes: { is_active: false } }),
                  tw("paused"),
                ),
            },
          ]
        : []),
      ...(!archived
        ? [
            {
              key: "archive",
              label: th("actions.archive"),
              onSelect: () => void act(() => monitoring.archive(watch.id), tw("archived")),
            },
          ]
        : [
            {
              key: "delete",
              label: th("actions.delete"),
              destructive: true,
              onSelect: () => setDeletingWatch(watch),
            },
          ]),
    ];
  };
  const watchReview = (watch: Watch): ReactNode => {
    const finding = openFinding("watch", watch);
    if (!finding) return null;
    return (
      <>
        <FindingBadge finding={finding} />
        <FindingActions finding={finding} actions={watchActions(watch)} />
      </>
    );
  };
  const editingFinding = editing ? openFinding("watch", editing) : undefined;
  const viewFilter = (
    <ReviewFilter
      value={shown}
      onValueChange={(value) => setShown(value as Shown)}
      options={[
        { value: "all", label: t("listFilter.all") },
        { value: "archived", label: t("listFilter.archived") },
      ]}
      resourceTypes={ROUTINE_TYPES}
      aria-label={t("listFilter.label")}
    />
  );
  return (
    <>
      {routineId === null && watchId === null && (
        <HousekeepingBanner
          list="routines"
          resourceTypes={ROUTINE_TYPES}
          onReview={() => setShown("review")}
        />
      )}
      <ListCard
        fill
        namedByPage
        layout="grid"
        title={t("activityTitle")}
        contentClassName="p-0"
        counted={loading || error ? null : t("routineCount", { count: items.length })}
        controls={
          !filtered ? (
            <div data-phone-search className="flex min-w-0 flex-wrap items-center gap-2">
              {!phone && <div data-tour="routines-archived">{viewFilter}</div>}
              <SearchInput
                value={list.query}
                onChange={list.setQuery}
                placeholder={t("searchRoutines")}
                className="sm:w-56"
              />
              {phone && (
                <ListFilters compact active={Number(shown !== "all")} phoneTour="routines-archived">
                  {viewFilter}
                </ListFilters>
              )}
            </div>
          ) : (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                if (routineId !== null) setUrlParam("routine", null);
                if (watchId !== null) setUrlParam("watch", null);
                if (agentId !== null) setUrlParam("agent", null);
              }}
            >
              {ui("clearFilters")}
            </Button>
          )
        }
      >
        {error ? (
          <ErrorState
            description={getErrorMessage(error, tErrors)}
            cta={{
              label: tc("retry"),
              onClick: () => {
                void tasks.refetch();
                if (routineId === null) void monitoring.refetch();
                if (reviewing) suggestions.refetch();
              },
            }}
            className="m-5"
          />
        ) : loading ? (
          <LoadingState variant="skeleton-list" rows={4} />
        ) : items.length === 0 ? (
          <ListCardEmpty
            icon={CalendarClock}
            title={t(
              filtered
                ? "noRoutineMatches"
                : shown === "archived"
                  ? "archivedEmptyTitle"
                  : shown === "review"
                    ? "reviewEmptyTitle"
                    : "activityEmptyTitle",
            )}
            description={!filtered && shown === "all" ? t("activityEmptyDescription") : undefined}
            cta={!filtered && shown === "all" ? emptyAction : undefined}
          />
        ) : (
          <div className="space-y-3">
            {list.visible.length === 0 ? (
              <ListCardEmpty
                onClearFilters={() => list.setQuery("")}
                icon={Search}
                title={t("noRoutineMatches")}
                description={t("noRoutineMatchesHint")}
                cta={{ label: t("clearSearch"), onClick: () => list.setQuery("") }}
              />
            ) : (
              <ul className="space-y-2 md:space-y-3">
                {list.visible.map((item) => {
                  if (item.kind === "monitor") {
                    const watch = item.row;
                    const entry = (
                      <WatchRow
                        className={phone ? "p-0" : "border-foreground/8 bg-card rounded-xl border"}
                        key={`monitor:${watch.id}`}
                        watch={watch}
                        review={watchReview(watch)}
                        lapsed={connections.some(
                          (connection) =>
                            connection.id === watch.connection_id && !connection.authorized,
                        )}
                        onEdit={() => setEditing(watch)}
                        onToggle={(on) => {
                          void act(
                            () => monitoring.update({ id: watch.id, changes: { is_active: on } }),
                            tw(on ? "resumed" : "paused"),
                          );
                        }}
                        onRemove={() => {
                          void act(() => monitoring.remove(watch.id), tw("removed"));
                        }}
                        onArchive={() => {
                          void act(() => monitoring.archive(watch.id), tw("archived"));
                        }}
                        onRestore={() => {
                          void act(() => monitoring.unarchive(watch.id), tw("restored"));
                        }}
                      />
                    );
                    if (!phone) return entry;
                    const unsuccessful =
                      watch.last_attempt_status && watch.last_attempt_status !== "completed";
                    const subtitle =
                      watch.archived_at != null
                        ? t("archivedBadge")
                        : unsuccessful
                          ? tw(`attempt.${watch.last_attempt_status}`)
                          : watch.is_active
                            ? watch.connection_name
                            : tw("paused");
                    return (
                      <li key={`monitor:${watch.id}`}>
                        <PhoneResourceDetails
                          name={watch.title}
                          subtitle={subtitle}
                          avatar={
                            <PhoneResourceIcon>
                              <Eye />
                            </PhoneResourceIcon>
                          }
                        >
                          <ul>{entry}</ul>
                        </PhoneResourceDetails>
                      </li>
                    );
                  }
                  const trigger = item.row;
                  const blockers = readiness(trigger);
                  const entry = (
                    <TriggerRow
                      trigger={trigger}
                      showAgent={agentId === null}
                      blockers={blockers}
                      finding={openFinding("routine", trigger)}
                      plannedPause={plannedPauseOf(trigger.id)}
                    />
                  );
                  const issue = blockers.find((b) => b.severity === "blocked") ?? blockers[0];
                  return (
                    <li key={`task:${trigger.id}`} className="list-none">
                      {phone ? (
                        <PhoneResourceDetails
                          name={trigger.name || trigger.agent_name || trigger.prompt}
                          subtitle={
                            trigger.archived_at != null
                              ? t("archivedBadge")
                              : !trigger.is_active
                                ? t("paused")
                                : issue
                                  ? t(`blockers.${issue.code}`, {
                                      count: issue.count ?? 0,
                                      held: issue.severity === "blocked" ? "yes" : "no",
                                    })
                                  : cadenceText(trigger, t)
                          }
                          avatar={
                            <PhoneResourceIcon>
                              {issue && issue.severity !== "unknown" ? (
                                <AlertTriangle className="text-warning-ink" />
                              ) : (
                                <TriggerMark trigger={trigger} />
                              )}
                            </PhoneResourceIcon>
                          }
                        >
                          {entry}
                        </PhoneResourceDetails>
                      ) : (
                        entry
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
            <Pager
              page={list.page}
              pageCount={list.pageCount}
              matched={list.matched}
              total={list.total}
              onPage={list.setPage}
              counted={t("routineCount", { count: list.total })}
            />
          </div>
        )}
      </ListCard>
      <ConfirmDialog
        open={deletingWatch !== null}
        onOpenChange={(open) => !open && setDeletingWatch(null)}
        title={th("delete.title", { name: deletingWatch?.title ?? "" })}
        description={th("delete.watchDescription")}
        confirmLabel={th("delete.confirm")}
        destructive
        onConfirm={() => {
          const watch = deletingWatch;
          if (watch) void act(() => monitoring.remove(watch.id), tw("removed"));
        }}
      />
      {editing && (
        <WatchDialog
          open
          watch={editing}
          review={editingFinding && { finding: editingFinding, actions: watchActions(editing) }}
          onOpenChange={(open) => {
            if (!open) setEditing(null);
          }}
        />
      )}
    </>
  );
}

"use client";

import { useState } from "react";
import { PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { PhoneResourceDetails } from "@/components/ui/phone-resource-details";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { cadenceText } from "@/lib/trigger-format";
import { AlertTriangle, Eye, CalendarClock, Search, UserRound } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import { ErrorState, LoadingState } from "@/components/states";
import {
  Button,
  ListCard,
  ListCardEmpty,
  Pager,
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  useListControls,
} from "@/components/ui";
import { ListFilters } from "@/components/ui/list-filters";
import { OthersWatchRow, othersWatchState } from "@/components/watches/others-watch-row";
import { WatchRow } from "@/components/watches/watches-card";
import { WatchDialog } from "@/components/watches/watch-dialog";
import { useMcpConnections, useOrganizations, usePermissions } from "@/hooks";
import { useOrgTriggers } from "@/hooks/use-org-triggers";
import { useRoutineOwner } from "@/hooks/use-routine-owner";
import { useRoutinesReadiness } from "@/hooks/use-routine-readiness";
import { useTriggers } from "@/hooks/use-triggers";
import { useUrlState } from "@/hooks/use-url-state";
import { useWatches, useWatchesOfOthers } from "@/hooks/use-watches";
import { getErrorMessage } from "@/lib/api-error";
import { setUrlParam } from "@/lib/utils";
import type { OthersWatch, Watch } from "@/lib/watches-api";
import { useAuthStore } from "@/stores";
import { Perm } from "@/types/permissions";
import type { Trigger } from "@/types/triggers";
import { SplitView } from "@/components/ui/side-panel";
import { RoutinePanel, type OpenedRuns } from "./routine-panel";
import { RoutineSwitch } from "./routine-switch";
import { TriggerMark, TriggerRow } from "./trigger-row";

/** What runs soonest first, then what waits for an event, then what is paused. */
function byNextRun(a: Trigger, b: Trigger): number {
  if (a.is_active !== b.is_active) return a.is_active ? -1 : 1;
  const at = (trigger: Trigger) =>
    trigger.next_fire_at ? Date.parse(trigger.next_fire_at) : Number.MAX_SAFE_INTEGER;
  return at(a) - at(b);
}

type Routine =
  | { kind: "task"; row: Trigger }
  | { kind: "monitor"; row: Watch }
  | { kind: "others"; row: OthersWatch };

/** What the search reads: only what the row's reader was sent. */
function searchable(item: Routine): (string | null)[] {
  switch (item.kind) {
    case "task":
      return [
        item.row.name,
        item.row.agent_name,
        item.row.prompt,
        item.row.created_by_name ?? null,
      ];
    case "monitor":
      return [item.row.title, item.row.instructions, item.row.connection_name];
    case "others":
      return [item.row.title, item.row.instructions, item.row.owner_name, item.row.agent_name];
  }
}

interface RoutinesListProps {
  /** The way to start a first routine, for a caller who may; offered inside the empty list. */
  emptyAction?: { label: string; onClick: () => void };
}

export function RoutinesList(props: RoutinesListProps) {
  const params = useSearchParams();
  const routineId = params.get("routine") || null;
  const agentId = params.get("agent") || null;
  return (
    <RoutineResults
      key={`${routineId ?? ""}:${agentId ?? ""}`}
      routineId={routineId}
      agentId={agentId}
      {...props}
    />
  );
}

function RoutineResults({
  emptyAction,
  routineId,
  agentId,
}: RoutinesListProps & { routineId: string | null; agentId: string | null }) {
  const phone = usePhoneLayout();
  const time = new Intl.DateTimeFormat(useLocale(), {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const t = useTranslations("triggers");
  const tw = useTranslations("watches");
  const ownerOf = useRoutineOwner();
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const ui = useTranslations("ui");
  const orgTasks = useOrgTriggers(agentId === null);
  const agentTasks = useTriggers(agentId);
  const tasks = agentId === null ? orgTasks : agentTasks;
  const monitoring = useWatches({ enabled: routineId === null });
  const { can } = usePermissions();
  const { activeOrg } = useOrganizations();
  const me = useAuthStore((state) => state.user?.id);
  const [whose, setWhose] = useUrlState("whose");
  const mine = routineId === null && whose === "mine";
  const readsOthers = routineId === null && !mine && can(Perm.runsView);
  const others = useWatchesOfOthers({ enabled: readsOthers });
  const { connections } = useMcpConnections();
  const [editing, setEditing] = useState<Watch | null>(null);
  const [beside, setBeside] = useState<{ id: string; opened: OpenedRuns } | null>(null);
  const openedRoutine = tasks.triggers.find((row) => row.id === beside?.id);
  const filtered = routineId !== null || agentId !== null;
  const taskRows = tasks.triggers.filter(
    (row) =>
      (routineId === null || row.id === routineId) && (!mine || row.created_by_user_id === me),
  );
  const watchRows =
    routineId === null
      ? monitoring.watches.filter((row) => agentId === null || row.agent_id === agentId)
      : [];
  // A phone reads the list as what comes next; a desk has the week beside it.
  const ordered = phone ? [...taskRows].sort(byNextRun) : taskRows;
  const othersRows = readsOthers
    ? others.watches.filter((row) => agentId === null || row.agent_id === agentId)
    : [];
  const items: Routine[] = [
    ...ordered.map((row): Routine => ({ kind: "task", row })),
    ...watchRows.map((row): Routine => ({ kind: "monitor", row })),
    ...othersRows.map((row): Routine => ({ kind: "others", row })),
  ];
  const list = useListControls({
    items,
    matches: (item, query) =>
      searchable(item).some((value) => (value ?? "").toLowerCase().includes(query)),
  });
  // One readiness read for the routines this page shows, not one per row.
  const readiness = useRoutinesReadiness(
    list.visible.flatMap((item) => (item.kind === "task" ? [item.row] : [])),
  );
  const error =
    tasks.error ??
    (routineId === null ? monitoring.error : null) ??
    (readsOthers ? others.error : null);
  const loading =
    tasks.isLoading ||
    (routineId === null && monitoring.isLoading) ||
    (readsOthers && others.isLoading);
  const act = async (work: () => Promise<unknown>, message: string) => {
    try {
      await work();
      toast.success(message);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };
  return (
    <SplitView
      panel={
        beside &&
        openedRoutine && (
          <RoutinePanel
            key={openedRoutine.id}
            trigger={openedRoutine}
            opened={beside.opened}
            onClose={() => setBeside(null)}
          />
        )
      }
    >
      <ListCard
        fill
        namedByPage
        title={t("activityTitle")}
        controls={
          <>
            {!filtered ? (
              <SearchInput
                phoneDock
                value={list.query}
                onChange={list.setQuery}
                placeholder={t("searchRoutines")}
                className="sm:w-56"
              />
            ) : (
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  if (routineId !== null) setUrlParam("routine", null);
                  if (agentId !== null) setUrlParam("agent", null);
                }}
              >
                {ui("clearFilters")}
              </Button>
            )}
            {routineId === null && (mine || loading || error || items.length > 0) && (
              <ListFilters active={Number(mine)}>
                <Select
                  value={mine ? "mine" : "everyone"}
                  onValueChange={(value) => {
                    setWhose(value === "mine" ? "mine" : null);
                    list.setPage(0);
                  }}
                >
                  <SelectTrigger icon={UserRound} aria-label={t("whose.label")}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="everyone">{t("whose.everyone")}</SelectItem>
                    <SelectItem value="mine">{t("whose.mine")}</SelectItem>
                  </SelectContent>
                </Select>
              </ListFilters>
            )}
          </>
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
                if (readsOthers) void others.refetch();
              },
            }}
            className="my-6"
          />
        ) : loading ? (
          <LoadingState
            rows={7}
            className="max-md:[&>div]:bg-card max-md:space-y-2 max-md:divide-y-0 max-md:[&>div]:min-h-18 max-md:[&>div]:rounded-2xl max-md:[&>div]:px-4 md:[&>div]:min-h-20"
          />
        ) : items.length === 0 ? (
          <ListCardEmpty
            icon={CalendarClock}
            title={t(filtered || mine ? "noRoutineMatches" : "activityEmptyTitle")}
            description={filtered || mine ? undefined : t("activityEmptyDescription")}
            cta={filtered || mine ? undefined : emptyAction}
            onClearFilters={mine ? () => setWhose(null) : undefined}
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
              <ul className={phone ? "space-y-2" : "list-rows"}>
                {list.visible.map((item) => {
                  if (item.kind === "others") {
                    const watch = item.row;
                    if (!phone) {
                      return (
                        <OthersWatchRow
                          key={`others:${watch.id}`}
                          watch={watch}
                          className="list-row"
                        />
                      );
                    }
                    const standing = othersWatchState(
                      watch,
                      activeOrg?.proactive_watches_enabled !== false,
                    );
                    const owner = tw("ownedBy", { name: watch.owner_name });
                    return (
                      <li key={`others:${watch.id}`}>
                        <PhoneResourceDetails
                          name={watch.title ?? tw("watchCard")}
                          subtitle={standing === "active" ? owner : tw(standing)}
                          detail={standing === "active" ? undefined : owner}
                          avatar={
                            <PhoneResourceIcon>
                              <Eye />
                            </PhoneResourceIcon>
                          }
                        >
                          <ul>
                            <OthersWatchRow watch={watch} className="p-0" />
                          </ul>
                        </PhoneResourceDetails>
                      </li>
                    );
                  }
                  if (item.kind === "monitor") {
                    const watch = item.row;
                    const entry = (
                      <WatchRow
                        className={phone ? "p-0" : "list-row"}
                        key={`monitor:${watch.id}`}
                        watch={watch}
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
                      />
                    );
                    if (!phone) return entry;
                    const unsuccessful =
                      watch.last_attempt_status && watch.last_attempt_status !== "completed";
                    const subtitle = unsuccessful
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
                      onOpenRuns={
                        phone ? undefined : (opened) => setBeside({ id: trigger.id, opened })
                      }
                      className={phone ? undefined : "list-row py-3"}
                    />
                  );
                  const issue = blockers.find((b) => b.severity === "blocked") ?? blockers[0];
                  const standing = !trigger.is_active
                    ? t("paused")
                    : issue
                      ? t(`blockers.${issue.code}`, {
                          count: issue.count ?? 0,
                          held: issue.severity === "blocked" ? "yes" : "no",
                        })
                      : cadenceText(trigger, t);
                  const owner = ownerOf(trigger);
                  return (
                    <li
                      key={`task:${trigger.id}`}
                      className="list-none"
                      data-open={beside?.id === trigger.id || undefined}
                    >
                      {phone ? (
                        <PhoneResourceDetails
                          name={trigger.name || trigger.agent_name || trigger.prompt}
                          trailing={<RoutineSwitch trigger={trigger} />}
                          subtitle={standing}
                          detail={owner ?? undefined}
                          avatar={
                            <PhoneResourceIcon>
                              {issue && issue.severity !== "unknown" ? (
                                <AlertTriangle className="text-warning-ink" />
                              ) : trigger.is_active && trigger.next_fire_at ? (
                                <time
                                  dateTime={trigger.next_fire_at}
                                  className="text-xs font-semibold tabular-nums"
                                >
                                  {time.format(new Date(trigger.next_fire_at))}
                                </time>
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
      {editing && (
        <WatchDialog
          open
          watch={editing}
          onOpenChange={(open) => {
            if (!open) setEditing(null);
          }}
        />
      )}
    </SplitView>
  );
}

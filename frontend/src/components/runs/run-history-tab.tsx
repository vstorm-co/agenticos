"use client";

import type { ReactNode } from "react";

import { useMemo, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Activity, Columns3, ThumbsDown } from "lucide-react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";

import { getErrorMessage } from "@/lib/api-error";
import { ChosenGroup } from "@/components/groups/group-filter";
import { ExportMenu } from "@/components/runs/export-menu";
import { PlatformWorkLine } from "@/components/runs/platform-work-line";
import { RunFilterBar } from "@/components/runs/run-filter-bar";
import { ListFilters } from "@/components/ui/list-filters";
import { activeFilterCount } from "@/lib/runs/filter-params";
import { RunTable, type RunSort, type RunDetailColumn } from "@/components/runs/run-table";
import { VersionStrip } from "@/components/runs/version-strip";
import { ErrorState, LoadingState } from "@/components/states";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  ChosenFilter,
  ListCardEmpty,
  ListCardFootRow,
  PaginationBar,
  Button,
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuCheckboxItem,
} from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { useAgents, useMembers, usePermissions, useRuns } from "@/hooks";
import { useJudges } from "@/hooks/use-agents";
import { useOrgStore } from "@/stores";
import { formatPeriodParam, periodEnd, periodStart, type Period } from "@/lib/dashboard/period";
import {
  chosenGroup,
  DEFAULT_RUN_FILTERS,
  isNarrowed,
  offersPlatformWork,
  type RunFilters,
} from "@/lib/runs/filter-params";
import { heldFigures } from "@/lib/query-freshness";
import { platformWorkKindLabel } from "@/lib/runs/platform-work-kind";
import { activityQuery, runListParams } from "@/lib/runs/run-query";
import { setUrlParam } from "@/lib/utils";
import { Perm } from "@/types/permissions";

/** One server page - `GET /runs`' own default, so an unpaged call reads the same. */
const PAGE_SIZE = 50;

/**
 * Run history, and whichever sentence says what it has been narrowed to.
 *
 * `agentId` and `focusedRunId` come in as props rather than being read here: they
 * are query parameters, and a component that reaches for the URL itself can only
 * ever be used on the page whose URL it knows. Nothing in here is aware of the
 * Activity page.
 *
 * The filters live in `RunFilterBar` and this tab owns their state: which
 * statuses, which surface, which rating, whose runs, which version. They are
 * offered only to a caller who may read runs at all - a control that would 403
 * is not rendered - and a filtered-empty list says it was the filter, not that
 * nothing has ever run.
 *
 * `period` is the page's window - the one control every tab shares - and
 * `initialDurationSort` is how the dashboard's p95 figure hands over: it links
 * here sorted by duration with the window already in the URL, so this tab opens
 * on *those runs* rather than on the feed. The sort is then the reader's to
 * change through the Took header or the canned views.
 *
 * A failed request is said out loud. A row click hands the run to `onFocusRun`;
 * the drawer that answers is the page's, because the approvals tab opens runs
 * through the same door.
 */
export function RunHistoryTab({
  agentId,
  period,
  filters,
  onFiltersChange,
  onAgentChange,
  platformWorkShown,
  onPlatformWorkChange,
  delegatedShown,
  onShowDelegated,
  onFocusRun,
  focusedRunId = null,
  initialDurationSort = false,
  periodControl,
}: {
  agentId: string | null;
  period: Period;
  /** Which narrowing is in force. The page's, because it is the URL's. */
  filters: RunFilters;
  onFiltersChange: (filters: RunFilters) => void;
  onAgentChange: (agentId: string | null) => void;
  /** Whether platform work is listed. The page's too: the count on the tab follows it. */
  platformWorkShown: boolean;
  onPlatformWorkChange: (shown: boolean) => void;
  /** Whether one agent's list holds what it did as a delegate. The page's as well. */
  delegatedShown: boolean;
  onShowDelegated: () => void;
  onFocusRun: (runId: string | null) => void;
  /**
   * The page's window, drawn first among this tab's own filters: it narrows
   * the same table they do, so it sits with them rather than in a band above.
   */
  periodControl?: ReactNode;
  /** Which run the detail panel is showing, so its row reads as the open one. */
  focusedRunId?: string | null;
  initialDurationSort?: boolean;
}) {
  const [detailColumns, setDetailColumns] = useState<RunDetailColumn[]>([
    "user",
    "surface",
    "model",
  ]);
  const tErrors = useTranslations("errors");
  const t = useTranslations("pages.runs");
  const router = useRouter();
  const { can } = usePermissions();
  const canView = can(Perm.runsView);
  // Names and faces for the table's Agent and User columns. The agent list
  // takes agents:view, so it is only asked for by a holder - withheld, the
  // column is too. The member list is any member's to read.
  const canAgents = can(Perm.agentsView);
  const { agents: agentRows } = useAgents({ enabled: canAgents });
  // Judges are agents every other list leaves out, and their grading runs here too.
  const { agents: judges } = useJudges({ enabled: canAgents });
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const { members } = useMembers(activeOrgId ?? "");
  const agentsById = useMemo(
    () => new Map([...agentRows, ...judges].map((agent) => [agent.id, agent])),
    [agentRows, judges],
  );
  const membersById = useMemo(
    () => new Map(members.map((member) => [member.user_id, member])),
    [members],
  );
  const [sort, setSort] = useState<RunSort>(
    initialDurationSort ? { by: "duration", dir: "desc" } : { by: "started_at", dir: "desc" },
  );

  // The version narrowing belongs to one agent's history: carried across a
  // change of agent it would silently empty the next agent's list.
  const changeAgent = (next: string | null) => {
    onFiltersChange({ ...filters, versionId: "all" });
    onAgentChange(next);
  };

  // The `?sort=` in the URL is the dashboard's hand-off, not state this tab
  // mirrors: left standing after the reader re-sorts, a copied link reasserts
  // the duration sort over whatever they chose.
  const changeSort = (next: RunSort) => {
    setSort(next);
    setUrlParam("sort", null);
  };

  // Which page, keyed on everything that redefines the set being paged: page
  // three of the failed runs is not page three of everything, so any change of
  // window, narrowing or order snaps back to the first page (the render-time
  // adjustment pattern - the key covers props and sibling state alike).
  const narrowingKey = [
    formatPeriodParam(period),
    agentId,
    sort.by,
    sort.dir,
    JSON.stringify(filters),
    platformWorkShown,
    delegatedShown,
  ].join("|");
  const [paging, setPaging] = useState({ key: narrowingKey, page: 0 });
  if (paging.key !== narrowingKey) {
    setPaging({ key: narrowingKey, page: 0 });
  }
  const page = paging.key === narrowingKey ? paging.page : 0;

  const query = activityQuery(filters, period, platformWorkShown, delegatedShown);
  const { runs, total, backgroundLeftOut, isStale, isLoading, error, refetch } = useRuns(
    agentId ?? undefined,
    {
      ...query,
      orderBy: sort.by,
      descending: sort.dir === "desc",
      skip: page * PAGE_SIZE,
      // Not asked without the permission: `GET /runs` refuses that caller, so the
      // request would be a predictable 403 drawn as a failure card below.
      enabled: canView,
    },
  );
  const narrowed = isNarrowed(filters);
  const platformWorkToggle = useRef<HTMLButtonElement>(null);
  const filtersButton = useRef<HTMLButtonElement>(null);
  const groupId = chosenGroup(filters);
  // An empty list held over from the last question says nothing about what this one will find.
  const awaitingRows = isStale && runs.length === 0;
  // The pages of one question share its count, and another question starts from its first page.
  const countIsStale = isStale && page === 0;
  // A list that got shorter can end before the page being read.
  const lastPage = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1);
  if (page > lastPage && !isLoading && !isStale && !error)
    setPaging({ key: narrowingKey, page: lastPage });

  return (
    // A column that fills the height its caller gives it: the filters and the
    // pager stay put and the rows scroll under pinned headers, because the
    // alternative - scrolling the page - takes all three off screen and leaves a
    // wall of unlabelled numbers beside the run detail.
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      {/* Narrowed to an agent, a per-version summary sits above the table - the
          builder's "did v4 behave better than v3" answered where the evidence
          is. Its completed share is the shared `completedShare`, so it reads as
          the same figure the dashboard's Outcomes donut shows (§8a.4). A version is
          measured over everybody's runs, so one group's page has no such summary. */}
      {agentId !== null && canView && groupId === undefined && (
        <VersionStrip agentId={agentId} period={period} delegatedShown={delegatedShown} />
      )}
      <Card className="flex min-h-0 flex-1 flex-col">
        <CardHeader className="shrink-0 gap-3 space-y-0 border-b px-4 py-3 sm:px-5">
          <CardTitle className="sr-only">{t("runHistory2")}</CardTitle>
          <div className="flex flex-wrap items-center gap-2">
            {canView && (
              <>
                {periodControl}
                <ListFilters
                  ref={filtersButton}
                  compact
                  mobilePopover
                  active={activeFilterCount(filters) + (agentId === null ? 0 : 1)}
                >
                  <RunFilterBar
                    filters={filters}
                    period={period}
                    onChange={onFiltersChange}
                    agentId={agentId}
                    onAgentChange={changeAgent}
                  />
                </ListFilters>
                {groupId !== undefined && (
                  <ChosenGroup
                    groupId={groupId}
                    onRemove={() => {
                      // It goes away with the group, and would take the keyboard focus with it.
                      filtersButton.current?.focus();
                      onFiltersChange({ ...filters, groupId: DEFAULT_RUN_FILTERS.groupId });
                    }}
                  />
                )}
                {filters.work !== "all" && (
                  <ChosenFilter
                    name={platformWorkKindLabel(filters.work, t)}
                    onRemove={() => {
                      filtersButton.current?.focus();
                      onFiltersChange({ ...filters, work: "all" });
                    }}
                  />
                )}
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    {/* Not on a phone, where the row folds to status and cost
                        and there are no detail columns to choose. */}
                    <Button variant="outline" size="sm" className="h-9 gap-1.5 max-sm:hidden">
                      <Columns3 className="size-3.5" aria-hidden />
                      {t("visibleColumns")}
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    {(
                      [
                        ["user", "personColumn"],
                        ["surface", "surface"],
                        ["model", "model"],
                        ["tokens", "tokens"],
                      ] as const
                    ).map(([key, label]) => (
                      <DropdownMenuCheckboxItem
                        key={key}
                        checked={detailColumns.includes(key)}
                        onCheckedChange={(checked) => {
                          setDetailColumns((current) =>
                            checked
                              ? [...current, key]
                              : current.filter((column) => column !== key),
                          );
                          if (!checked && key === "tokens" && sort.by === "tokens")
                            changeSort({ by: "started_at", dir: "desc" });
                        }}
                      >
                        {t(label)}
                      </DropdownMenuCheckboxItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>
              </>
            )}
            <div className="ml-auto">
              {canView && (
                <ExportMenu
                  permission={Perm.runsView}
                  endpoint="/runs/export"
                  kind="runs"
                  params={runListParams(agentId ?? undefined, query)}
                  rangeParams={{ from: "started_from", to: "started_to" }}
                  range={{ from: periodStart(period), to: periodEnd(period) }}
                />
              )}
            </div>
          </div>
          {agentId !== null && (
            <div className="min-w-0">
              <p className="text-muted-foreground text-xs">
                {t(delegatedShown ? "narrowedToOneAgent" : "narrowedToDirectRuns")}{" "}
                {!delegatedShown && (
                  <>
                    <button
                      type="button"
                      onClick={onShowDelegated}
                      className="underline underline-offset-4"
                    >
                      {t("showDelegatedRuns")}
                    </button>
                    {" · "}
                  </>
                )}
                <button
                  type="button"
                  onClick={() => changeAgent(null)}
                  className="underline underline-offset-4"
                >
                  {t("showEveryAgent")}
                </button>
              </p>
            </div>
          )}
          {canView && offersPlatformWork(filters) && (
            <PlatformWorkLine
              ref={platformWorkToggle}
              shown={platformWorkShown}
              leftOut={backgroundLeftOut}
              waiting={runs.some(
                (run) => run.surface_name === "platform_work" && run.status === "awaiting_approval",
              )}
              loading={isLoading}
              isStale={countIsStale}
              onShownChange={onPlatformWorkChange}
            />
          )}
        </CardHeader>
        <CardContent className="flex min-h-0 flex-1 flex-col p-0">
          {
            <>
              {!canView ? (
                // Whose decision the absence is - nothing above asked, so
                // nothing below failed, and the window's empty state would
                // read as a history that never happened.
                <ListCardEmpty
                  icon={Activity}
                  title={t("noAccessToRuns")}
                  description={t("runsViewIsMissing")}
                />
              ) : isLoading || awaitingRows ? (
                <LoadingState variant="skeleton-table" columns={7} rows={6} className="m-5" />
              ) : error ? (
                <ErrorState
                  title={t("runHistoryCouldNot")}
                  description={getErrorMessage(error, tErrors, t("theseRunsHappenedThe"))}
                  cta={{ label: t("tryAgain"), onClick: () => void refetch() }}
                  className="m-5"
                />
              ) : runs.length === 0 ? (
                backgroundLeftOut && backgroundLeftOut.run_count > 0 ? (
                  <ListCardEmpty
                    icon={Activity}
                    title={t("onlyPlatformWork")}
                    description={t("onlyPlatformWorkHint")}
                    cta={{
                      label: t("showPlatformWork"),
                      onClick: () => {
                        onPlatformWorkChange(true);
                        // The rows replace this button, and the line above keeps its own.
                        platformWorkToggle.current?.focus();
                      },
                    }}
                  />
                ) : filters.rated === "down" ? (
                  <ListCardEmpty
                    icon={ThumbsDown}
                    title={t("noRunsRatedDown")}
                    description={t("nothingHereWasRatedDown")}
                  />
                ) : narrowed ? (
                  // The filters emptied it, not the organization: "no runs"
                  // over a narrowed list reads as a history that never happened.
                  <ListCardEmpty
                    icon={Activity}
                    title={t("noRunsMatch")}
                    description={t("loosenAFilterAbove")}
                  />
                ) : (
                  // The window is always a narrowing too - an organization
                  // whose runs are all older than it must not be told nothing
                  // has ever run.
                  <ListCardEmpty
                    icon={Activity}
                    title={t("noRunsInWindow")}
                    description={t("widenTheWindowAbove")}
                    cta={{ label: t("askAnAgent"), onClick: () => router.push(ROUTES.CHAT) }}
                  />
                )
              ) : (
                <>
                  <div {...heldFigures(isStale, "flex min-h-0 flex-1 flex-col")}>
                    <RunTable
                      detailColumns={detailColumns}
                      fillHeight
                      runs={runs}
                      sort={sort}
                      onSort={changeSort}
                      // The open row closes rather than reopening itself: a row
                      // that is already the panel's subject is the one somebody
                      // clicks to put the panel away.
                      onOpen={(run) => onFocusRun(run.id === focusedRunId ? null : run.id)}
                      openRunId={focusedRunId}
                      agentsById={canAgents ? agentsById : undefined}
                      membersById={membersById}
                    />
                  </div>
                  <ListCardFootRow {...heldFigures(countIsStale, "shrink-0")}>
                    <PaginationBar
                      page={page}
                      pageSize={PAGE_SIZE}
                      total={total}
                      isLoading={isLoading}
                      onPage={(next) => setPaging({ key: narrowingKey, page: next })}
                    />
                  </ListCardFootRow>
                </>
              )}
            </>
          }
        </CardContent>
      </Card>
    </div>
  );
}

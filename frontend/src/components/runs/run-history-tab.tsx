"use client";

import type { ReactNode } from "react";

import { useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { Activity, Columns3, ThumbsDown } from "lucide-react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";

import { getErrorMessage } from "@/lib/api-error";
import { ExportMenu } from "@/components/runs/export-menu";
import { RagCallSheet } from "@/components/runs/rag-call-sheet";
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
import { useActivityFeed } from "@/hooks/use-rag-activity";
import { isRagCall } from "@/types/rag-activity";
import { useOrgStore } from "@/stores";
import { formatPeriodParam, periodEnd, periodStart, type Period } from "@/lib/dashboard/period";
import {
  isNarrowed,
  runStatusQuery,
  typeOperation,
  type RunFilters,
} from "@/lib/runs/filter-params";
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
 * Unnarrowed, the table is everything that happened: runs beside the model calls
 * for retrieval and summaries. An agent, or any filter that describes a run, lists
 * runs alone.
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
    onFiltersChange({
      ...filters,
      type: typeOperation(filters.type) ? "all" : filters.type,
      versionId: "all",
    });
    onAgentChange(next);
  };
  // The same reset for an `?agent=` that changes without `changeAgent` - a
  // navigation rewrites the prop directly (the useUrlState navigation-wins
  // path), so the narrowing is keyed on the prop like the paging below.
  const [seenAgentId, setSeenAgentId] = useState(agentId);
  if (seenAgentId !== agentId) {
    setSeenAgentId(agentId);
    if (filters.versionId !== "all") onFiltersChange({ ...filters, versionId: "all" });
  }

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
  ].join("|");
  const [paging, setPaging] = useState({ key: narrowingKey, page: 0 });
  if (paging.key !== narrowingKey) {
    setPaging({ key: narrowingKey, page: 0 });
  }
  const page = paging.key === narrowingKey ? paging.page : 0;

  const operation = agentId === null ? typeOperation(filters.type) : undefined;
  const showsCalls = agentId === null && (operation !== undefined || !isNarrowed(filters));
  const window = { startedFrom: periodStart(period), startedTo: periodEnd(period) };
  const order = {
    orderBy: sort.by,
    descending: sort.dir === "desc",
    skip: page * PAGE_SIZE,
  };
  const feed = useActivityFeed({
    ...window,
    ...order,
    operation,
    enabled: canView && showsCalls,
  });
  const history = useRuns(agentId ?? undefined, {
    ...window,
    ...order,
    rated: filters.rated === "all" ? undefined : filters.rated,
    ...runStatusQuery(filters.status),
    surface: filters.surface === "all" ? undefined : filters.surface,
    source: filters.source === "all" ? undefined : filters.source,
    modality: filters.modality === "all" ? undefined : filters.modality,
    modelLabel: filters.model === "all" ? undefined : filters.model,
    userId: filters.userId === "all" ? undefined : filters.userId,
    agentVersionId: filters.versionId === "all" ? undefined : filters.versionId,
    isTest: filters.test === "all" ? undefined : filters.test === "only",
    // Not asked without the permission: `GET /runs` refuses that caller, so the
    // request would be a predictable 403 drawn as a failure card below.
    enabled: canView && !showsCalls,
  });
  const rows = showsCalls ? feed.rows : history.runs;
  const { total, isLoading, error, refetch } = showsCalls ? feed : history;
  const [openCallId, setOpenCallId] = useState<string | null>(null);
  const narrowed = isNarrowed(filters);

  // Exactly what the table was asked with, in the export route's own names -
  // the file is what is on screen, and a filter dropped here is the #763
  // defect: a CSV read as "the failed Slack runs" that is neither.
  const exportParams: Record<string, string> = {};
  if (agentId !== null) {
    exportParams.agent_id = agentId;
    exportParams.include_delegations = "true";
  }
  const { statuses, partial } = runStatusQuery(filters.status);
  if (statuses) exportParams.status = statuses.join(",");
  if (partial !== undefined) exportParams.partial = String(partial);
  if (filters.surface !== "all") exportParams.surface = filters.surface;
  if (filters.source !== "all") exportParams.source = filters.source;
  if (filters.modality !== "all") exportParams.modality = filters.modality;
  if (filters.model !== "all") exportParams.model_label = filters.model;
  if (filters.rated !== "all") exportParams.rated = filters.rated;
  if (filters.userId !== "all") exportParams.user_id = filters.userId;
  if (filters.versionId !== "all") exportParams.agent_version_id = filters.versionId;
  if (filters.test !== "all") exportParams.test = String(filters.test === "only");

  // Two files for a table of both, because a run and a call have different columns.
  const runsFile = {
    label: t("rag.agentRuns"),
    endpoint: "/runs/export",
    kind: "runs",
    params: Object.keys(exportParams).length > 0 ? exportParams : undefined,
  };
  const callsFile = {
    label: t("rag.title"),
    endpoint: "/runs/rag/export",
    kind: "model_calls",
    params: operation && { operation },
  };

  return (
    // A column that fills the height its caller gives it: the filters and the
    // pager stay put and the rows scroll under pinned headers, because the
    // alternative - scrolling the page - takes all three off screen and leaves a
    // wall of unlabelled numbers beside the run detail.
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      {/* Narrowed to an agent, a per-version summary sits above the table - the
          builder's "did v4 behave better than v3" answered where the evidence
          is. Its completed share is the shared `completedShare`, so it reads as
          the same figure the dashboard's Outcomes donut shows (§8a.4). */}
      {agentId !== null && canView && <VersionStrip agentId={agentId} period={period} />}
      <Card className="flex min-h-0 flex-1 flex-col">
        <CardHeader className="shrink-0 gap-3 space-y-0 border-b px-4 py-3 sm:px-5">
          <CardTitle className="sr-only">{t("runHistory2")}</CardTitle>
          <div className="flex flex-wrap items-center gap-2">
            {canView && (
              <>
                {periodControl}
                <ListFilters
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
                        ["user", "askedByColumn"],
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
                  {...(operation ? callsFile : runsFile)}
                  choices={showsCalls && !operation ? [runsFile, callsFile] : undefined}
                  rangeParams={{ from: "started_from", to: "started_to" }}
                  range={{ from: periodStart(period), to: periodEnd(period) }}
                />
              )}
            </div>
          </div>
          {agentId !== null && (
            <div className="min-w-0">
              <p className="text-muted-foreground text-xs">
                {t("narrowedToOneAgent")}{" "}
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
              ) : isLoading ? (
                <LoadingState variant="skeleton-table" columns={7} rows={6} className="m-5" />
              ) : error ? (
                <ErrorState
                  title={t("runHistoryCouldNot")}
                  description={getErrorMessage(error, tErrors, t("theseRunsHappenedThe"))}
                  cta={{ label: t("tryAgain"), onClick: () => void refetch() }}
                  className="m-5"
                />
              ) : rows.length === 0 ? (
                filters.rated === "down" ? (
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
                  <RunTable
                    detailColumns={detailColumns}
                    fillHeight
                    runs={rows}
                    sort={sort}
                    onSort={changeSort}
                    // The open row closes rather than reopening itself: a row
                    // that is already the panel's subject is the one somebody
                    // clicks to put the panel away.
                    onOpen={(row) =>
                      isRagCall(row)
                        ? setOpenCallId(row.id)
                        : onFocusRun(row.id === focusedRunId ? null : row.id)
                    }
                    openRunId={openCallId ?? focusedRunId}
                    agentsById={canAgents ? agentsById : undefined}
                    membersById={membersById}
                  />
                  <ListCardFootRow className="shrink-0">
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
      {openCallId && <RagCallSheet id={openCallId} close={() => setOpenCallId(null)} />}
    </div>
  );
}

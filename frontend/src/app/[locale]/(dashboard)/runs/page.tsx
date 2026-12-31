"use client";

import { Activity, ShieldCheck, Wallet } from "lucide-react";

import { useEffect, useEffectEvent, useRef } from "react";
import { useSearchParams } from "next/navigation";

import { PageHeader } from "@/components/dashboard/page-header";
import { PeriodControl } from "@/components/dashboard/period-control";
import { LinkedApproval } from "@/components/runs/linked-approval";
import { ApprovalsTab } from "@/components/runs/approvals-tab";
import { WorkflowApprovalsCard } from "@/components/runs/workflow-approvals-card";
import { RunDetailPanel } from "@/components/runs/run-detail-panel";
import { RagActivityTab } from "@/components/runs/rag-activity-tab";
import { RunHistoryTab } from "@/components/runs/run-history-tab";
import { heldFigures } from "@/lib/query-freshness";
import { hasPartialMonthSpend } from "@/lib/spend-series";
import { SpendTab } from "@/components/runs/spend-tab";
import { ErrorState, LoadingState } from "@/components/states";
import { Button, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui";
import {
  useApprovals,
  usePermissions,
  useRuns,
  useSpend,
  useUrlState,
  useUrlValue,
  useWorkflowApprovalHistory,
  useWorkflowApprovals,
} from "@/hooks";
import { organizationInQuery } from "@/hooks/use-active-organization";
import { useUrlOverlay } from "@/hooks/use-url-state";
import { periodEnd, periodStart } from "@/lib/dashboard/period";
import { formatPeriodParam, parsePeriodParam, type Period } from "@/lib/dashboard/period";
import { getErrorMessage } from "@/lib/api-error";
import { PAGE_CLEARANCE } from "@/lib/page-clearance";
import {
  chosenGroup,
  DEFAULT_RUN_FILTERS,
  parseRunFilters,
  parseRunsTab,
  parseSpendFacet,
  platformWorkParam,
  showsPlatformWork,
  writeRunFilters,
  type RunFilters,
} from "@/lib/runs/filter-params";
import { activityQuery } from "@/lib/runs/run-query";
import { cn, setUrlParam } from "@/lib/utils";
import { useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";
import { useLocale, useTranslations } from "next-intl";
import { useMoney } from "@/components/providers/currency-provider";

/**
 * What the agents did: three figures, and the tabs that each answer separately -
 * the run history, the approvals queue when the caller may decide one, and spend.
 *
 * The page owns only what is genuinely shared - which query parameters narrowed
 * it, and the permission that decides whether there is an approvals queue at all.
 * Everything else fetches its own rows and draws its own loading, empty and
 * failed states, which is the only arrangement in which "nothing is waiting" and
 * "we could not ask" stay different sentences. A page holding every query has one
 * loading flag and one empty state to spend across four concerns, and the
 * reassuring reading is the one that wins by default.
 */
/**
 * A figure on a tab: how many runs, how much spent, how many are waiting.
 *
 * Its own pill rather than a bare number, because a bare one reads as part of
 * the tab's label - "Runs 189" is a tab called Runs 189 - and its own ground
 * rather than `bg-secondary`, which is the *active* tab's background too and so
 * disappeared on whichever tab was open. Tabular figures so switching windows
 * does not shuffle the strip sideways.
 */
function TabCount({ isStale = false, children }: { isStale?: boolean; children: React.ReactNode }) {
  return (
    <span
      {...heldFigures(
        isStale,
        "bg-foreground/10 text-foreground/80 ml-2 rounded-full px-2 py-0.5 text-xs font-medium tabular-nums",
      )}
    >
      {children}
    </span>
  );
}

const readPeriod = (params: URLSearchParams) => parsePeriodParam(params.get("period"));
const writePeriod = (period: Period) => setUrlParam("period", formatPeriodParam(period));

export default function RunsPage() {
  const t = useTranslations("pages.runs");
  const common = useTranslations("common");
  const errors = useTranslations("errors");
  const locale = useLocale();
  const money = useMoney();
  // `?agent=` is how the Builder hands over. Its Recent runs panel answers the
  // summary question and links here for the detail, and arriving at the whole
  // organization's history after clicking through from one agent would make the
  // link a dead end dressed as a filter. The filter bar can change it too, so
  // it is state mirrored into the URL, like the period below.
  const searchParams = useSearchParams();
  const [agentId, changeAgent] = useUrlState("agent");
  // `?run=` is how a delegation panel in a chat hands over. A delegated run is
  // deliberately not in the top-level list - see `useRuns` - so the only way to
  // reach one is to name it, and `FocusedRun` is what answers. A row in the
  // table opens the same view, which is why this too is state and not only a
  // parameter somebody arrives with.
  // The list stays in use beside an open run, so closing it keeps the filters.
  const [focusedRunId, runView] = useUrlOverlay("run", { keepParams: true });
  const focusRun = (id: string | null) => (id === null ? runView.close() : runView.open(id));
  // The dashboard's p95 figure links here sorted by duration over the same
  // window - the number and the runs behind it, one click apart. The sort
  // arrives as `?sort=`, the window as `?period=` below.
  const sortParam = searchParams.get("sort");
  // The page's one window, shared by the figures, all tabs and the
  // exports - the same `?period=` vocabulary the dashboard round-trips, so a
  // narrowed view survives a reload and travels in a pasted link.
  const [period, changePeriod] = useUrlValue<Period>(readPeriod, writePeriod);
  // Every narrowing the run history offers, mirrored into the URL like the
  // window above it. It is the page's rather than the tab's for the reason
  // `agent` and `run` are: a component that reaches for the URL itself can only
  // be used on the page whose URL it knows. And it is in the URL at all so that
  // a card counting one slice can link to *those runs* - the dashboard says
  // Mattermost 31 and used to be able to offer only all 58 (#768).
  // It follows the address too: a person's name in Spend opens their runs on this
  // very page.
  const [filters, changeFilters] = useUrlValue<RunFilters>(parseRunFilters, writeRunFilters);
  // Not one of the filters: those count on the phone's button and take the blame for an
  // empty list.
  const [background, changeBackground] = useUrlState("background");
  const platformWorkShown = showsPlatformWork(background, filters);
  const showPlatformWork = (shown: boolean) => changeBackground(platformWorkParam(shown, filters));
  // A row of Spend counts only what was asked of the agent itself, so its link says so.
  const [delegated, changeDelegated] = useUrlState("delegated");
  const delegatedShown = delegated !== "hide";
  // Which tab is open, mirrored into `?tab=` like everything else the page
  // narrows itself with. Addressable at all for the first time here: the alert
  // that says a run is parked has to send somebody to the decision, and until
  // the queue had a URL the only honest link was the agent's Builder page
  // (#935). Resolved against the permission below rather than trusted, so a
  // link naming a tab the reader may not open lands on one they may.
  const [tabParam, changeTab] = useUrlState("tab");
  // Which slice of the bill the Spend tab shows, so a card counting people can
  // link to them.
  const [spendFacet, changeSpendFacet] = useUrlState("by");
  const [approvalId, changeApproval] = useUrlState("approval");
  const {
    can,
    isLoaded: permissionsLoaded,
    isLoading: permissionsLoading,
    error: permissionsError,
    refetch: retryPermissions,
  } = usePermissions();
  // Run history and spend take `runs:view` - `GET /runs` and `GET /spend` both
  // carry it - so a caller without it is not asked for: the figures and the
  // history tab disable their queries and say whose decision the absence is,
  // instead of firing two predictable 403s and drawing them as failures.
  const canView = can(Perm.runsView);
  // The tool queue needs organization-wide approval permission. Workflow requests
  // can also be assigned directly to the member who started the run.
  const canDecide = can(Perm.approvalsDecide);
  // Only for the count on the tab. The queue itself is `ApprovalsTab`'s, and both
  // read one query key, so this is the same request rather than a second one.
  // `total` rather than the page's length: the endpoint answers fifty rows at a
  // time, and a badge that stops at fifty is a badge that stops being a count.
  const { total: toolsWaiting } = useApprovals({ enabled: canDecide });
  // Workflow steps waiting on a person are the same queue to the reader.
  const steps = useWorkflowApprovals({ enabled: permissionsLoaded });
  const range = { from: periodStart(period), to: periodEnd(period) };
  const personalApprovalsLink = !canDecide && tabParam === "approvals";
  // After the last decision, the same link can still open the person's record.
  const personalHistory = useWorkflowApprovalHistory(range, {
    enabled: permissionsLoaded && personalApprovalsLink,
  });
  const hasPersonalApprovalContext =
    personalApprovalsLink &&
    (personalHistory.total > 0 ||
      steps.error !== null ||
      personalHistory.error !== null ||
      (steps.isLoading && steps.isFetched) ||
      (personalHistory.isLoading && personalHistory.isFetched));
  const canOpenApprovals = canDecide || steps.total > 0 || hasPersonalApprovalContext;
  const tab = parseRunsTab(tabParam, canOpenApprovals, canView);
  const showingCalls = tab === "rag";
  const resolvingPersonalApprovals =
    personalApprovalsLink && !canOpenApprovals && (steps.isLoading || personalHistory.isLoading);
  // A linked request still owes the reader an explanation if access was withdrawn.
  // Leave the tab in the URL until the notice is dismissed and its IDs are cleared.
  const emptyPersonalApprovalsLink =
    !approvalId &&
    permissionsLoaded &&
    personalApprovalsLink &&
    steps.isFetched &&
    personalHistory.isFetched &&
    !canOpenApprovals;
  useEffect(() => {
    if (emptyPersonalApprovalsLink) changeTab(null);
  }, [emptyPersonalApprovalsLink, changeTab]);
  const waiting = (canDecide ? toolsWaiting : 0) + steps.total;
  // The two figures that were three cards above the strip. On the tab they name
  // instead: a card of one number is a lot of the page's height for something a
  // badge says, and the height mattered - the three of them cost about 380px, so
  // a 900px viewport left the table three rows deep under them.
  // One control, drawn first among the open tab's filters: the window narrows
  // every tab, so each carries it where its other filters are.
  const periodControl = <PeriodControl period={period} onChange={changePeriod} variant="menu" />;
  // Of the rows under the tab, so narrowed by everything that narrows them.
  const { total: runCount, isStale: runCountIsStale } = useRuns(agentId ?? undefined, {
    ...activityQuery(filters, period, platformWorkShown, delegatedShown),
    enabled: canView,
  });
  const groupId = chosenGroup(filters);
  // Nothing narrows the queue, so beside one group's runs its count would read as theirs.
  const queueIsWider = canDecide && groupId !== undefined;
  const { spend, isStale: spendIsStale } = useSpend(range, { enabled: canView, groupId });
  // A group is one organization's, so a reader who goes to another leaves it behind.
  // Before the first one is known, nobody has gone anywhere.
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const cameFrom = useRef(organizationId);
  const leaveGroup = useEffectEvent(() => {
    // An address that names the organization the reader arrives in names its group too.
    if (groupId === undefined || organizationInQuery(searchParams) === organizationId) return;
    changeFilters({ ...filters, groupId: DEFAULT_RUN_FILTERS.groupId });
  });
  useEffect(() => {
    const left = cameFrom.current;
    cameFrom.current = organizationId;
    if (left !== null && left !== organizationId) leaveGroup();
  }, [organizationId]);
  const listColumn = useRef<HTMLDivElement>(null);
  // The list scrolls inside its own column while a run is open, so the row
  // that opened it is brought into that column's view rather than left where
  // the page's scroll had it.
  useEffect(() => {
    if (focusedRunId === null) return;
    const list = listColumn.current;
    const selected = list?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (!list || !selected) return;
    const bounds = list.getBoundingClientRect();
    const row = selected.getBoundingClientRect();
    if (row.top < bounds.top) list.scrollTop += row.top - bounds.top;
    else if (row.bottom > bounds.bottom) list.scrollTop += row.bottom - bounds.bottom;
  }, [focusedRunId]);
  const spent = Number(
    spend?.window_cost_usd ??
      spend?.by_agent.reduce((sum, row) => sum + Number(row.cost_usd), 0) ??
      0,
  );

  return (
    <div className={cn("flex min-h-0 flex-1 flex-col", PAGE_CLEARANCE)}>
      <PageHeader
        className="mb-4 shrink-0"
        title={t("activity2")}
        description={t("whatYourAgentsDid2")}
      />

      {/* Resolve a linked tab before drawing the strip so it opens once, on the right panel. */}
      {permissionsLoading || resolvingPersonalApprovals ? (
        <LoadingState variant="pending" />
      ) : permissionsError ? (
        <ErrorState
          description={getErrorMessage(permissionsError, errors)}
          cta={{ label: common("retry"), onClick: () => void retryPermissions() }}
        />
      ) : (
        <>
          {tabParam === "approvals" && approvalId && (
            <LinkedApproval
              key={approvalId}
              id={approvalId}
              runId={permissionsLoaded && canDecide ? searchParams.get("approvalRun") : null}
              onClose={() => {
                changeApproval(null);
                setUrlParam("approvalRun", null);
              }}
            />
          )}
          <Tabs
            value={showingCalls ? "runs" : tab}
            className="flex min-h-0 flex-1 flex-col"
            onValueChange={(next) => {
              // `null` for the default, so switching back to Runs leaves no
              // `?tab=runs` behind: an unset narrowing writes nothing on this
              // page, which is what makes a pasted link carry only what it
              // actually narrows.
              changeTab(next === "runs" ? null : next);
              // A focused run belongs to the tab that opened it. Left alone it
              // sat beside a queue it has nothing to do with, and below `lg`
              // it *replaced* the list - so the strip was live while every
              // tab's content stayed hidden and switching appeared to do
              // nothing at all (#934).
              runView.replace(null);
              // The slice belongs to the Spend tab in the same way.
              changeSpendFacet(null);
            }}
          >
            <TabsList className="shrink-0" data-tour="activity-overview">
              {/* Runs first: the page's main question is what ran. The queue
                  keeps its count badge, so what is waiting is visible from the
                  strip without opening it. */}
              <TabsTrigger value="runs" data-tour="activity-tab-runs">
                <Activity className="size-4 shrink-0" aria-hidden />
                {t("runs2")}
                {runCount > 0 && (
                  <TabCount isStale={runCountIsStale}>{runCount.toLocaleString(locale)}</TabCount>
                )}
              </TabsTrigger>
              {canOpenApprovals && (
                <TabsTrigger value="approvals" data-tour="activity-tab-approvals">
                  <ShieldCheck className="size-4 shrink-0" aria-hidden />
                  {t("approvals")}
                  {waiting > 0 && !queueIsWider && <TabCount>{waiting}</TabCount>}
                </TabsTrigger>
              )}
              <TabsTrigger value="spend" data-tour="activity-tab-spend">
                <Wallet className="size-4 shrink-0" aria-hidden />
                {t("spend")}
                {spent > 0 && (
                  <TabCount isStale={spendIsStale}>
                    {spend && hasPartialMonthSpend(spend) ? "≈ " : ""}
                    {money.format(spent, locale)}
                  </TabCount>
                )}
              </TabsTrigger>
            </TabsList>

            {/* Both panes fill the available viewport. Rows keep their natural
                height while the table's scroll region absorbs spare space. */}
            <div className="mt-2 flex min-h-0 flex-1 items-stretch gap-4">
              <div
                className={cn(
                  "flex min-h-0 min-w-0 flex-1 scrollbar-thin flex-col overflow-auto",
                  focusedRunId !== null && "hidden lg:flex",
                )}
                ref={listColumn}
              >
                {canOpenApprovals && (
                  <TabsContent
                    value="approvals"
                    data-tour="activity-approvals"
                    className="mt-0 min-h-0 flex-1 flex-col data-[state=active]:flex"
                  >
                    <div className="flex min-h-0 flex-1 flex-col gap-4">
                      {queueIsWider && (
                        <p className="text-muted-foreground px-1 text-sm">
                          {t("approvalsOfEveryGroup")}
                        </p>
                      )}
                      <WorkflowApprovalsCard />
                      <ApprovalsTab
                        period={period}
                        onFocusRun={focusRun}
                        periodControl={periodControl}
                        includeToolApprovals={canDecide}
                      />
                    </div>
                  </TabsContent>
                )}

                <TabsContent
                  value="runs"
                  data-tour="activity-runs"
                  className="mt-0 min-h-0 flex-1 flex-col data-[state=active]:flex"
                >
                  {canView && (
                    <div className="mb-3 flex shrink-0 flex-wrap gap-1">
                      {(["runs", "rag"] as const).map((view) => (
                        <Button
                          key={view}
                          size="sm"
                          variant={tab === view ? "secondary" : "ghost"}
                          aria-pressed={tab === view}
                          onClick={() => {
                            changeTab(view === "runs" ? null : view);
                            runView.replace(null);
                          }}
                        >
                          {view === "runs" ? t("rag.agentRuns") : t("rag.title")}
                        </Button>
                      ))}
                    </div>
                  )}
                  {showingCalls ? (
                    <RagActivityTab
                      key={JSON.stringify(range)}
                      periodControl={periodControl}
                      from={range.from}
                      to={range.to}
                    />
                  ) : (
                    <RunHistoryTab
                      periodControl={periodControl}
                      agentId={agentId}
                      period={period}
                      filters={filters}
                      onFiltersChange={changeFilters}
                      onAgentChange={(next) => {
                        changeAgent(next);
                        changeDelegated(null);
                      }}
                      platformWorkShown={platformWorkShown}
                      onPlatformWorkChange={showPlatformWork}
                      delegatedShown={delegatedShown}
                      onShowDelegated={() => changeDelegated(null)}
                      onFocusRun={focusRun}
                      focusedRunId={focusedRunId}
                      initialDurationSort={sortParam === "duration"}
                    />
                  )}
                </TabsContent>

                <TabsContent value="spend" data-tour="activity-spend" className="mt-0">
                  <SpendTab
                    period={period}
                    periodControl={periodControl}
                    groupId={groupId}
                    onGroupChange={(next) =>
                      changeFilters({ ...filters, groupId: next ?? DEFAULT_RUN_FILTERS.groupId })
                    }
                    facet={parseSpendFacet(spendFacet)}
                    // The default writes nothing, like every other choice in this address.
                    onFacetChange={(next) => changeSpendFacet(next === "agent" ? null : next)}
                  />
                </TabsContent>
              </div>

              {/* The panel belongs to the page rather than to one tab: a run row
                  and an approval row are both doors to the same view. `?run=`
                  still deep-links here - the page opens with it already out. */}
              {focusedRunId !== null && (
                <div className="h-full min-h-0 w-full shrink-0 lg:w-auto">
                  <RunDetailPanel runId={focusedRunId} onFocusRun={focusRun} />
                </div>
              )}
            </div>
          </Tabs>
        </>
      )}
    </div>
  );
}

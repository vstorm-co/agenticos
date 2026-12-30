"use client";

import { ChevronDown, ChevronRight, LayoutGrid } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { CardContext } from "@/components/dashboard/card-context";
import { DayOpener, useDayOpener } from "@/components/dashboard/day-opener";
import { DashboardEditor } from "@/components/dashboard/dashboard-editor";
import { DashboardLoading } from "@/components/dashboard/dashboard-loading";
import { DashboardStage, type StageHandle } from "@/components/dashboard/dashboard-stage";
import { GroupTitle } from "@/components/dashboard/group-title";
import { DashboardHeader } from "@/components/dashboard/me-header";
import { GroupStart, MeStart, OrgStart } from "@/components/dashboard/nothing-yet";
import { PeriodControl } from "@/components/dashboard/period-control";
import { ViewSwitcher } from "@/components/dashboard/view-switcher";
import { WIDGET_COMPONENTS } from "@/components/dashboard/widgets";
import { useConsolePresentation } from "@/components/settings/console-experience-provider";
import { EmptyState, ErrorState } from "@/components/states";
import { Button } from "@/components/ui";
import {
  useDashboardLayout,
  useDashboardPresets,
  useGroups,
  usePermissions,
  useUsageStats,
} from "@/hooks";
import { dashboardLayoutQuery } from "@/hooks/use-dashboard-layout";
import { usageStatsQuery } from "@/hooks/use-usage-stats";
import { useOrganizations, useRoomsEnabled } from "@/hooks/use-organizations";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import {
  ARRANGED_GRID_CLASS,
  DASHBOARD_VIEWS,
  GROUP_WIDGETS,
  isDivider,
  PHONE_FIRST,
  SPAN_CLASS,
  DEFAULT_LAYOUTS,
  visibleSections,
  type DashboardView,
  type LayoutItem,
} from "@/lib/dashboard/layouts";
import {
  formatPeriodParam,
  parsePeriodParam,
  resolvePreset,
  type Period,
} from "@/lib/dashboard/period";
import {
  flattenDefaultToItems,
  sanitizeEntries,
  sectionsFromItems,
  visibleItems,
  widgetCatalog,
  type StoredEntry,
} from "@/lib/dashboard/preference";
import { WIDGETS, type WidgetId } from "@/lib/dashboard/registry";
import { BAND_GAP, HEADING_GAP } from "@/lib/dashboard/system";
import { cn, setUrlParam } from "@/lib/utils";
import { useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";

/**
 * The role-aware dashboard, now arrangeable. Three layers decide what renders,
 * in this order and no other:
 *
 *   effective = the view's stored preference ?? the view's default   (DEFAULT_LAYOUTS)
 *   visible   = visibleSections(effective, can, isAppAdmin)   // the gate, last
 *
 * A person can reorder, widen, remove or add cards; the gate still runs last on
 * whatever they saved, so a preference can never reveal a widget they may not
 * see - a demotion drops it at render time rather than trusting the stored
 * layout. Nothing about a saved layout is trusted on read: an unknown widget id
 * is dropped and an unknown span falls back, both before the gate.
 *
 * The view, the group and the period live in the URL; the arrangement is the one
 * thing persisted, per user, organization and view.
 */
export default function DashboardPage() {
  const roomsEnabled = useRoomsEnabled();
  const t = useTranslations("dashboard");
  const common = useTranslations("common");
  const phone = usePhoneLayout();
  const { can, isAppAdmin, isLoading } = usePermissions();
  const presentation = useConsolePresentation();
  const configuredHome = presentation.dashboardDefault != null;
  const searchParams = useSearchParams();
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const { activeOrg } = useOrganizations();
  const { groups, isLoading: groupsLoading } = useGroups(activeOrgId ?? "");
  const viewParam = searchParams.get("view");
  const groupParam = searchParams.get("group");
  // Read on every view: an arrangement of the organization's view is what keeps
  // that view open to somebody whose role alone would not.
  const orgLayout = useDashboardLayout("org");
  // The views this reader may open, in the switcher's order. The organization's
  // asks for `runs:view` - or for an arrangement the person already saved, which
  // is theirs to keep reading - a group's for that and a group to read, and the
  // deployment's for the app admin flag. Their own is everybody's.
  const available = DASHBOARD_VIEWS.filter((option) => {
    if (option === "org")
      return can(Perm.runsView) || orgLayout.storedEntries !== null || configuredHome;
    if (option === "group") return can(Perm.runsView) && groups.length > 0;
    if (option === "deployment") return isAppAdmin;
    return true;
  });
  // A configured role layout becomes the landing view; otherwise retain the
  // personal greeting, activity and tips. Explicit view links still win.
  const fallbackView: DashboardView = configuredHome ? "org" : "me";
  const view: DashboardView = available.includes(viewParam as DashboardView)
    ? (viewParam as DashboardView)
    : fallbackView;
  const group = groups.find((entry) => entry.id === groupParam) ?? groups[0] ?? null;
  const viewSaved = useDashboardLayout(view);
  const { storedEntries, save, reset } = viewSaved;
  const layoutLoading = orgLayout.isLoading || viewSaved.isLoading;
  const layoutError = orgLayout.error ?? viewSaved.error;
  const { presets, savePreset, removePreset } = useDashboardPresets();
  const sourceEntries =
    storedEntries ?? (view === "org" ? (presentation.dashboardDefault ?? null) : null);
  const periodParam = searchParams.get("period");
  // My page and the deployment's have no period of their own: their cards say
  // what is there now, and count the last 30 days where they count at all.
  const timed = view === "org" || view === "group";
  const period = useMemo(() => parsePeriodParam(timed ? periodParam : null), [timed, periodParam]);
  const [editing, setEditing] = useState(false);
  const stage = useRef<StageHandle>(null);
  const queryClient = useQueryClient();
  useEffect(() => {
    // Back and Forward bring a page back as it was, with nothing to announce.
    const restore = () => stage.current?.still();
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, []);
  // Ephemeral collapse of a section on the page — the divider's saved `collapsed`
  // is the initial, and a click here folds or unfolds it for this visit only.
  const [collapseOverrides, setCollapseOverrides] = useState<Record<string, boolean>>({});
  // Overrides key on positional section ids (`custom-1`, …), so saving an edit or
  // applying a preset renumbers the sections and a leftover override would fold a
  // different one. A new `storedEntries` identity is exactly that renumbering, so
  // reset the map with it — during render, the pattern React recommends over an
  // effect for state that follows a changing value.
  const [overridesFor, setOverridesFor] = useState({ view, sourceEntries });
  if (overridesFor.view !== view || overridesFor.sourceEntries !== sourceEntries) {
    setOverridesFor({ view, sourceEntries });
    setCollapseOverrides({});
  }
  // Whether anything ever ran here, asked over the same 30 days the page opens
  // on, so it is the cards' own request. Only an arrangement nobody made gives
  // way to the page that says how to begin.
  const arranged = sourceEntries !== null || view === "deployment";
  const start = useMemo(() => resolvePreset("30d"), []);
  const ever = useUsageStats(start, {
    scope: view === "me" ? "own" : "org",
    enabled:
      !isLoading &&
      !layoutLoading &&
      !arranged &&
      can(view === "me" ? Perm.agentsRun : Perm.runsView),
    filter: view === "group" && group ? { groupId: group.id } : undefined,
  });
  const undecided = !arranged && (ever.isLoading || ever.isStale);
  const nothingYet =
    !arranged && ever.usage !== null && !ever.usage.first_run_at && ever.usage.total_runs === 0;

  // The day's first look at one's own page starts with the one thing that waits for it.
  const reading = isLoading || layoutLoading || presentation.pending;
  const opener = useDayOpener(
    !reading && !undecided && !nothingYet && view === "me" && viewParam === null,
  );

  // can() answers false while permissions load; filtering the cards by
  // that would flash a viewer-shaped page at a steward. Wait for the saved
  // arrangement too: unknown is not the same as choosing the default, and
  // mounting that default first also starts requests for widgets being hidden.
  // A link to a group's view waits for the groups too: deciding without them
  // would open the organization's view for a moment and ask all of its
  // questions unnarrowed before the group arrived.
  if (layoutError || presentation.problem)
    return (
      <ErrorState
        cta={{
          label: common("retry"),
          onClick: () => {
            orgLayout.refetch();
            viewSaved.refetch();
            if (presentation.problem) presentation.retry();
          },
        }}
      />
    );
  const widen = {
    onWiden: timed ? () => changePeriod(resolvePreset("90d")) : undefined,
  };
  const panelKey = `${view}:${view === "group" ? (group?.id ?? "") : ""}`;

  const changePeriod = (next: Period) => {
    setUrlParam("period", formatPeriodParam(next));
  };
  const changeView = (next: DashboardView) => {
    if (next !== view) stage.current?.pick();
    setUrlParam("view", next === fallbackView ? null : next);
  };
  /** Reads what decides a view's page as somebody reaches for its tab. */
  const prepareView = (next: DashboardView) => {
    void queryClient.prefetchQuery(dashboardLayoutQuery(activeOrgId, next));
    if (next !== "deployment" && can(next === "me" ? Perm.agentsRun : Perm.runsView))
      void queryClient.prefetchQuery(
        usageStatsQuery(
          start,
          next === "me" ? "own" : "org",
          next === "group" && group ? { groupId: group.id } : undefined,
        ),
      );
  };
  const changeGroup = (next: string) => {
    if (next !== group?.id) stage.current?.pick();
    setUrlParam("group", next);
  };

  const title =
    view === "org" ? (
      activeOrg?.name
    ) : view === "group" && group ? (
      <GroupTitle group={group} groups={groups} onChange={changeGroup} />
    ) : view === "deployment" ? (
      t("views.deployment.title")
    ) : undefined;
  const titleName =
    view === "org"
      ? activeOrg?.name
      : view === "group"
        ? group?.name
        : view === "deployment"
          ? t("views.deployment.title")
          : undefined;
  const settling = reading || (viewParam === "group" && groupsLoading);

  const waiting = settling || undecided;

  // What this view may hold at all, before anybody's permissions: Rooms while
  // the organization has them, and in a group's view only what narrows to it.
  const fits = (widget: WidgetId) =>
    (roomsEnabled || widget !== "rooms") && (view !== "group" || GROUP_WIDGETS.has(widget));
  const effective =
    sourceEntries === null
      ? DEFAULT_LAYOUTS[view]
      : sectionsFromItems(sanitizeEntries(sourceEntries));
  const visible = visibleSections(effective, can, isAppAdmin)
    .map((section) => ({
      ...section,
      entries: section.entries.filter((entry) => fits(entry.widget)),
    }))
    .filter((section) => section.entries.length > 0);

  const saveLayout = async (entries: StoredEntry[]): Promise<boolean> => {
    try {
      const next = [...entries];
      if (!roomsEnabled) {
        // Keep the Rooms card's place, options included, while the
        // organization has rooms off: it was not on the screen to be removed.
        for (const [index, entry] of (sourceEntries ?? []).entries()) {
          if (entry.widget === "rooms") next.splice(index, 0, entry);
        }
      }
      await save(next);
      setEditing(false);
      return true;
    } catch {
      toast.error(t("edit.saveFailed"));
      return false;
    }
  };
  const resetLayout = async () => {
    try {
      if (storedEntries !== null) await reset();
      setEditing(false);
    } catch {
      toast.error(t("edit.resetFailed"));
    }
  };
  /** A stored arrangement as this reader may arrange it: their cards only. */
  const draftOf = (entries: StoredEntry[]): LayoutItem[] =>
    visibleItems(sanitizeEntries(entries), can, isAppAdmin).filter(
      (item) => isDivider(item) || fits(item.widget),
    );
  const orgDefault = view === "org" ? (presentation.dashboardDefault ?? null) : null;
  const defaultItems =
    orgDefault !== null
      ? draftOf(orgDefault)
      : flattenDefaultToItems(
          visibleSections(DEFAULT_LAYOUTS[view], can, isAppAdmin).map((section) => ({
            ...section,
            entries: section.entries.filter((entry) => fits(entry.widget)),
          })),
        );

  if (editing && !settling) {
    return (
      <DashboardEditor
        view={t(`views.${view}.label`)}
        initialEntries={sourceEntries !== null ? draftOf(sourceEntries) : defaultItems}
        defaultEntries={defaultItems}
        catalog={widgetCatalog(can, isAppAdmin).filter((widget) => fits(widget.id))}
        period={period}
        presets={presets}
        draftOf={draftOf}
        onSave={saveLayout}
        onReset={resetLayout}
        onCancel={() => setEditing(false)}
        onSaveAsPreset={async (name, entries) => {
          await savePreset(name, entries);
        }}
        onDeletePreset={removePreset}
      />
    );
  }

  const customize = (
    <Button
      variant="outline"
      size="sm"
      data-tour="dashboard-customize"
      className="h-9 gap-2 max-md:h-12 max-md:w-full max-md:rounded-full"
      onClick={() => setEditing(true)}
    >
      <LayoutGrid className="size-4" aria-hidden />
      {t("edit.customize")}
    </Button>
  );
  const periodMenu = timed ? (
    <div data-soft-title>
      <PeriodControl period={period} onChange={changePeriod} variant="menu" />
    </div>
  ) : null;
  const tabs = (
    <ViewSwitcher
      views={available}
      view={view}
      onViewChange={changeView}
      onViewIntent={prepareView}
    />
  );

  const first = sourceEntries === null ? PHONE_FIRST[view] : undefined;
  const bands = (
    <div className={BAND_GAP}>
      {visible.map((section) => {
        const heading = section.title?.trim() || null;
        const collapsed =
          section.id in collapseOverrides ? collapseOverrides[section.id] : !!section.collapsed;
        const toggleCollapsed = () =>
          setCollapseOverrides((current) => ({ ...current, [section.id]: !collapsed }));
        return (
          <section key={section.id}>
            {heading ? (
              <h2 data-soft-part>
                <button
                  type="button"
                  onClick={toggleCollapsed}
                  aria-expanded={!collapsed}
                  aria-label={
                    collapsed
                      ? t("edit.expand", { title: heading })
                      : t("edit.collapse", { title: heading })
                  }
                  className="focus-visible:ring-ring touch:min-h-11 flex min-h-5 w-full min-w-0 items-center gap-2 rounded-sm text-start focus-visible:ring-2"
                >
                  {collapsed ? (
                    <ChevronRight className="size-4 shrink-0" aria-hidden />
                  ) : (
                    <ChevronDown className="size-4 shrink-0" aria-hidden />
                  )}
                  <span className="truncate text-sm font-semibold">{heading}</span>
                </button>
              </h2>
            ) : null}
            {collapsed ? null : (
              <div className={cn("rise-in", ARRANGED_GRID_CLASS, heading && HEADING_GAP)}>
                {section.entries.map((entry, index) => {
                  const Widget = WIDGET_COMPONENTS[entry.widget];
                  return (
                    <div
                      key={`${entry.widget}-${index}`}
                      className={cn(
                        "min-w-0",
                        SPAN_CLASS[entry.span],
                        entry.widget === first && "max-lg:order-first",
                      )}
                    >
                      <Widget
                        title={t(`widgets.${entry.widget}.title`)}
                        // A card pinning its own window gets that one; every
                        // other card follows the page's filter. Resolved here
                        // rather than inside the widget, so a widget never has
                        // to know which of the two it was handed - and so the
                        // preset is resolved once against one "today".
                        period={
                          entry.options?.period ? resolvePreset(entry.options.period) : period
                        }
                        seeAll={WIDGETS[entry.widget].seeAll}
                        // The group view narrows every card to its group; the
                        // saved options never carry one.
                        options={
                          view === "group" && group !== null
                            ? { ...entry.options, groupId: group.id }
                            : entry.options
                        }
                      />
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        );
      })}
    </div>
  );

  return (
    <div data-steady-width className="flex min-h-0 flex-1 flex-col">
      <DashboardHeader
        title={title}
        name={titleName}
        actions={
          phone ? (
            <div data-phone-period>{periodMenu}</div>
          ) : (
            // Only what every view has stands right of the tabs, and it stays while
            // the page loads: switching views must not move the tabs. Out of room,
            // the period goes under them.
            <div
              data-tour="dashboard-filters"
              className="flex flex-wrap-reverse items-center justify-end gap-2"
            >
              {periodMenu}
              <div className="flex items-center gap-2">
                {tabs}
                {customize}
              </div>
            </div>
          )
        }
      />
      {phone ? (
        <div data-tour="dashboard-filters" className="mb-4 empty:hidden">
          {tabs}
        </div>
      ) : null}
      <DashboardStage
        ref={stage}
        id={waiting ? `${panelKey}:loading` : opener.opening ? `${panelKey}:opener` : panelKey}
      >
        {waiting ? (
          <DashboardLoading sections={settling ? DEFAULT_LAYOUTS[view] : visible} />
        ) : opener.opening ? (
          <DayOpener fallback={<DashboardLoading sections={visible} />} onClose={opener.close} />
        ) : (
          <CardContext value={widen}>
            <div className="flex flex-1 flex-col gap-4" data-dashboard-view={view}>
              {nothingYet && view === "me" ? (
                <MeStart period={period} />
              ) : nothingYet && view === "org" && activeOrgId ? (
                <OrgStart orgId={activeOrgId} />
              ) : nothingYet && view === "group" && activeOrgId && group ? (
                <GroupStart orgId={activeOrgId} group={group} />
              ) : visible.length === 0 ? (
                <EmptyState
                  icon={LayoutGrid}
                  title={t("edit.emptyTitle")}
                  cta={{ label: t("edit.customize"), onClick: () => setEditing(true) }}
                  secondaryCta={
                    storedEntries !== null
                      ? { label: t("edit.reset"), onClick: () => void resetLayout() }
                      : undefined
                  }
                />
              ) : (
                bands
              )}
              {phone ? <div data-soft-part>{customize}</div> : null}
            </div>
          </CardContext>
        )}
      </DashboardStage>
    </div>
  );
}

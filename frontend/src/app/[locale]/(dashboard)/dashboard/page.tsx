"use client";

import { useRoomsEnabled } from "@/hooks/use-organizations";
import { type CSSProperties, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { ChevronDown, ChevronRight, LayoutGrid, MessageSquarePlus } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Spinner } from "@/components/ui/spinner";
import { useStart } from "@/hooks/use-start";
import { useSuggestions } from "@/hooks/use-suggestions";
import { DashboardEditor } from "@/components/dashboard/dashboard-editor";
import { DashboardPresetMenu } from "@/components/dashboard/dashboard-preset-menu";
import { PeriodControl } from "@/components/dashboard/period-control";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { DashboardHeader, MeHeader } from "@/components/dashboard/me-header";
import { MeOpening } from "@/components/dashboard/me-opening";
import { PageHeader } from "@/components/dashboard/page-header";
import { DiscoverTips } from "@/components/dashboard/discover-tips";
import { QuietGroup } from "@/components/dashboard/quiet-group";
import { StartChecklist } from "@/components/dashboard/start-checklist";
import { ViewSwitcher } from "@/components/dashboard/view-switcher";
import { WIDGET_COMPONENTS } from "@/components/dashboard/widgets";
import { MySummaryWidget } from "@/components/dashboard/widgets/my-summary";
import { RECENT_VISUALS_SHOWN } from "@/components/dashboard/widgets/recent-visuals";
import { useRecentVisuals } from "@/hooks/use-recent-visuals";
import { Button } from "@/components/ui";
import { useConsolePresentation } from "@/components/settings/console-experience-provider";
import { ErrorState, EmptyState } from "@/components/states";
import {
  useDashboardLayout,
  useDashboardPresets,
  useGroups,
  usePermissions,
  useUsageStats,
} from "@/hooks";
import type { DashboardPreset } from "@/lib/dashboard-preset-api";
import { useOrgStore } from "@/stores";
import {
  ARRANGED_GRID_CLASS,
  isDivider,
  resolveAudience,
  ROW_CLASS,
  SPAN_CLASS,
  viewLayout,
  visibleSections,
  DASHBOARD_VIEWS,
  type DashboardView,
  type SectionDef,
} from "@/lib/dashboard/layouts";
import {
  flattenDefaultToItems,
  resolveEffectiveLayout,
  sanitizeEntries,
  toStored,
  visibleItems,
  widgetCatalog,
  type StoredEntry,
} from "@/lib/dashboard/preference";
import {
  formatPeriodParam,
  parsePeriodParam,
  resolvePreset,
  type Period,
} from "@/lib/dashboard/period";
import { BAND_GAP, HEADING_GAP } from "@/lib/dashboard/system";
import { sectionLabel } from "@/lib/dashboard/sections";
import { accentDecoration, isAccentColour, WIDGETS } from "@/lib/dashboard/registry";
import { ROUTES } from "@/lib/constants";
import { cn, setUrlParam } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import styles from "./dashboard.module.css";

/**
 * The role-aware dashboard, now arrangeable. Three layers decide what renders,
 * in this order and no other:
 *
 *   effective = stored preference ?? audience default   (resolveEffectiveLayout)
 *   visible   = visibleSections(effective, can, isAppAdmin)   // the gate, last
 *
 * A person can reorder, hide, resize or add cards; the gate still runs last on
 * whatever they saved, so a preference can never reveal a widget they may not
 * see - a demotion drops it at render time rather than trusting the stored
 * layout. Nothing about a saved layout is trusted on read: an unknown widget id
 * is dropped and an unknown span falls back, both before the gate.
 *
 * The period and sections filters live in the URL; the arrangement is the one
 * thing persisted, per user and per organization.
 */
export default function DashboardPage() {
  const roomsEnabled = useRoomsEnabled();
  const t = useTranslations("dashboard");
  const common = useTranslations("common");
  const tNav = useTranslations("nav");
  const phone = usePhoneLayout();
  const { can, role, isAppAdmin, isLoading } = usePermissions();
  const {
    storedEntries,
    isLoading: layoutLoading,
    error: layoutError,
    refetch: retryLayout,
    save,
    reset,
  } = useDashboardLayout();
  const presentation = useConsolePresentation();
  const sourceEntries = storedEntries ?? presentation.dashboardDefault ?? null;
  const configuredHome = presentation.dashboardDefault != null;
  const searchParams = useSearchParams();
  const periodParam = searchParams.get("period");
  const period = useMemo(() => parsePeriodParam(periodParam), [periodParam]);
  const [editing, setEditing] = useState(false);
  const [animatedPanel, setAnimatedPanel] = useState<{
    key: string;
    direction: "forward" | "back";
  } | null>(null);
  useEffect(() => {
    const restore = () => setAnimatedPanel(null);
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, []);
  // Whether edit mode opened on a blank grid ("New blank layout") rather than on
  // the current arrangement. Composing from nothing and saving under a name is
  // how a person builds a preset that shares no cards with what they see today.
  const [startBlank, setStartBlank] = useState(false);
  // Ephemeral collapse of a section on the page — the divider's saved `collapsed`
  // is the initial, and a click here folds or unfolds it for this visit only.
  const [collapseOverrides, setCollapseOverrides] = useState<Record<string, boolean>>({});
  // Overrides key on positional section ids (`custom-1`, …), so saving an edit or
  // applying a preset renumbers the sections and a leftover override would fold a
  // different one. A new `storedEntries` identity is exactly that renumbering, so
  // reset the map with it — during render, the pattern React recommends over an
  // effect for state that follows a changing value.
  const [overridesFor, setOverridesFor] = useState(sourceEntries);
  if (overridesFor !== sourceEntries) {
    setOverridesFor(sourceEntries);
    setCollapseOverrides({});
  }
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const { groups, isLoading: groupsLoading } = useGroups(activeOrgId ?? "");
  const viewParam = searchParams.get("view");
  const { presets, savePreset, removePreset } = useDashboardPresets(viewParam === "org");
  const groupParam = searchParams.get("group");
  const personal = (viewParam === null && !configuredHome) || viewParam === "me";
  const start = useStart(personal);
  const briefing = useSuggestions(personal && can(Perm.agentsRun));
  // The same question the summary card asks, so it is one request: a person
  // with nothing run yet sees what the product does before empty figures.
  const own = useUsageStats(
    { from: period.from, to: period.to },
    { scope: "own", enabled: personal && can(Perm.agentsRun) },
  );
  const nothingRunYet = own.usage !== null && own.usage.total_runs === 0;
  // The same question the Recent visuals card asks. Until something has been
  // drawn the card is left out: empty, it was 600px saying so at the foot of Me.
  const visuals = useRecentVisuals(RECENT_VISUALS_SHOWN, personal);
  const noVisuals = !visuals.error && visuals.visuals.length === 0;
  const openingLoading =
    personal &&
    ((activeOrgId !== null && start.isLoading) || (can(Perm.agentsRun) && briefing.isLoading));

  // can() answers false while permissions load; resolving the audience from
  // that would flash a viewer-shaped page at a steward. Wait for the saved
  // arrangement too: unknown is not the same as choosing the default, and
  // mounting that default first also starts requests for widgets being hidden.
  // A link to a group's view waits for the groups too: deciding without them
  // would open the organization's view for a moment and ask all of its
  // questions unnarrowed before the group arrived.
  // Retain the header instance so resolving the layout does not close page help.
  if (layoutError || presentation.problem)
    return (
      <ErrorState
        cta={{
          label: common("retry"),
          onClick: () => {
            retryLayout();
            if (presentation.problem) presentation.retry();
          },
        }}
      />
    );
  if (
    isLoading ||
    layoutLoading ||
    presentation.pending ||
    (viewParam === "group" && groupsLoading)
  ) {
    return (
      <div className="space-y-4">
        {personal ? (
          <MeHeader period={period} canRun={!isLoading && can(Perm.agentsRun)} />
        ) : (
          <DashboardHeader description={t("views.me.description")} />
        )}
        <div className="flex min-h-56 items-center justify-center">
          <div role="status" aria-busy="true" aria-label={t("states.loading")}>
            <Spinner className="text-muted-foreground size-5" aria-hidden />
          </div>
        </div>
      </div>
    );
  }

  const audience = resolveAudience(role, isAppAdmin);
  const isCustom = storedEntries !== null;

  // The views this reader may open, in the switcher's order. The organization's
  // asks for `runs:view` - or for an arrangement the person already saved, which
  // is theirs to keep reading - a group's for that and a group to read, and the
  // deployment's for the app admin flag. Their own is everybody's.
  const available = DASHBOARD_VIEWS.filter((option) => {
    if (option === "org") return can(Perm.runsView) || isCustom || configuredHome;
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
  const panelKey = `${view}:${view === "group" ? (group?.id ?? "") : ""}`;
  const arrangeable = view === "org";

  const effective = arrangeable
    ? resolveEffectiveLayout(audience, sourceEntries)
    : viewLayout(view, audience);
  const allowedSections = visibleSections(effective, can, isAppAdmin);
  const visible = roomsEnabled
    ? allowedSections
    : allowedSections
        .map((section) => ({
          ...section,
          entries: section.entries.filter((entry) => entry.widget !== "rooms"),
        }))
        .filter((section) => section.entries.length > 0);

  const changePeriod = (next: Period) => {
    setUrlParam("period", formatPeriodParam(next));
  };
  const changeView = (next: DashboardView) => {
    if (next !== view)
      setAnimatedPanel({
        key: `${next}:${next === "group" ? (group?.id ?? "") : ""}`,
        direction: available.indexOf(next) > available.indexOf(view) ? "forward" : "back",
      });
    setUrlParam("view", next === fallbackView ? null : next);
  };
  const changeGroup = (next: string) => {
    if (next !== group?.id)
      setAnimatedPanel({
        key: `group:${next}`,
        direction:
          groups.findIndex((entry) => entry.id === next) >
          groups.findIndex((entry) => entry.id === group?.id)
            ? "forward"
            : "back",
      });
    setUrlParam("group", next);
  };

  const handleSave = async (entries: StoredEntry[]): Promise<boolean> => {
    try {
      // Keep a temporarily hidden Rooms placement when the rest of the layout is edited.
      const next = [...entries];
      if (!roomsEnabled) {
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
  const handleReset = async () => {
    try {
      await reset();
      setEditing(false);
    } catch {
      toast.error(t("edit.resetFailed"));
    }
  };
  // Applying a preset is a save of its entries, so the gate still runs last on
  // whatever it named - a preset can no more reveal a forbidden widget than a
  // hand-arranged layout can. The entries are sanitized first for the same
  // reason a saved layout is on read: a preset kept from before a widget was
  // retired would otherwise 422 the whole apply against the strict write
  // validator, where sanitizing drops the unknown id and applies the rest.
  const handleApplyPreset = async (preset: DashboardPreset) => {
    try {
      await save(toStored(sanitizeEntries(preset.entries)));
    } catch {
      toast.error(t("presets.applyFailed"));
    }
  };
  const handleSaveAsPreset = async (name: string, entries: StoredEntry[]) => {
    await savePreset(name, entries);
  };
  const openEditor = (blank: boolean) => {
    setStartBlank(blank);
    setEditing(true);
  };

  const resolveSectionTitle = (section: SectionDef): string => sectionLabel(section, t);

  // The editor works on a flat item list. A custom arrangement carries its own
  // dividers, so it is fed the sanitized, gated items directly rather than the
  // section-grouped layout (which would drop the dividers on the way in); an
  // audience default is flattened into dividers-plus-cards so its curated
  // sections arrive as real, editable headings a person can rename and recolour.
  const initialItems = startBlank
    ? []
    : sourceEntries !== null
      ? visibleItems(sanitizeEntries(sourceEntries), can, isAppAdmin).filter(
          (item) => roomsEnabled || isDivider(item) || item.widget !== "rooms",
        )
      : flattenDefaultToItems(visible, resolveSectionTitle);

  if (editing) {
    return (
      <div className="space-y-4">
        {/* The page's one name, the sidebar's: "Dashboard" here read as
            another page, and the controls explain themselves. */}
        <PageHeader title={tNav("dashboard")} />
        <DashboardEditor
          initialEntries={initialItems}
          catalog={widgetCatalog(can, isAppAdmin).filter(
            (widget) => roomsEnabled || widget.id !== "rooms",
          )}
          period={period}
          onSave={handleSave}
          onCancel={() => setEditing(false)}
          onReset={handleReset}
          onSaveAsPreset={handleSaveAsPreset}
          startedBlank={startBlank}
        />
      </div>
    );
  }

  // The arrange controls, then the page's one primary action - the position
  // every other page in the product puts its primary in (`New agent` on
  // Agents, `New collection` on Knowledge bases).
  const presetActions = {
    presets,
    isCustom,
    onApply: handleApplyPreset,
    onUseDefault: handleReset,
    onNewBlank: () => openEditor(true),
    onDelete: removePreset,
  };
  // Customize, with the saved layouts behind its own chevron: one control for
  // arranging the page rather than two buttons side by side.
  const arrangeActions =
    !phone && arrangeable ? (
      <div
        data-tour="dashboard-customize"
        data-split-button
        className="inline-flex items-stretch [&>button:first-child]:rounded-r-none [&>button:first-child]:border-r-0"
      >
        <Button
          variant="outline"
          size="sm"
          className="h-9 gap-1.5"
          onClick={() => openEditor(false)}
        >
          <LayoutGrid className="size-4" aria-hidden />
          {t("edit.customize")}
        </Button>
        <DashboardPresetMenu {...presetActions} />
      </div>
    ) : null;

  const headerActions = !phone && (
    // Wrapping, because three buttons are wider than a phone (#2075).
    <div className="flex flex-wrap items-center gap-2">
      {can(Perm.agentsRun) ? (
        <Button asChild className="gap-1.5">
          <Link href={ROUTES.CHAT}>
            <MessageSquarePlus className="size-4" aria-hidden />
            <span>{t("actions.newChat")}</span>
          </Link>
        </Button>
      ) : null}
    </div>
  );

  const sections = visible;

  const personalSummary =
    view === "me"
      ? sections
          .flatMap((section) => section.entries)
          .find((entry) => entry.widget === "my-summary")
      : undefined;

  const bandSections =
    view === "me"
      ? sections
          .map((section) => ({
            ...section,
            entries: section.entries.filter(
              (entry) =>
                !(personalSummary && entry.widget === "my-summary") &&
                !(noVisuals && entry.widget === "recent-visuals"),
            ),
          }))
          .filter((section) => section.entries.length > 0)
      : sections;

  const bands = (
    <div className={cn(BAND_GAP, "mt-6")}>
      {bandSections.map((section) => {
        // A custom divider carries the person's own caption (`title`) and an
        // accent; the curated defaults carry a translated `titleKey` and no
        // colour. Neutral is the absence of an accent — rendered plain, like a
        // default section — so only a real colour (a preset or a custom hex)
        // tints the band, carried on `--dash-solid` by the decoration.
        const heading = sectionLabel(section, t) || null;
        const coloured = isAccentColour(section.accent);
        const decoration = coloured ? accentDecoration(section.accent as string) : null;
        const collapsed =
          section.id in collapseOverrides ? collapseOverrides[section.id] : !!section.collapsed;
        const toggleCollapsed = () =>
          setCollapseOverrides((current) => ({ ...current, [section.id]: !collapsed }));
        return (
          <section
            key={section.id}
            className={cn(coloured && "dash-section-accent p-4", decoration?.className)}
            style={decoration?.style as CSSProperties | undefined}
          >
            {/* A band label, not a title. A section heading set at the same
                  size and weight as the card titles under it gave the page two
                  levels where it has three, so nothing marked where one band
                  ended and the next began - a mono kicker is the level
                  between. */}
            {heading ? (
              <h2>
                <button
                  type="button"
                  onClick={toggleCollapsed}
                  aria-expanded={!collapsed}
                  aria-label={
                    collapsed
                      ? t("edit.expand", { title: heading })
                      : t("edit.collapse", { title: heading })
                  }
                  className="text-muted-foreground hover:text-foreground focus-visible:ring-ring touch:min-h-11 flex min-h-5 w-full min-w-0 items-center gap-2 rounded-sm text-start focus-visible:ring-2"
                >
                  {collapsed ? (
                    <ChevronRight className="size-4 shrink-0" aria-hidden />
                  ) : (
                    <ChevronDown className="size-4 shrink-0" aria-hidden />
                  )}
                  {coloured ? (
                    <span className="dash-swatch size-2.5 shrink-0 rounded-full" aria-hidden />
                  ) : null}
                  <span className="truncate font-mono text-xs font-medium tracking-[0.1em] uppercase">
                    {heading}
                  </span>
                  <span className="bg-border h-px min-w-6 flex-1" aria-hidden />
                </button>
              </h2>
            ) : null}
            {collapsed ? null : (
              <div className={cn("rise-in", ARRANGED_GRID_CLASS, heading && HEADING_GAP)}>
                {section.entries.map((entry, index) => {
                  const Widget = WIDGET_COMPONENTS[entry.widget];
                  // Width and height, both from the placement. The shipped
                  // default carries a height on every card now - it is a page
                  // somebody arranged - so this is the same grid an arranged
                  // layout renders in and the editor previews. A placement
                  // predating heights falls back to the widget's own.
                  const cell = `${SPAN_CLASS[entry.span]} ${ROW_CLASS[entry.rows ?? WIDGETS[entry.widget].defaultRows]}`;
                  return (
                    <div
                      key={`${entry.widget}-${index}`}
                      className={cn(cell, coloured && "dash-tile-accent")}
                    >
                      <Widget
                        title={t(entry.titleKey ?? `widgets.${entry.widget}.title`)}
                        hint={t(`widgets.${entry.widget}.description`)}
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
    <div className="flex min-h-0 flex-1 flex-col">
      {view === "me" ? (
        <MeHeader period={period} canRun={can(Perm.agentsRun)} actions={headerActions} />
      ) : (
        <DashboardHeader description={t(`views.${view}.description`)} actions={headerActions} />
      )}
      {phone && (
        <div
          data-tour="dashboard-filters"
          className="fixed end-[var(--phone-dock-end)] bottom-[var(--phone-dock-bottom)] z-25 max-w-[calc(100vw-2rem)]"
        >
          <PeriodControl period={period} onChange={changePeriod} variant="menu" />
        </div>
      )}
      <ViewSwitcher
        views={available}
        view={view}
        onViewChange={changeView}
        groups={groups}
        groupId={group?.id ?? null}
        onGroupChange={changeGroup}
        actions={
          !phone && (
            <div className="flex flex-wrap items-center gap-2">
              <div data-tour="dashboard-filters">
                <PeriodControl period={period} onChange={changePeriod} variant="menu" />
              </div>
              {arrangeActions}
            </div>
          )
        }
      />
      <div
        key={panelKey}
        className={cn(styles.panel, "flex flex-1 flex-col gap-6 [&>*]:mt-0")}
        // Only an explicit scope change enters; arriving at the dashboard or
        // restoring its URL must not animate the whole working surface.
        data-state={animatedPanel?.key === panelKey ? "active" : undefined}
        data-direction={animatedPanel?.key === panelKey ? animatedPanel.direction : undefined}
        data-dashboard-view={view}
        onAnimationEnd={(event) => {
          if (event.target === event.currentTarget) setAnimatedPanel(null);
        }}
      >
        {visible.length === 0 ? (
          <EmptyState
            icon={LayoutGrid}
            title={t("edit.emptyTitle")}
            description={phone ? undefined : t("edit.emptyDescription")}
            cta={
              phone ? undefined : { label: t("edit.customize"), onClick: () => openEditor(false) }
            }
            secondaryCta={isCustom ? { label: t("edit.reset"), onClick: handleReset } : undefined}
          />
        ) : (
          <>
            {/* Setting the organization up belongs where somebody acts on it - their
          own view or the organization's - not beside a group's or the host's
          numbers. */}
            {activeOrgId && view === "org" && <StartChecklist orgId={activeOrgId} />}
            {view === "me" && nothingRunYet && <DiscoverTips />}
            {personalSummary && (
              <div className="min-h-40">
                <MySummaryWidget
                  title={t(personalSummary.titleKey ?? "widgets.my-summary.title")}
                  hint={t("widgets.my-summary.description")}
                  period={
                    personalSummary.options?.period
                      ? resolvePreset(personalSummary.options.period)
                      : period
                  }
                  options={personalSummary.options}
                  seeAll={WIDGETS["my-summary"].seeAll}
                />
              </div>
            )}
            {view === "me" && (
              <MeOpening orgId={activeOrgId} period={period} pending={openingLoading} />
            )}
            {view === "me" && !nothingRunYet && <DiscoverTips />}
            {/* The bands own a rhythm of their own, four times the gap between two
          cards, which is what makes a band read as a band. The header and the
          control strip stays 16px above the first surface; the panel owns
          24px between its rendered children, even when an optional one disappears. */}
            {view === "group" && group !== null ? (
              <QuietGroup
                group={group}
                period={period}
                onWiden={
                  period.preset === "90d" ? undefined : () => changePeriod(resolvePreset("90d"))
                }
              >
                {bands}
              </QuietGroup>
            ) : (
              bands
            )}
          </>
        )}
      </div>
    </div>
  );
}

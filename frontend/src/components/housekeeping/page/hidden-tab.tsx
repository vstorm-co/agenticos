"use client";

import { useState, type ReactNode } from "react";
import { Bell, EyeOff, ShieldCheck } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { SEGMENTED_CLASS, segment } from "@/components/dashboard/segmented";
import { typeHref } from "@/components/dashboard/widgets/housekeeping-links";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { TabCount } from "@/components/ui";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SearchInput } from "@/components/ui/list-controls";
import { useHiddenAndKept, useHousekeepingDecisions } from "@/hooks/use-housekeeping-findings";
import { useTenantId } from "@/hooks/use-organizations";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type {
  HousekeepingFinding,
  HousekeepingKeep,
  HousekeepingMute,
  HousekeepingOwner,
} from "@/lib/housekeeping-api";
import { formatDate } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import { FindingEvidence } from "../finding-badge";
import { PlannedActionBadge } from "../planned-pause";
import { useStopKeeping } from "../stop-keeping";
import { type CardOpening, ResourceCard } from "./finding-card";
import { ReportOrder } from "./report-order";
import type { IdentifiedResource } from "./resource-identity";
import { itemRef, type ItemRef } from "./tabs";

const STATES = ["all", "snoozed", "muted", "kept"] as const;

type State = (typeof STATES)[number];

/** One card of the tab: what was set aside, and how. */
type Item =
  | { state: "snoozed"; key: string; resource: HiddenResource; finding: HousekeepingFinding }
  | { state: "muted"; key: string; resource: HiddenResource; mute: HousekeepingMute }
  | { state: "kept"; key: string; resource: HiddenResource; keep: HousekeepingKeep };

/**
 * The Hidden and kept tab: the suggestions the reader snoozed, the resources they
 * chose never to be reminded about, and the keeps on what they may act on, as cards
 * with the one action that undoes each, filtered by state and searched by name.
 */
export function HiddenTab({
  selected = null,
  onOpen,
  onOrder,
}: {
  /** The `<type>:<id>` open in the detail panel. */
  selected?: string | null;
  onOpen?: (ref: ItemRef) => void;
  /** The cards shown, in order, and the list's title, for the panel to step through. */
  onOrder?: (refs: string[], title: string) => void;
} = {}) {
  const t = useTranslations("housekeeping.page.hidden");
  const tPage = useTranslations("housekeeping.page");
  const tc = useTranslations("common");
  const { snoozed, muted, kept, isLoading, error, refetch } = useHiddenAndKept();
  const [state, setState] = useState<State>("all");
  const [query, setQuery] = useState("");

  if (isLoading) return <LoadingState variant="skeleton-list" rows={3} />;
  if (error)
    return (
      <ErrorState description={t("loadFailed")} cta={{ label: tc("retry"), onClick: refetch }} />
    );
  const items: Item[] = [
    ...snoozed.map((finding) => ({
      state: "snoozed" as const,
      key: finding.id,
      resource: finding,
      finding,
    })),
    ...muted.map((mute) => ({
      state: "muted" as const,
      key: `${mute.resource_type}:${mute.resource_id}`,
      resource: mute,
      mute,
    })),
    ...kept.map((keep) => ({
      state: "kept" as const,
      key: keep.id,
      resource: { ...keep, resource_name: keep.resource_name ?? "" },
      keep,
    })),
  ];
  if (items.length === 0)
    return <EmptyState icon={EyeOff} title={t("empty")} description={t("emptyHint")} />;
  const counts: Record<State, number> = {
    all: items.length,
    snoozed: snoozed.length,
    muted: muted.length,
    kept: kept.length,
  };
  const needle = query.trim().toLowerCase();
  const shown = items.filter(
    (item) =>
      (state === "all" || item.state === state) &&
      (needle === "" || item.resource.resource_name.toLowerCase().includes(needle)),
  );
  const owners = new Set(shown.map((item) => item.resource.owner?.user_id ?? null));
  return (
    <>
      <ReportOrder
        refs={[
          ...new Set(
            shown.map((item) => itemRef(item.resource.resource_type, item.resource.resource_id)),
          ),
        ]}
        title={tPage("tabs.hidden")}
        onOrder={onOrder}
      />
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className={SEGMENTED_CLASS} role="group" aria-label={t("filter.label")}>
            {STATES.map((option) => (
              <button
                key={option}
                type="button"
                aria-pressed={state === option}
                className={segment(state === option)}
                onClick={() => setState(option)}
              >
                {t(`filter.${option}`)}
                <TabCount>{counts[option]}</TabCount>
              </button>
            ))}
          </div>
          <SearchInput
            value={query}
            onChange={setQuery}
            placeholder={tc("search")}
            className="ml-auto min-w-0 flex-1 sm:w-44 sm:flex-none"
          />
        </div>
        {shown.length === 0 ? (
          <EmptyState icon={EyeOff} title={t("noMatch")} />
        ) : (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(18.75rem,1fr))] gap-3">
            {shown.map((item) => {
              const ref = itemRef(item.resource.resource_type, item.resource.resource_id);
              return (
                <HiddenCard
                  key={item.key}
                  item={item}
                  showOwner={owners.size > 1}
                  opening={
                    onOpen && {
                      selected: selected === ref,
                      onOpen: () =>
                        onOpen({
                          type: item.resource.resource_type,
                          id: item.resource.resource_id,
                        }),
                    }
                  }
                />
              );
            })}
          </div>
        )}
      </div>
    </>
  );
}

const STATE_ICON = { snoozed: EyeOff, muted: Bell, kept: ShieldCheck } as const;

/** One set-aside resource: its state top right, since or until when, and how to undo it. */
function HiddenCard({
  item,
  showOwner,
  opening,
}: {
  item: Item;
  showOwner: boolean;
  opening?: CardOpening;
}) {
  const t = useTranslations("housekeeping.page.hidden");
  const orgId = useTenantId();
  const Icon = STATE_ICON[item.state];
  const icon = <Icon aria-hidden className="size-3" />;
  return (
    <ResourceCard
      resource={item.resource}
      href={hiddenHref(item.resource, orgId)}
      showOwner={showOwner}
      opening={opening}
      aside={
        <Badge variant="outline" className="gap-1">
          {icon}
          {t(`filter.${item.state}`)}
        </Badge>
      }
      reason={{ icon, ...useReason(item) }}
      badge={
        item.state === "snoozed" &&
        item.finding.planned_action && (
          <PlannedActionBadge
            planned={item.finding.planned_action}
            resourceType={item.finding.resource_type}
          />
        )
      }
      action={<UndoButton item={item} />}
    />
  );
}

/** What a card says about its state: since or until when, and what stands behind it. */
function useReason(item: Item): { title: ReactNode; detail: ReactNode } {
  const t = useTranslations("housekeeping.page.hidden");
  const tKeep = useTranslations("housekeeping.keep.reasons");
  const tUsage = useTranslations("housekeeping.usage");
  const tActions = useTranslations("housekeeping.detail.actions");
  const locale = useLocale();
  const me = useAuthStore((state) => state.user?.id);
  switch (item.state) {
    case "snoozed": {
      const planned = item.finding.planned_action;
      return {
        title: t("comesBack", { date: formatDate(item.finding.snoozed_until, locale) }),
        detail: (
          <>
            <FindingEvidence finding={item.finding} />
            {planned && (
              <span className="block">
                {tActions("stillHappens", {
                  kind: planned.kind,
                  date: formatDate(planned.due_at, locale),
                })}
              </span>
            )}
          </>
        ),
      };
    }
    case "muted":
      return {
        title: t("since", { date: formatDate(item.mute.muted_at, locale) }),
        detail: tUsage("muted"),
      };
    case "kept": {
      const { keep } = item;
      let who = keep.decided_by_name ? "named" : "nobody";
      if (keep.decided_by_user_id !== null && keep.decided_by_user_id === me) who = "you";
      return {
        title: t("until", {
          until: keep.expires_at === null ? "never" : formatDate(keep.expires_at, locale),
          who,
          name: keep.decided_by_name ?? "",
        }),
        detail:
          keep.note !== null && keep.note !== "" ? (
            <span className="[overflow-wrap:anywhere]">
              {t("reasonNote", { reason: tKeep(keep.reason), note: keep.note })}
            </span>
          ) : (
            tKeep(keep.reason)
          ),
      };
    }
  }
}

/** The one action that undoes a card's state: Remind me now, Undo or Stop keeping. */
function UndoButton({ item }: { item: Item }) {
  const th = useTranslations("housekeeping");
  const tErrors = useTranslations("errors");
  const { unsnooze, unmute, revoke } = useHousekeepingDecisions();

  async function run(undoing: Promise<unknown>, done: string) {
    try {
      await undoing;
      toast.success(done);
    } catch (failure) {
      toast.error(getErrorMessage(failure, tErrors));
    }
  }
  const stopKeeping = useStopKeeping((keep) =>
    run(revoke.mutateAsync(keep.id), th("kept.stopped")),
  );

  const [label, pending, undo] =
    item.state === "snoozed"
      ? [
          th("hidden.remindNow"),
          unsnooze.isPending,
          () => run(unsnooze.mutateAsync(item.finding.id), th("unmuted")),
        ]
      : item.state === "muted"
        ? [
            th("usage.unmute"),
            unmute.isPending,
            () =>
              run(
                unmute.mutateAsync({
                  resourceType: item.mute.resource_type,
                  resourceId: item.mute.resource_id,
                }),
                th("unmuted"),
              ),
          ]
        : [th("kept.stop"), revoke.isPending, () => stopKeeping.request(item.keep)];
  return (
    <>
      <Button variant="outline" size="sm" disabled={pending} onClick={() => void undo()}>
        {label}
      </Button>
      {stopKeeping.confirm}
    </>
  );
}

/** What a mute or a keep names a resource by: enough to reach it, though not a suggestion. */
interface HiddenResource extends IdentifiedResource {
  parent_id?: string | null;
  owner?: HousekeepingOwner | null;
}

/**
 * Where a set-aside resource is looked after: its own page, or its whole list where it
 * has none. Never a list's To review filter, which leaves out what was snoozed, muted
 * or kept.
 */
export function hiddenHref(resource: HiddenResource, orgId: string | null): string {
  switch (resource.resource_type) {
    case "agent":
      return ROUTES.AGENT_DETAIL(resource.resource_id);
    case "workflow":
      return ROUTES.WORKFLOW_DETAIL(resource.resource_id);
    case "routine":
      return `${ROUTES.ROUTINES}?routine=${resource.resource_id}`;
    case "watch":
      return `${ROUTES.ROUTINES}?watch=${resource.resource_id}`;
    case "knowledge_base":
      return ROUTES.RAG_DETAIL(resource.resource_id);
    case "skill":
      return `${ROUTES.SKILLS}?skill=${resource.resource_id}`;
    case "skill_fork":
      return resource.parent_id ? `${ROUTES.SKILLS}?skill=${resource.parent_id}` : ROUTES.SKILLS;
    case "eval_suite":
      return resource.parent_id
        ? `${ROUTES.AGENT_DETAIL(resource.parent_id)}?tab=evals`
        : ROUTES.EVALS_SUITES;
    case "api_key":
      return ROUTES.SETTINGS_API_KEYS;
    case "channel_bot":
      return ROUTES.CHANNELS;
    case "secret":
      return ROUTES.VAULT;
    case "mcp_connection":
      return ROUTES.MCP_SERVERS;
    default:
      return typeHref(resource.resource_type, orgId);
  }
}

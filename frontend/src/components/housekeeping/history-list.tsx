"use client";

import { useState } from "react";
import { Broom, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { ErrorState, LoadingState } from "@/components/states";
import { FILTER_CONTROL } from "@/components/ui/control-styles";
import { EntityAvatar } from "@/components/ui/entity-avatar";
import {
  Badge,
  Pager,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { usePermissions } from "@/hooks";
import { HISTORY_PAGE_SIZE, useHousekeepingHistory } from "@/hooks/use-housekeeping-findings";
import { useMembers } from "@/hooks/use-members";
import { useTenantId } from "@/hooks/use-organizations";
import {
  ANY_HISTORY,
  type HousekeepingHistoryFilters,
  type HousekeepingHistoryItem,
  type HousekeepingParam,
  type HousekeepingResourceType,
  type HousekeepingSettingChange,
} from "@/lib/housekeeping-api";
import { type ScheduleCadence, scheduleText } from "@/lib/trigger-format";
import { cn, timeAgo } from "@/lib/utils";
import { cadenceLabel } from "@/lib/watch-cadence";
import { useAuthStore } from "@/stores/auth-store";
import { Perm } from "@/types/permissions";
import { ARCHIVE_STOP_ORDER } from "@/components/agents/archive-impact";
import { useReasonLabel } from "./finding-badge";
import { type IdentifiedResource, useResourceIdentity } from "./page/resource-identity";
import { ITEM_TYPES, type ItemRef } from "./page/tabs";

const KEEP_REASONS = ["seasonal", "used_outside_platform", "other"];
const CALL_OFF_REASONS = ["kept", "paused", "policy_off", "used", "gone", "waiting"];
const WITHDRAWN_REASONS = ["kept", "used", "policy_off", "later"];
const ANY = "any";

/**
 * What was decided and done about housekeeping, newest first, a page at a time, narrowed
 * to one type of resource and, for whoever reads all of it, to one person. Whoever manages
 * the organization's settings reads all of it unless `own` asks for their part; anyone
 * else reads what they did, and what the policy did on its own to their keys, routines
 * and knowledge bases.
 */
export function HousekeepingHistoryList({
  own = false,
  resource = null,
  onClearResource,
  onOpen,
}: {
  own?: boolean;
  /** One resource to list the entries of, as the detail panel's link names it. */
  resource?: ItemRef | null;
  /** Drops the one resource, back to the whole History. */
  onClearResource?: () => void;
  /** Opens an entry's resource in the detail panel, from its chip. */
  onOpen?: (resource: ItemRef) => void;
}) {
  const t = useTranslations("teams.housekeeping.history");
  const tPage = useTranslations("housekeeping.page.history");
  const tc = useTranslations("common");
  const { can } = usePermissions();
  const [page, setPage] = useState(0);
  const [chosen, setFilters] = useState<HousekeepingHistoryFilters>(ANY_HISTORY);
  const resourceKey = resource === null ? null : `${resource.type}:${resource.id}`;
  const [pagedFor, setPagedFor] = useState(resourceKey);
  if (pagedFor !== resourceKey) {
    setPagedFor(resourceKey);
    setPage(0);
  }
  const filters =
    resource === null ? chosen : { ...chosen, type: resource.type, resource: resource.id };
  const history = useHousekeepingHistory(page, HISTORY_PAGE_SIZE, own, filters);
  const total = history.data?.total ?? 0;
  const narrow = (next: Partial<HousekeepingHistoryFilters>) => {
    if (resource !== null && "type" in next) onClearResource?.();
    setFilters({ ...filters, resource: null, ...next });
    setPage(0);
  };
  const named = history.data?.items.find((item) => item.resource_id === resource?.id);

  let body;
  if (history.isLoading) body = <LoadingState variant="pending" />;
  else if (history.error || !history.data)
    body = (
      <ErrorState
        description={t("loadFailed")}
        cta={{ label: tc("retry"), onClick: () => void history.refetch() }}
      />
    );
  else if (history.data.items.length === 0)
    body = <p className="text-muted-foreground text-sm">{t("none")}</p>;
  else
    body = (
      <>
        <HistoryFeed items={history.data.items} onOpen={onOpen} />
        <Pager
          page={page}
          pageCount={Math.max(1, Math.ceil(total / HISTORY_PAGE_SIZE))}
          matched={total}
          total={total}
          onPage={setPage}
          counted={t("count", { count: total })}
          isLoading={history.isFetching}
        />
      </>
    );
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="flex min-w-0 items-baseline gap-2">
          <span className="text-base font-semibold">{t("title")}</span>
          <span className="text-muted-foreground truncate text-sm font-normal">
            {tPage("caption")}
          </span>
        </h2>
        <span className="flex-1" />
        <Select
          value={filters.type ?? ANY}
          onValueChange={(value) =>
            narrow({ type: value === ANY ? null : (value as HousekeepingResourceType) })
          }
        >
          <SelectTrigger
            className={cn(FILTER_CONTROL, "w-auto max-w-full")}
            aria-label={t("filterType")}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ANY}>{t("anyType")}</SelectItem>
            {ITEM_TYPES.map((type) => (
              <SelectItem key={type} value={type}>
                {t(`types.${type}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {can(Perm.orgSettings) && !own && (
          <PersonFilter actor={filters.actor} onChange={(actor) => narrow({ actor })} />
        )}
      </div>
      {resource !== null && (
        <ResourceFilter
          resource={{
            resource_type: resource.type,
            resource_id: resource.id,
            resource_name: named?.resource_name ?? "",
          }}
          onClear={() => {
            onClearResource?.();
            setPage(0);
          }}
        />
      )}
      {body}
    </div>
  );
}

/** Who did it, among the organization's members, for whoever reads everyone's history. */
function PersonFilter({
  actor,
  onChange,
}: {
  actor: string | null;
  onChange: (actor: string | null) => void;
}) {
  const t = useTranslations("teams.housekeeping.history");
  const { members } = useMembers(useTenantId() ?? "");
  return (
    <Select value={actor ?? ANY} onValueChange={(value) => onChange(value === ANY ? null : value)}>
      <SelectTrigger
        className={cn(FILTER_CONTROL, "w-auto max-w-full")}
        aria-label={t("filterPerson")}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ANY}>{t("anyone")}</SelectItem>
        {members.map((member) => (
          <SelectItem key={member.user_id} value={member.user_id}>
            {member.full_name ?? member.email}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/** The one resource the list is narrowed to, as a chip that removes the narrowing. */
function ResourceFilter({
  resource,
  onClear,
}: {
  resource: IdentifiedResource;
  onClear: () => void;
}) {
  const t = useTranslations("teams.housekeeping.history");
  const tReview = useTranslations("housekeeping.page.review");
  const name = resource.resource_name || t(`types.${resource.resource_type}`);
  return (
    <div className="flex items-center gap-2 text-sm">
      <span className="inline-flex h-7 items-center gap-1 rounded-full border border-[var(--series-1)]/40 bg-[var(--series-1)]/10 pr-1 pl-1.5 text-[13px] font-medium">
        <ResourceChip resource={resource} />
        <button
          type="button"
          aria-label={tReview("removeFilter", { filter: name })}
          onClick={onClear}
          className="hover:bg-muted grid size-5 place-items-center rounded-full"
        >
          <X aria-hidden className="size-3" />
        </button>
      </span>
    </div>
  );
}

/** When a day began in the reader's own time zone, for the feed's day breaks. */
function dayOf(iso: string): number {
  const at = new Date(iso);
  return new Date(at.getFullYear(), at.getMonth(), at.getDate()).getTime();
}

/** The entries under a header row for each day: Today, Yesterday, then the date. */
export function HistoryFeed({
  items,
  plainResource = false,
  onOpen,
}: {
  items: readonly HousekeepingHistoryItem[];
  /** Name the resource as text rather than as a chip, where the whole list is about it. */
  plainResource?: boolean;
  onOpen?: (resource: ItemRef) => void;
}) {
  const t = useTranslations("housekeeping.page.history");
  const locale = useLocale();
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1).getTime();
  const days = new Map<number, HousekeepingHistoryItem[]>();
  for (const item of items) {
    const day = dayOf(item.at);
    days.set(day, [...(days.get(day) ?? []), item]);
  }
  const label = (day: number) =>
    day === today
      ? t("today")
      : day === yesterday
        ? t("yesterday")
        : new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(day));
  return (
    <div className="overflow-hidden rounded-xl border text-sm">
      {[...days].map(([day, entries]) => (
        <section key={day} aria-label={label(day)}>
          <h3 className="bg-muted/50 text-muted-foreground border-b px-4 py-2 text-xs font-medium">
            {label(day)}
          </h3>
          <ul className="divide-border divide-y border-b last:border-b-0">
            {entries.map((item) => (
              <HistoryRow key={item.id} item={item} plainResource={plainResource} onOpen={onOpen} />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

/** Who an entry names as having done it: the reader, a member, or housekeeping itself. */
function Actor({ item }: { item: HousekeepingHistoryItem }) {
  if (item.actor_user_id === null)
    return (
      <span
        aria-hidden
        className="bg-muted text-muted-foreground grid size-6 shrink-0 place-items-center rounded-full"
      >
        <Broom className="size-3.5" />
      </span>
    );
  return (
    <EntityAvatar
      seed={item.actor_user_id}
      name={item.actor_name ?? ""}
      size="sm"
      ariaHidden
      className="shrink-0"
    />
  );
}

/** The resource an entry is about, as a chip with its mark, or its type where unnamed. */
function ResourceChip({
  resource,
  onOpen,
}: {
  resource: IdentifiedResource;
  /** Where the chip opens the resource in the detail panel. */
  onOpen?: (() => void) | false;
}) {
  const t = useTranslations("teams.housekeeping.history");
  const { mark } = useResourceIdentity(resource, { size: "sm" });
  const body = (
    <>
      {mark}
      <span className="min-w-0 wrap-anywhere">
        {resource.resource_name || t(`types.${resource.resource_type}`)}
      </span>
    </>
  );
  const chip =
    "bg-muted/70 mx-0.5 inline-flex max-w-full items-center gap-1.5 rounded-md px-1.5 py-0.5 align-middle font-medium";
  return onOpen ? (
    <button
      type="button"
      onClick={onOpen}
      className={cn(chip, "hover:bg-muted underline-offset-2 hover:underline")}
    >
      {body}
    </button>
  ) : (
    <span className={chip}>{body}</span>
  );
}

function HistoryRow({
  item,
  plainResource,
  onOpen,
}: {
  item: HousekeepingHistoryItem;
  plainResource: boolean;
  onOpen?: (resource: ItemRef) => void;
}) {
  const t = useTranslations("teams.housekeeping.history");
  const tPage = useTranslations("housekeeping.page.history");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const me = useAuthStore((state) => state.user?.id);
  const why = useWhy()(item);
  const change = useChange()(item);
  const settings = useSettings()(item.settings);
  const stopped = useStopped()(item.stopped);
  const via = item.via && t(`via.${item.via.kind}`, { label: item.via.label ?? "none" });
  const date = (iso: string) =>
    new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(iso));
  const due = item.due_at && t("dueOn", { date: date(item.due_at) });
  const until = item.until && t("until", { date: date(item.until) });
  const again =
    item.suggested_again_at && t("suggestedAgain", { date: date(item.suggested_again_at) });
  const actor = tPage("actor", {
    who:
      item.actor_user_id === null
        ? item.system
          ? "system"
          : "policy"
        : item.actor_user_id === me
          ? "you"
          : item.actor_name
            ? "named"
            : "former",
    name: item.actor_name ?? "",
  });
  const sentence = settings.master === null ? item.kind : settings.master;
  const details = [
    change,
    due,
    until,
    again,
    ...settings.lines,
    why && (item.kind === "resolved" ? t("resolvedWhy", { why }) : why),
  ].filter((part): part is string => Boolean(part));
  return (
    <li className="flex items-start gap-3 px-4 py-3">
      <Actor item={item} />
      <div className="min-w-0 flex-1">
        <p className="leading-6">
          {tPage.rich(`sentence.${sentence}`, {
            actor: () => <span className="font-semibold">{actor}</span>,
            resource: () =>
              item.resource_type !== null &&
              (plainResource ? (
                <span className="font-medium">
                  {item.resource_name || t(`types.${item.resource_type}`)}
                </span>
              ) : (
                <ResourceChip
                  onOpen={
                    onOpen &&
                    item.resource_id !== null &&
                    (() => onOpen({ type: item.resource_type!, id: item.resource_id! }))
                  }
                  resource={{
                    resource_type: item.resource_type,
                    resource_id: item.resource_id ?? "",
                    resource_name: item.resource_name ?? "",
                  }}
                />
              )),
          })}
          {[via, stopped]
            .filter((tag): tag is string => Boolean(tag))
            .map((tag) => (
              <Badge key={tag} variant="outline" className="ml-1.5 align-middle font-normal">
                {tag}
              </Badge>
            ))}
        </p>
        {details.length > 0 && (
          <p className="text-muted-foreground flex flex-wrap gap-x-1.5 text-xs [&>span+span]:before:mr-1.5 [&>span+span]:before:content-['·']">
            {details.map((detail) => (
              <span key={detail}>{detail}</span>
            ))}
          </p>
        )}
      </div>
      <span className="text-muted-foreground shrink-0 pt-0.5 text-xs">
        {timeAgo(item.at, tTime, locale)}
      </span>
    </li>
  );
}

/** What an agent's archive switched off with it, e.g. "Also stopped 3 routines and 1 watch". */
function useStopped(): (stopped: Record<string, number>) => string | null {
  const t = useTranslations("teams.housekeeping.history");
  const tKinds = useTranslations("agents.archiveImpact");
  const locale = useLocale();
  return (stopped) => {
    const parts = ARCHIVE_STOP_ORDER.flatMap((kind) => {
      const count = stopped[kind] ?? 0;
      return count > 0 ? [tKinds(kind, { count })] : [];
    });
    return parts.length === 0
      ? null
      : t("alsoStopped", { list: new Intl.ListFormat(locale).format(parts) });
  };
}

/** A settings change in words: the master switch as its sentence, every other value moved. */
function useSettings(): (changes: HousekeepingSettingChange[]) => {
  master: "switchedOn" | "switchedOff" | null;
  lines: string[];
} {
  const t = useTranslations("teams.housekeeping.history");
  const tRules = useTranslations("teams.housekeeping.rules");
  return (changes) => {
    const master = changes.find(({ setting }) => setting === "enabled");
    return {
      master: master ? (master.after ? "switchedOn" : "switchedOff") : null,
      lines: changes
        .filter((change) => change !== master)
        .map(({ setting, value, before, after }) =>
          value === "days"
            ? t("setting.days", {
                rule: tRules(setting),
                before: Number(before),
                after: Number(after),
              })
            : t("setting.switch", {
                rule: tRules(setting),
                before: String(before),
                after: String(after),
              }),
        ),
    };
  };
}

const CHANGES = ["paused", "resumed", "published", "deployed"];

/** What a person changed that settled a suggestion, from the value before to the value after. */
function useChange(): (item: HousekeepingHistoryItem) => string | null {
  const t = useTranslations("teams.housekeeping.history.change");
  const tCadence = useTranslations("watches.cadence");
  const tTriggers = useTranslations("triggers");
  const minutes = (value: HousekeepingParam) =>
    typeof value === "number" && value > 0 ? cadenceLabel(value, tCadence) : t("byHand");
  const schedule = (value: HousekeepingParam) => {
    const cadence = asCadence(value);
    return cadence === null ? t("unknown") : scheduleText(cadence, tTriggers);
  };
  const named = (value: HousekeepingParam) => (typeof value === "string" ? value : t("unknown"));
  return ({ kind, change, before, after }) => {
    if (kind !== "resolved" || change === null) return null;
    if (change === "model") return t("model", { before: named(before), after: named(after) });
    if (change === "sync_schedule")
      return t("syncSchedule", { before: minutes(before), after: minutes(after) });
    if (change === "schedule")
      return t("schedule", { before: schedule(before), after: schedule(after) });
    if (change === "source_removed") return t("sourceRemoved", { name: named(before) });
    return CHANGES.includes(change) ? t(change) : t("other");
  };
}

/** A routine's schedule as its History entry recorded it; null when it is not one. */
function asCadence(value: HousekeepingParam): ScheduleCadence | null {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  const kind = value.schedule_kind;
  if (kind !== "interval" && kind !== "cron") return null;
  return {
    schedule_kind: kind,
    interval_seconds: typeof value.interval_seconds === "number" ? value.interval_seconds : null,
    cron_expression: typeof value.cron_expression === "string" ? value.cron_expression : null,
    time_zone: typeof value.time_zone === "string" ? value.time_zone : null,
  };
}

/** Why it happened, in the words the rest of housekeeping uses for it; null when unsaid. */
function useWhy(): (item: HousekeepingHistoryItem) => string | null {
  const t = useTranslations("teams.housekeeping.history");
  const tKeep = useTranslations("housekeeping.keep");
  const tReasons = useTranslations("housekeeping.reasons");
  const reasonLabel = useReasonLabel();
  const locale = useLocale();
  return (item) => {
    const { kind, reason, days } = item;
    if (kind === "kept" || kind === "keep_withdrawn" || kind === "keep_expired")
      return reason && KEEP_REASONS.includes(reason) ? tKeep(`reasons.${reason}`) : null;
    if (kind === "pause_called_off")
      return reason && CALL_OFF_REASONS.includes(reason) ? t(`calledOff.${reason}`) : null;
    if (kind === "pause_failed" || kind === "revoke_failed") return t("retrying");
    if (kind === "revocation_withdrawn")
      return reason && WITHDRAWN_REASONS.includes(reason)
        ? t(`revocationWithdrawn.${reason}`)
        : null;
    if (
      kind === "paused_by_policy" ||
      kind === "revoked_by_policy" ||
      kind === "pause_planned" ||
      kind === "revocation_planned"
    )
      return days === null ? null : tReasons("unused", { days });
    if (kind === "settings_updated" || reason === null) return null;
    if (reason === "paused_by_housekeeping") return t("pausedByHousekeeping");
    if (reason === "pause_planned")
      return t("pausePlannedFor", {
        date: new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(
          new Date(String(item.params.due_at)),
        ),
      });
    return reasonLabel({ reason_key: reason, params: item.params });
  };
}

"use client";

import Link from "next/link";
import { ArrowRight, CalendarClock, Check, EyeOff, ShieldCheck } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { Badge } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import type { HousekeepingFinding, HousekeepingItem } from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import { FindingDetail, useReasonLabel } from "../finding-badge";
import { HistoryFeed } from "../history-list";
import { SectionTitle } from "./detail-activity";
import { OwnerLine, RuleIcon } from "./marks";
import { useResourceIdentity } from "./resource-identity";
import { itemRef } from "./tabs";

const DAY_MS = 24 * 60 * 60 * 1000;

function useDate() {
  const locale = useLocale();
  const format = new Intl.DateTimeFormat(locale, { dateStyle: "medium" });
  return (iso: string) => format.format(new Date(iso));
}

/** The largest saving among a resource's suggestions, which are alternatives and do not add up. */
export function bestSaving(suggestions: readonly HousekeepingFinding[]): string | null {
  return suggestions.reduce<string | null>(
    (best, finding) =>
      finding.estimated_monthly_usd !== null &&
      (best === null || Number(finding.estimated_monthly_usd) > Number(best))
        ? finding.estimated_monthly_usd
        : best,
    null,
  );
}

/** The resource as itself: its mark, name, type and key fact, whose it is, and its saving. */
export function DetailHeader({
  item,
  href,
  moneyVisible,
  showOwner,
  headingId,
  headingRef,
}: {
  item: HousekeepingItem;
  href: string;
  moneyVisible: boolean;
  showOwner: boolean;
  headingId: string;
  headingRef: React.Ref<HTMLHeadingElement>;
}) {
  const t = useTranslations("housekeeping.detail");
  const tTypes = useTranslations("teams.housekeeping.history.types");
  const locale = useLocale();
  const money = useMoney();
  const resource = {
    resource_type: item.resource_type,
    resource_id: item.resource_id,
    resource_name: item.name,
    identity: item.identity,
    parent_id: item.parent_id,
  };
  const { mark, tag } = useResourceIdentity(resource, { size: "lg" });
  const saving = bestSaving(item.suggestions);
  const me = useAuthStore((state) => state.user?.id);
  const yours = me !== undefined && item.owner?.user_id === me;
  return (
    <header className="flex items-start gap-3">
      {mark}
      <div className="min-w-0 flex-1">
        <h2
          id={headingId}
          ref={headingRef}
          tabIndex={-1}
          className="text-lg leading-tight font-semibold wrap-anywhere outline-none"
        >
          {item.name || t("unnamed")}
        </h2>
        <p className="text-muted-foreground text-xs">
          {tTypes(item.resource_type)}
          {tag !== null && ` · ${tag}`}
        </p>
        <div className="mt-2 flex flex-wrap items-center gap-3 text-xs">
          {showOwner && <OwnerLine owner={item.owner} />}
          {yours && <Badge variant="secondary">{t("yours")}</Badge>}
          <Link href={href} className="inline-flex items-center gap-1 underline underline-offset-2">
            {t("open", { type: item.resource_type })}
            <ArrowRight aria-hidden className="size-3" />
          </Link>
        </div>
      </div>
      {moneyVisible && (
        <div className="shrink-0 text-right">
          {saving === null ? (
            <span className="text-muted-foreground/70 text-xs">{t("noSaving")}</span>
          ) : (
            <>
              <span className="block text-xl font-semibold text-[var(--series-2)] tabular-nums">
                {money.format(saving, locale)}
              </span>
              <span className="text-muted-foreground block text-xs">{t("couldSave")}</span>
            </>
          )}
        </div>
      )}
    </header>
  );
}

/** Every open suggestion on the resource, the largest saving first, with all its evidence. */
export function DetailWhy({
  suggestions,
  moneyVisible,
}: {
  suggestions: readonly HousekeepingFinding[];
  moneyVisible: boolean;
}) {
  const t = useTranslations("housekeeping.detail.why");
  const label = useReasonLabel();
  const locale = useLocale();
  const money = useMoney();
  const date = useDate();
  return (
    <section aria-labelledby="hk-detail-why">
      <SectionTitle>
        <span id="hk-detail-why">{t("title")}</span>
        <Badge variant="secondary" className="ml-2 h-5 px-1.5 text-[11px]">
          {suggestions.length}
        </Badge>
      </SectionTitle>
      <ul className="divide-border divide-y">
        {suggestions.map((finding) => (
          <li key={finding.id} className="flex gap-3 py-3 first:pt-0">
            <span
              aria-hidden
              className="bg-muted text-muted-foreground grid size-6 shrink-0 place-items-center rounded-md"
            >
              <RuleIcon rule={finding.rule} className="size-3.5" />
            </span>
            <div className="min-w-0 flex-1 space-y-1">
              <div className="flex items-baseline gap-2">
                <span className="min-w-0 flex-1 text-sm font-semibold">{label(finding)}</span>
                {moneyVisible &&
                  finding.estimated_monthly_usd !== null &&
                  finding.reason_key !== "expensive_model" && (
                    <span className="shrink-0 text-sm font-semibold text-[var(--series-2)] tabular-nums">
                      {t("saving", { amount: money.format(finding.estimated_monthly_usd, locale) })}
                    </span>
                  )}
              </div>
              <div className="text-muted-foreground text-[13px]">
                <FindingDetail finding={finding} />
              </div>
              <p className="text-muted-foreground/80 text-xs">
                {t("first", { date: date(finding.first_seen_at) })}
              </p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** What housekeeping will do by itself, or that it plans nothing, and what hides it from you. */
export function DetailNext({ item, member }: { item: HousekeepingItem; member: boolean }) {
  const t = useTranslations("housekeeping.detail.next");
  const date = useDate();
  const me = useAuthStore((state) => state.user?.id);
  const planned = item.planned_action;
  const snoozed = item.suggestions.find((finding) => finding.snoozed_until !== null);
  const keep = item.keep;
  return (
    <section aria-labelledby="hk-detail-next" className="space-y-2">
      <SectionTitle>
        <span id="hk-detail-next">{t("title")}</span>
      </SectionTitle>
      {planned !== null && planned.done_at === null ? (
        <div className="border-warning/40 bg-warning/5 space-y-2 rounded-lg border p-3 text-sm">
          <p className="flex items-start gap-2">
            <CalendarClock aria-hidden className="text-warning mt-0.5 size-4 shrink-0" />
            <span>
              {t.rich("planned", {
                kind: planned.kind ?? "pause",
                date: date(planned.due_at),
                days: Math.max(
                  0,
                  Math.ceil((new Date(planned.due_at).getTime() - new Date().getTime()) / DAY_MS),
                ),
                b: (chunks) => <span className="font-semibold">{chunks}</span>,
              })}
            </span>
          </p>
          <Badge variant={planned.kind === "revoke" ? "destructive" : "secondary"}>
            {planned.kind === "revoke" ? t("notUndoable") : t("undoable")}
          </Badge>
          <p className="text-muted-foreground text-xs">
            {t(`consequence.${planned.kind ?? "pause"}`)}
          </p>
        </div>
      ) : (
        <div className="bg-muted/40 flex items-start gap-2 rounded-lg border p-3 text-sm">
          <Check aria-hidden className="text-muted-foreground mt-0.5 size-4 shrink-0" />
          <div>
            <p className="font-medium">{t("nothing")}</p>
            <p className="text-muted-foreground text-xs">
              {member ? t("member") : t(`nothingFor.${item.resource_type}`)}
            </p>
          </div>
        </div>
      )}
      {keep !== null && (
        <p className="text-muted-foreground flex items-start gap-2 text-xs">
          <ShieldCheck aria-hidden className="mt-0.5 size-3.5 shrink-0" />
          <span>
            {t("kept", {
              until: keep.expires_at === null ? "never" : date(keep.expires_at),
              who:
                keep.decided_by_user_id === me
                  ? "you"
                  : keep.decided_by_name === null
                    ? "nobody"
                    : "named",
              name: keep.decided_by_name ?? "",
            })}
            {keep.note && ` · “${keep.note}”`}
          </span>
        </p>
      )}
      {(item.muted || snoozed !== undefined) && (
        <p className="text-muted-foreground flex items-start gap-2 text-xs">
          <EyeOff aria-hidden className="mt-0.5 size-3.5 shrink-0" />
          {item.muted ? t("muted") : t("snoozed", { date: date(snoozed!.snoozed_until!) })}
        </p>
      )}
    </section>
  );
}

/** The resource's newest History entries, and the rest one link away. */
export function DetailHistory({ item }: { item: HousekeepingItem }) {
  const t = useTranslations("housekeeping.detail.history");
  return (
    <section aria-labelledby="hk-detail-history">
      <SectionTitle
        aside={
          item.history_total > 0 && (
            <Link
              href={`${ROUTES.HOUSEKEEPING}?tab=history&resource=${itemRef(item.resource_type, item.resource_id)}`}
              className="inline-flex items-center gap-1 text-xs font-medium underline underline-offset-2"
            >
              {t("all", { count: item.history_total })}
              <ArrowRight aria-hidden className="size-3" />
            </Link>
          )
        }
      >
        <span id="hk-detail-history">{t("title")}</span>
      </SectionTitle>
      {item.history.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("none")}</p>
      ) : (
        <HistoryFeed items={item.history} plainResource />
      )}
    </section>
  );
}

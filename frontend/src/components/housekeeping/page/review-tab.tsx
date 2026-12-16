"use client";

import { type ReactNode, useId, useState } from "react";
import Link from "next/link";
import { ArrowRight, ArrowUpDown, Broom, ChevronDown, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { typeHref } from "@/components/dashboard/widgets/housekeeping-links";
import { useMoney } from "@/components/providers/currency-provider";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { FILTER_CONTROL } from "@/components/ui/control-styles";
import { SearchInput } from "@/components/ui/list-controls";
import { ListFilters } from "@/components/ui/list-filters";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useAllFindings } from "@/hooks/use-housekeeping-findings";
import { useTenantId } from "@/hooks/use-organizations";
import { useUrlState } from "@/hooks/use-url-state";
import type { HousekeepingResourceType } from "@/lib/housekeeping-api";
import { sumOfCents } from "@/lib/money";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import { FindingCard } from "./finding-card";
import { ReportOrder } from "./report-order";
import {
  BIG_WINS_FROM,
  OTHER_SECTIONS,
  OWNED_BY_ORG,
  SECTIONS,
  SECTION_OF,
  SORTS,
  type Sort,
  dueThisWeek,
  isBigWin,
  ownerKey,
  parseSort,
  resourceRows,
  sectionOf,
  sortRows,
  typesOf,
  type ResourceRow,
} from "./sections";
import { itemRef, type ItemRef } from "./tabs";

/** Every value of a filter, which the URL leaves out. */
const ANY = "any";

/** To review's filters and order, kept in the URL and shared with the page's rail. */
export interface ReviewFilters {
  type: string | null;
  setType: (type: string | null) => void;
  owner: string | null;
  setOwner: (owner: string | null) => void;
  reason: string | null;
  setReason: (reason: string | null) => void;
  due: string | null;
  setDue: (due: string | null) => void;
  sort: Sort;
  setSort: (sort: Sort) => void;
}

/** `?type=`, `?owner=`, `?reason=`, `?due=` and `?sort=`, the default sort left out. */
export function useReviewFilters(): ReviewFilters {
  const [type, setType] = useUrlState("type");
  const [owner, setOwner] = useUrlState("owner");
  const [reason, setReason] = useUrlState("reason");
  const [due, setDue] = useUrlState("due");
  const [sort, setSort] = useUrlState("sort");
  return {
    type,
    setType,
    owner,
    setOwner,
    reason,
    setReason,
    due,
    setDue,
    sort: parseSort(sort),
    setSort: (next) => setSort(next === "saving" ? null : next),
  };
}

/**
 * The To review tab: one card per resource with open suggestions the reader may act
 * on, biggest wins first. `?type=` (the rail's bars), `?owner=`, `?reason=` and
 * `?due=week` filter it and `?sort=` orders it; a suggestion the reader snoozed is
 * under Hidden and kept instead.
 */
export function ReviewTab({
  filters,
  moneyVisible,
  otherTypes,
  selected = null,
  onOpen,
  onOrder,
}: {
  filters: ReviewFilters;
  moneyVisible: boolean;
  /** The types the rail folds into its Other bar, which `?type=other` names. */
  otherTypes: readonly HousekeepingResourceType[];
  /** The `<type>:<id>` open in the detail panel. */
  selected?: string | null;
  onOpen?: (ref: ItemRef) => void;
  /** The cards shown, in order, and the list's title, for the panel to step through. */
  onOrder?: (refs: string[], title: string) => void;
}) {
  const t = useTranslations("housekeeping.page.review");
  const tc = useTranslations("common");
  const findings = useAllFindings();
  const { type, setType, owner, setOwner, reason, setReason, due, setDue, setSort } = filters;
  const sort = !moneyVisible && filters.sort === "saving" ? "waiting" : filters.sort;
  const [query, setQuery] = useState("");
  const [showAll, setShowAll] = useState(false);
  const listTitle = useListTitle();
  const me = useAuthStore((state) => state.user?.id);

  if (findings.isLoading) return <LoadingState variant="skeleton-list" rows={4} />;
  if (findings.error)
    return (
      <ErrorState
        description={t("loadFailed")}
        cta={{ label: tc("retry"), onClick: () => void findings.refetch() }}
      />
    );
  const open = (findings.data ?? []).filter((finding) => finding.snoozed_until === null);
  if (open.length === 0)
    return <EmptyState icon={Broom} title={t("empty")} description={t("emptyHint")} />;

  const all = resourceRows(open);
  const types = typesOf(type, otherTypes);
  const needle = query.trim().toLowerCase();
  const matching = sortRows(
    all.filter(
      (row) =>
        (types === null || types.includes(row.primary.resource_type)) &&
        (owner === null || ownerKey(row) === owner) &&
        (reason === null ||
          [row.primary, ...row.others].some((finding) => finding.rule === reason)) &&
        (due !== "week" || dueThisWeek(row)) &&
        (needle === "" || row.primary.resource_name.toLowerCase().includes(needle)),
    ),
    sort,
  );
  const filtered = type !== null || owner !== null || reason !== null || due !== null;
  const yours = me === undefined ? [] : matching.filter((row) => ownerKey(row) === me);
  const others = matching.filter((row) => !yours.includes(row));
  const otherWins = others.filter((row) => isBigWin(row));
  // The biggest-wins view never hides the reader's own rows.
  const leading =
    !filtered &&
    needle === "" &&
    !showAll &&
    matching.length > BIG_WINS_FROM &&
    yours.length + otherWins.length > 0 &&
    otherWins.length < others.length;
  const shownOthers = leading ? otherWins : others;
  const shown = [...yours, ...shownOthers];
  const grouped = yours.length > 0 && others.length > 0;

  function grid(rows: readonly ResourceRow[], first: boolean) {
    return (
      <div className="grid grid-cols-[repeat(auto-fill,minmax(18.75rem,1fr))] gap-3">
        {rows.map((row, index) => (
          <FindingCard
            key={row.primary.id}
            tour={first && index === 0 ? "housekeeping-detail" : undefined}
            row={row}
            moneyVisible={moneyVisible}
            showOwner
            showType={types === null || sectionOf(type) === null}
            opening={
              onOpen && {
                selected: selected === itemRef(row.primary.resource_type, row.primary.resource_id),
                onOpen: () =>
                  onOpen({ type: row.primary.resource_type, id: row.primary.resource_id }),
              }
            }
          />
        ))}
      </div>
    );
  }

  function clear() {
    setType(null);
    setOwner(null);
    setReason(null);
    setDue(null);
    setQuery("");
  }

  return (
    <div className="flex flex-col gap-3">
      <ReportOrder
        refs={shown.map((row) => itemRef(row.primary.resource_type, row.primary.resource_id))}
        title={listTitle(leading, type)}
        onOrder={onOrder}
      />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Heading
          rows={shown}
          total={matching.length}
          leading={leading}
          yours={yours.length > 0}
          type={type}
          moneyVisible={moneyVisible}
        />
        <div className="ml-auto flex min-w-0 flex-wrap items-center gap-2">
          <SearchInput
            value={query}
            onChange={setQuery}
            placeholder={tc("search")}
            className="min-w-0 flex-1 sm:w-44 sm:flex-none"
          />
          <ListFilters compact active={Number(owner !== null) + Number(reason !== null)}>
            <div className="flex w-full flex-wrap gap-2 sm:w-auto">
              <TypeFilter
                rows={all}
                value={type}
                onChange={setType}
                hasOther={otherTypes.length > 0}
              />
              <OwnerFilter rows={all} value={owner} onChange={setOwner} />
              <ReasonFilter rows={all} value={reason} onChange={setReason} />
            </div>
          </ListFilters>
          <SortSelect value={sort} onChange={setSort} moneyVisible={moneyVisible} />
        </div>
      </div>
      {(type !== null || due !== null) && (
        <TypeLine
          type={type}
          due={due === "week"}
          onClearType={() => setType(null)}
          onClearDue={() => setDue(null)}
        />
      )}
      {shown.length === 0 ? (
        <EmptyState
          icon={Broom}
          title={t("noMatch")}
          cta={{ label: t("clearFilters"), onClick: clear }}
        />
      ) : grouped ? (
        <>
          <Group title={t("groups.yours")}>{grid(yours, true)}</Group>
          {shownOthers.length > 0 && (
            <Group title={t("groups.others")}>{grid(shownOthers, false)}</Group>
          )}
        </>
      ) : (
        grid(shown, true)
      )}
      {leading && (
        <Button variant="outline" className="self-center" onClick={() => setShowAll(true)}>
          {t("showOthers", { count: matching.length - shown.length })}
          <ChevronDown aria-hidden className="size-4" />
        </Button>
      )}
    </div>
  );
}

/** The reader's own rows, or everybody else's, under a heading of their own. */
function Group({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2">
      <h3 id={id} className="text-sm font-medium">
        {title}
      </h3>
      {children}
    </section>
  );
}

/** The list's title and what it adds up to: the biggest wins, one type's, or all of it. */
function Heading({
  rows,
  total,
  leading,
  yours,
  type,
  moneyVisible,
}: {
  rows: readonly ResourceRow[];
  total: number;
  leading: boolean;
  /** Whether the reader's own rows lead the list, whatever they save. */
  yours: boolean;
  type: string | null;
  moneyVisible: boolean;
}) {
  const t = useTranslations("housekeeping.page");
  const locale = useLocale();
  const money = useMoney();
  const saving = sumOfCents(rows.map((row) => row.saving));
  const title = useListTitle()(leading, type);
  const caption = leading
    ? t(yours ? "review.biggestWinsYoursCount" : "review.biggestWinsCount", {
        shown: rows.length,
        total,
      })
    : moneyVisible
      ? t("review.countSaving", {
          count: rows.length,
          amount: money.format(saving, locale),
        })
      : rows.length.toLocaleString(locale);
  return (
    <h2 className="flex min-w-0 items-baseline gap-2">
      <span className="text-base font-semibold">{title}</span>
      <span className="text-muted-foreground truncate text-sm font-normal">{caption}</span>
    </h2>
  );
}

/** What the list is titled: the biggest wins, one type's, the others or all of it. */
function useListTitle(): (leading: boolean, type: string | null) => string {
  const t = useTranslations("housekeeping.page");
  return (leading, type) => {
    const section = sectionOf(type);
    if (leading) return t("review.biggestWins");
    if (section !== null) return t(`sections.${section.key}`);
    return type === OTHER_SECTIONS ? t("review.otherTypes") : t("review.all");
  };
}

/** The picked type as a removable chip with its list's link, and the due filter's chip. */
function TypeLine({
  type,
  due,
  onClearType,
  onClearDue,
}: {
  type: string | null;
  due: boolean;
  onClearType: () => void;
  onClearDue: () => void;
}) {
  const t = useTranslations("housekeeping.page");
  const orgId = useTenantId();
  const section = sectionOf(type);
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      {type !== null && (
        <Chip
          label={section ? t(`sections.${section.key}`) : t("review.otherTypes")}
          onClear={onClearType}
        />
      )}
      {due && <Chip label={t("review.dueThisWeek")} onClear={onClearDue} />}
      {section !== null && (
        <Link
          href={typeHref(section.types[0], orgId)}
          className="inline-flex items-center gap-1 underline underline-offset-2"
        >
          {t("review.openList", { list: t(`sections.${section.key}`) })}
          <ArrowRight aria-hidden className="size-3.5" />
        </Link>
      )}
    </div>
  );
}

function Chip({ label, onClear }: { label: string; onClear: () => void }) {
  const t = useTranslations("housekeeping.page.review");
  return (
    <span className="inline-flex h-7 items-center gap-1 rounded-full border border-[var(--series-1)]/40 bg-[var(--series-1)]/10 pr-1 pl-3 text-[13px] font-medium">
      {label}
      <button
        type="button"
        aria-label={t("removeFilter", { filter: label })}
        onClick={onClear}
        className="hover:bg-muted grid size-5 place-items-center rounded-full"
      >
        <X aria-hidden className="size-3" />
      </button>
    </span>
  );
}

function FilterSelect({
  label,
  value,
  options,
  onChange,
  className,
}: {
  label: string;
  value: string | null;
  options: { value: string; label: string }[];
  onChange: (value: string | null) => void;
  className?: string;
}) {
  return (
    <Select value={value ?? ANY} onValueChange={(next) => onChange(next === ANY ? null : next)}>
      <SelectTrigger aria-label={label} className={cn(FILTER_CONTROL, "w-44", className)}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/** The type filter, for where the rail's bars are folded away. */
function TypeFilter({
  rows,
  value,
  onChange,
  hasOther,
}: {
  rows: readonly ResourceRow[];
  value: string | null;
  onChange: (value: string | null) => void;
  hasOther: boolean;
}) {
  const t = useTranslations("housekeeping.page");
  const present = new Set(rows.map((row) => SECTION_OF[row.primary.resource_type].key));
  return (
    <FilterSelect
      label={t("review.filters.type")}
      value={value}
      onChange={onChange}
      className="@[62rem]/hk:hidden"
      options={[
        { value: ANY, label: t("review.filters.anyType") },
        ...SECTIONS.filter((section) => present.has(section.key)).map((section) => ({
          value: section.types[0],
          label: t(`sections.${section.key}`),
        })),
        ...(hasOther ? [{ value: OTHER_SECTIONS, label: t("review.otherTypes") }] : []),
      ]}
    />
  );
}

function OwnerFilter({
  rows,
  value,
  onChange,
}: {
  rows: readonly ResourceRow[];
  value: string | null;
  onChange: (value: string | null) => void;
}) {
  const t = useTranslations("housekeeping.page");
  const me = useAuthStore((state) => state.user?.id);
  const names = new Map<string, string>();
  for (const row of rows) {
    const key = ownerKey(row);
    const name =
      key === OWNED_BY_ORG
        ? t("review.organization")
        : key === me
          ? t("review.yours")
          : (row.primary.owner?.name ?? t("row.member"));
    names.set(key, name);
  }
  return (
    <FilterSelect
      label={t("review.filters.owner")}
      value={value}
      onChange={onChange}
      options={[
        { value: ANY, label: t("review.filters.anyOwner") },
        ...[...names].map(([key, name]) => ({ value: key, label: name })),
      ]}
    />
  );
}

function ReasonFilter({
  rows,
  value,
  onChange,
}: {
  rows: readonly ResourceRow[];
  value: string | null;
  onChange: (value: string | null) => void;
}) {
  const t = useTranslations("housekeeping.page");
  const rules = new Set(rows.flatMap((row) => [row.primary, ...row.others].map((f) => f.rule)));
  return (
    <FilterSelect
      label={t("review.filters.reason")}
      value={value}
      onChange={onChange}
      options={[
        { value: ANY, label: t("review.filters.anyReason") },
        ...[...rules].map((rule) => ({
          value: rule,
          label: t.has(`rules.${rule}`) ? t(`rules.${rule}`) : t("review.filters.otherReason"),
        })),
      ]}
    />
  );
}

/** The orders on offer; ordering by saving needs amounts the reader may see. */
function SortSelect({
  value,
  onChange,
  moneyVisible,
}: {
  value: Sort;
  onChange: (value: Sort) => void;
  moneyVisible: boolean;
}) {
  const t = useTranslations("housekeeping.page.review");
  return (
    <Select value={value} onValueChange={(next) => onChange(next as Sort)}>
      <SelectTrigger
        aria-label={t("sort.label")}
        className={cn(FILTER_CONTROL, "w-auto border-transparent shadow-none")}
      >
        <ArrowUpDown aria-hidden className="size-3.5 opacity-70" />
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {SORTS.filter((sort) => moneyVisible || sort !== "saving").map((sort) => (
          <SelectItem key={sort} value={sort}>
            {t(`sort.${sort}`)}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

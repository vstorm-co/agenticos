"use client";

import { useRef, useState, type ReactNode } from "react";
import { useTabIndicator } from "@/components/ui/use-tab-indicator";
import { ListFilters } from "@/components/ui/list-filters";
import { PageNavigation } from "@/components/ui/pagination-bar";
import { glideOrJump } from "@/lib/motion";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { ArrowUpRight, Pin, PinOff, UsersRound } from "lucide-react";
import { AppIcon } from "@/components/icons/product-icons";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { Button, SearchInput } from "@/components/ui";
import { TAB_TRIGGER } from "@/components/ui/control-styles";
import { NativeSelect } from "@/components/ui/native-select";
import { PageHeader } from "@/components/dashboard/page-header";
import { useAskAgenticOS } from "@/hooks/use-ask-agenticos";
import { useExplore } from "@/hooks/use-explore";
import { quickRank, useQuickAccess } from "@/hooks/use-quick-access";
import { choices, matchesSearch, type CatalogItem } from "@/lib/explore";
import { taskScore } from "@/lib/listed-results";
import { crossfade } from "@/lib/page-swap";
import { cn } from "@/lib/utils";

function ResourceIcon({ item, small = false }: { item: CatalogItem; small?: boolean }) {
  if (item.agent)
    return (
      <AgentAvatar
        agentId={item.agent.id}
        slug={item.agent.slug}
        colorSlot={item.agent.avatar_color}
        hasAvatar={item.agent.has_avatar}
        size={small ? "sm" : "md"}
      />
    );
  return (
    <span
      className={cn(
        "bg-foreground/5 flex shrink-0 items-center justify-center rounded-lg",
        small ? "size-6" : "size-9",
      )}
    >
      <AppIcon className={small ? "size-4" : "size-5"} aria-hidden />
    </span>
  );
}

/** What the department filter holds for things shared with everyone, not one department. */
const ORGANIZATION = "@organization";

/** Every text a card is found by. */
const textsOf = (item: CatalogItem) => [
  item.name,
  item.description,
  ...item.departments,
  ...(item.agent?.tags ?? []),
  ...(item.agent?.categories ?? []),
  ...(item.agent?.starters ?? []),
];

function Filter({
  label,
  values,
  first,
  value,
  onChange,
}: {
  label: string;
  values: string[];
  /** A choice above the plain values, whose stored value is not its name. */
  first?: { value: string; label: string };
  value: string;
  onChange: (value: string) => void;
}) {
  if (!values.length && !first && !value) return null;
  return (
    <NativeSelect
      className="h-(--field-height) w-auto max-w-full md:max-w-52"
      aria-label={label}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    >
      <option value="">{label}</option>
      {first && <option value={first.value}>{first.label}</option>}
      {values.map((v) => (
        <option key={v}>{v}</option>
      ))}
    </NativeSelect>
  );
}

function CatalogDeck({ children, count }: { children: ReactNode; count: number }) {
  const track = useRef<HTMLDivElement>(null);
  const phone = usePhoneLayout();
  const [index, setIndex] = useState(0);
  const page = Math.min(index, count - 1);
  return (
    <>
      <div
        ref={track}
        className="grid min-w-0 max-md:snap-x max-md:snap-mandatory max-md:[scrollbar-width:none] max-md:auto-cols-[100%] max-md:grid-flow-col max-md:overflow-x-auto max-md:overscroll-x-contain md:grid-cols-2 md:gap-4 xl:grid-cols-3 2xl:grid-cols-4 max-md:[&>article]:snap-start"
        onScroll={({ currentTarget: el }) => {
          if (phone && el.clientWidth)
            setIndex(Math.round(Math.abs(el.scrollLeft) / el.clientWidth));
        }}
      >
        {children}
      </div>
      {phone && count > 1 && (
        <div className="phone-deck-pager">
          <PageNavigation
            page={page}
            pageCount={count}
            hasNext={page + 1 < count}
            onPage={(next) =>
              track.current?.children
                .item(next)
                ?.scrollIntoView({ block: "nearest", inline: "start", behavior: glideOrJump() })
            }
          />
        </div>
      )}
    </>
  );
}

export function ExploreCatalog() {
  const t = useTranslations("explore");
  const common = useTranslations("common");
  const { items, shortcuts, loading, error, retry } = useExplore();
  const [query, search] = useState("");
  const [type, setType] = useState("");
  const [department, setDepartment] = useState("");
  const [category, setCategory] = useState("");
  const [tag, setTag] = useState("");
  const strip = useRef<HTMLDivElement>(null);
  useTabIndicator(strip);
  const [section, setSection] = useState("all");
  const departments = choices(items.flatMap((item) => item.departments));
  const categories = choices(items.flatMap((item) => item.agent?.categories ?? []));
  const tags = choices(items.flatMap((item) => item.agent?.tags ?? []));
  const phone = usePhoneLayout();
  const ask = useAskAgenticOS();
  const filters = (
    <>
      <NativeSelect
        className="h-(--field-height) w-auto"
        aria-label={t("types")}
        value={type}
        onChange={(event) => setType(event.target.value)}
      >
        <option value="">{t("types")}</option>
        <option value="agent">{t("agents")}</option>
        <option value="app">{t("apps")}</option>
      </NativeSelect>
      <Filter
        label={t("department")}
        values={departments}
        first={
          items.some((item) => item.organization)
            ? { value: ORGANIZATION, label: t("organization") }
            : undefined
        }
        value={department}
        onChange={setDepartment}
      />
      <Filter label={t("category")} values={categories} value={category} onChange={setCategory} />
      <Filter label={t("tag")} values={tags} value={tag} onChange={setTag} />
      {(query || type || department || category || tag) && (
        <button
          type="button"
          className="text-muted-foreground px-2 text-sm hover:underline"
          onClick={() => {
            search("");
            setType("");
            setDepartment("");
            setCategory("");
            setTag("");
          }}
        >
          {t("clear")}
        </button>
      )}
    </>
  );
  const inView = items.filter((item) => {
    if (type && (item.agent ? "agent" : "app") !== type) return false;
    if (
      department === ORGANIZATION
        ? !item.organization
        : department && !item.departments.includes(department)
    )
      return false;
    if (category && !item.agent?.categories?.includes(category)) return false;
    if (tag && !item.agent?.tags?.includes(tag)) return false;
    if (section === "pinned" && !shortcuts.pinned.includes(item.key)) return false;
    if (section === "recent" && !shortcuts.recent.includes(item.key)) return false;
    return section !== "mine" || item.departments.length > 0;
  });
  const named = inView.filter((item) => matchesSearch(query, ...textsOf(item)));
  // Nothing holds those words in a row: read them as a task, and look for who does it.
  const score = (item: CatalogItem) => (named.length ? 0 : taskScore(query, ...textsOf(item)));
  const visible = (named.length ? named : inView.filter((item) => score(item) > 0)).sort((a, b) =>
    section === "recent"
      ? shortcuts.recent.indexOf(a.key) - shortcuts.recent.indexOf(b.key)
      : score(b) - score(a) ||
        quickRank(a.key, shortcuts) - quickRank(b.key, shortcuts) ||
        Number(b.departments.length > 0) - Number(a.departments.length > 0) ||
        a.name.localeCompare(b.name),
  );
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-6 max-md:gap-3 max-md:pb-20 max-md:has-[.phone-deck-pager]:pb-36">
      <PageHeader title={t("title")} description={t("description")} />
      <div data-tour="explore" className="flex flex-wrap items-center gap-2 max-md:gap-3">
        <div
          ref={strip}
          data-tab-indicator="line"
          role="group"
          aria-label={t("title")}
          className="flex gap-1 overflow-x-auto max-md:basis-full"
        >
          {(["all", "pinned", "recent", "mine"] as const).map((key) => (
            <button
              type="button"
              key={key}
              aria-pressed={section === key}
              onClick={() => crossfade(strip.current, () => setSection(key))}
              className={cn(
                TAB_TRIGGER,
                key === section ? "bg-accent text-foreground" : "text-muted-foreground",
              )}
            >
              {t(key)}
            </button>
          ))}
        </div>
        {/* One pill of its own on a phone; on a wide screen, the rest of this line. */}
        <div data-phone-search className="flex items-center gap-2 md:contents">
          <SearchInput
            className="min-w-0 flex-1 md:ms-auto md:w-72 md:flex-none max-md:[&_input]:h-11"
            placeholder={phone ? common("search") : t("search")}
            label={t("search")}
            value={query}
            onChange={search}
          />
          <ListFilters
            compact
            below
            active={[type, department, category, tag].filter(Boolean).length}
          >
            {filters}
          </ListFilters>
        </div>
      </div>
      {error && (
        <p role="alert" className="text-sm">
          {t("failed")}{" "}
          <button type="button" className="underline" onClick={retry}>
            {common("retry")}
          </button>
        </p>
      )}
      {loading ? (
        <p role="status">{common("loading")}</p>
      ) : !error && !visible.length ? (
        <div className="flex flex-col items-center gap-3 py-12">
          <p role="status" className="text-muted-foreground text-center text-sm">
            {t(section === "pinned" && !shortcuts.pinned.length ? "noPins" : "empty")}
          </p>
          {query.trim() && (
            <Button variant="secondary" onClick={() => ask(query.trim())}>
              {t("askAgenticOS")}
            </Button>
          )}
        </div>
      ) : null}
      {/* Whole or not at all: a phone stays on the card it opened with, and the
          first list to answer is not the first card. */}
      {!loading && (
        <CatalogDeck
          key={JSON.stringify([section, query, type, department, category, tag])}
          count={visible.length}
        >
          {visible.map((item) => {
            const pinned = shortcuts.pinned.includes(item.key);
            const teams = item.departments.length ? item.departments : item.groups;
            return (
              <article
                key={item.key}
                className="bg-card border-border flex min-w-0 flex-col gap-3 rounded-2xl border p-4"
              >
                <div className="flex items-center gap-3">
                  <ResourceIcon item={item} />
                  <div className="min-w-0 flex-1">
                    <h2 className="truncate font-semibold" title={item.name}>
                      {item.name}
                    </h2>
                    <p className="text-muted-foreground text-xs">
                      {t(item.agent ? "agent" : "app")}
                    </p>
                  </div>
                  <button
                    type="button"
                    aria-pressed={pinned}
                    title={t(pinned ? "unpin" : "pin", { name: item.name })}
                    aria-label={t(pinned ? "unpin" : "pin", { name: item.name })}
                    onClick={() => shortcuts.pin(item.key)}
                    className="hover:bg-foreground/5 flex size-8 shrink-0 items-center justify-center rounded-lg max-md:size-11"
                  >
                    <Pin
                      aria-hidden
                      className={cn("size-4", pinned ? "fill-current" : "text-muted-foreground")}
                    />
                  </button>
                </div>
                {item.description && (
                  <p className="text-muted-foreground line-clamp-2 text-sm">{item.description}</p>
                )}
                <div className="border-border mt-auto flex items-center justify-between gap-3 border-t pt-3">
                  <span className="text-muted-foreground flex min-w-0 items-center gap-2 text-xs">
                    <UsersRound className="size-3.5 shrink-0" aria-hidden />
                    <span className="truncate" title={teams.join(", ")}>
                      {teams.join(", ") || t(item.organization ? "organization" : "direct")}
                    </span>
                  </span>
                  <Link
                    className="max-md:bg-primary max-md:text-primary-foreground inline-flex shrink-0 items-center gap-1 text-sm font-medium hover:underline max-md:min-h-11 max-md:rounded-xl max-md:px-4"
                    href={item.href}
                    onClick={() => shortcuts.visit(item.key)}
                  >
                    {t(item.agent ? "chat" : "open")}
                    <ArrowUpRight className="size-4" aria-hidden />
                  </Link>
                </div>
              </article>
            );
          })}
        </CatalogDeck>
      )}
    </div>
  );
}

export function SidebarPins({ onNavigate }: { onNavigate?: () => void }) {
  const { pinned } = useQuickAccess();
  return pinned.length ? <AuthorizedPins onNavigate={onNavigate} /> : null;
}

function AuthorizedPins({ onNavigate }: { onNavigate?: () => void }) {
  const { items, shortcuts } = useExplore(true);
  const t = useTranslations("explore");
  const pins = items
    .filter((item) => shortcuts.pinned.includes(item.key))
    .sort((a, b) => quickRank(a.key, shortcuts) - quickRank(b.key, shortcuts));
  if (!pins.length) return null;
  return (
    <div>
      <p className="text-muted-foreground px-2 py-1 text-xs font-medium">{t("pinned")}</p>
      {pins.map((item) => (
        <div
          key={item.key}
          className="group hover:bg-foreground/5 flex items-center rounded-lg px-2"
        >
          <Link
            href={item.href}
            className="flex min-w-0 flex-1 items-center gap-2 py-1 text-sm"
            onClick={() => {
              shortcuts.visit(item.key);
              onNavigate?.();
            }}
          >
            <ResourceIcon item={item} small />
            <span className="truncate">{item.name}</span>
          </Link>
          <button
            type="button"
            aria-label={t("unpin", { name: item.name })}
            className="text-muted-foreground p-1 opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
            onClick={() => shortcuts.pin(item.key)}
          >
            <PinOff className="size-3.5" aria-hidden />
          </button>
        </div>
      ))}
    </div>
  );
}

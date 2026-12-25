"use client";

import { useRef, useState, type ReactNode } from "react";
import { useTabIndicator } from "@/components/ui/use-tab-indicator";
import { ListFilters } from "@/components/ui/list-filters";
import { PageNavigation } from "@/components/ui/pagination-bar";
import { glideOrJump } from "@/lib/motion";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { ArrowUpRight, Check, ChevronDown, Pin, PinOff, UsersRound } from "lucide-react";
import { AppIcon } from "@/components/icons/product-icons";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { Button, SearchInput } from "@/components/ui";
import { TAB_TRIGGER } from "@/components/ui/control-styles";
import { NativeSelect } from "@/components/ui/native-select";
import { PageHeader } from "@/components/dashboard/page-header";
import { TaskFinder } from "./task-finder";
import { useExplore } from "@/hooks/use-explore";
import { quickRank, useQuickAccess } from "@/hooks/use-quick-access";
import { choices, matchesSearch, type CatalogItem } from "@/lib/explore";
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

function Filter({
  label,
  values,
  value,
  onChange,
}: {
  label: string;
  values: string[];
  value: string;
  onChange: (value: string) => void;
}) {
  if (!values.length && !value) return null;
  return (
    <NativeSelect
      className="h-(--field-height) w-auto max-w-full md:max-w-52"
      aria-label={label}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    >
      <option value="">{label}</option>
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

/** A catalogue longer than this opens folded under what is recommended. */
const FOLDS_OVER = 6;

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
  // The whole catalogue is a click away once the finder above it has something to
  // recommend; a short one needs no folding.
  const [unfolded, setUnfolded] = useState(false);
  const agentCount = items.filter((item) => item.agent).length;
  const folds = agentCount > 0 && items.length > FOLDS_OVER;
  const open = !folds || unfolded;
  const departments = choices(items.flatMap((item) => item.departments));
  const categories = choices(items.flatMap((item) => item.agent?.categories ?? []));
  const tags = choices(items.flatMap((item) => item.agent?.tags ?? []));
  const phone = usePhoneLayout();
  const activeFilters = [department, category, tag].filter(Boolean).length;
  const moreFilters = (
    <>
      <Filter
        label={t("department")}
        values={departments}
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
  const visible = items
    .filter((item) => {
      if (type && (item.agent ? "agent" : "app") !== type) return false;
      if (department && !item.departments.includes(department)) return false;
      if (category && !item.agent?.categories?.includes(category)) return false;
      if (tag && !item.agent?.tags?.includes(tag)) return false;
      if (section === "pinned" && !shortcuts.pinned.includes(item.key)) return false;
      if (section === "recent" && !shortcuts.recent.includes(item.key)) return false;
      if (section === "mine" && !item.departments.length) return false;
      if (section === "organization" && !item.organization) return false;
      return matchesSearch(
        query,
        item.name,
        item.description,
        ...item.departments,
        ...(item.agent?.tags ?? []),
        ...(item.agent?.categories ?? []),
      );
    })
    .sort((a, b) =>
      section === "recent"
        ? shortcuts.recent.indexOf(a.key) - shortcuts.recent.indexOf(b.key)
        : quickRank(a.key, shortcuts) - quickRank(b.key, shortcuts) || a.name.localeCompare(b.name),
    );
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-5 max-md:gap-3 max-md:pb-20 max-md:has-[.phone-deck-pager]:pb-36">
      <PageHeader title={t("title")} description={t("description")} />
      {!loading && <TaskFinder items={items} shortcuts={shortcuts} />}
      {folds && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-[15px] font-semibold">
            {t("finder.everything", { count: items.length })}
          </h2>
          <Button variant="secondary" aria-expanded={open} onClick={() => setUnfolded(!unfolded)}>
            <ChevronDown className={cn("transition-transform", open && "rotate-180")} aria-hidden />
            {t(open ? "finder.hideAll" : "finder.showAll")}
          </Button>
        </div>
      )}
      <div className={open ? "contents" : "hidden"}>
        <div data-tour="explore" className="space-y-4">
          <div
            ref={strip}
            data-tab-indicator="line"
            role="group"
            aria-label={t("title")}
            className="flex gap-1 overflow-x-auto"
          >
            {(["all", "pinned", "recent", "mine", "organization"] as const).map((key) => (
              <button
                type="button"
                key={key}
                aria-pressed={section === key}
                onClick={() => setSection(key)}
                className={cn(
                  TAB_TRIGGER,
                  key === section ? "bg-accent text-foreground" : "text-muted-foreground",
                )}
              >
                {t(key)}
              </button>
            ))}
          </div>
          <div data-phone-search className="flex flex-wrap items-center gap-2">
            <SearchInput
              className="min-w-0 flex-1 md:w-72 md:flex-none max-md:[&_input]:h-11"
              placeholder={phone ? common("search") : t("search")}
              label={t("search")}
              value={query}
              onChange={search}
            />
            {phone ? (
              <ListFilters compact active={activeFilters + Number(Boolean(type))}>
                <fieldset className="grid gap-1.5">
                  <legend className="sr-only">{t("types")}</legend>
                  {(["", "agent", "app"] as const).map((value) => (
                    <button
                      type="button"
                      key={value}
                      aria-pressed={type === value}
                      onClick={() => setType(value)}
                      className="aria-pressed:bg-control flex min-h-11 items-center gap-2 rounded-xl px-3 text-start text-sm"
                    >
                      {t(value === "agent" ? "agents" : value === "app" ? "apps" : "types")}
                      {type === value && <Check className="ms-auto size-4" aria-hidden />}
                    </button>
                  ))}
                </fieldset>
                {moreFilters}
              </ListFilters>
            ) : (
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
                {moreFilters}
              </>
            )}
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
          <p role="status" className="text-muted-foreground py-12 text-center text-sm">
            {t(section === "pinned" ? "noPins" : "empty")}
          </p>
        ) : null}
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
                <p className="text-muted-foreground line-clamp-2 text-sm">
                  {item.description || t(item.agent ? "agent" : "appFallback")}
                </p>
                <div className="border-border mt-auto flex items-center justify-between gap-3 border-t pt-3">
                  <span className="text-muted-foreground flex min-w-0 items-center gap-1.5 text-xs">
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
      </div>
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

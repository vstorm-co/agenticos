"use client";

import { useListSize } from "@/hooks/use-list-size";
import { CatalogLoading } from "@/components/states/catalog-loading";
import { useRef, useState } from "react";
import { useTabIndicator } from "@/components/ui/use-tab-indicator";
import { ListFilters } from "@/components/ui/list-filters";
import { SCROLL_FADE, useScrollFade } from "@/components/ui/scroll-fade";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { Pin, PinOff, LayoutGrid, Shapes, Tag, Users, type LucideIcon } from "lucide-react";
import { AppIcon } from "@/components/icons/product-icons";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { AgentCard } from "@/components/agents/agent-card";
import { ArtifactCard } from "@/components/artifacts/artifact-card";
import { ProjectCard } from "@/components/projects/project-card";
import { ProjectAvatar } from "@/components/projects/project-avatar";
import { TableCard } from "@/components/tables/home/recent-tables";
import { ResourceIcon } from "@/components/ui/resource-icon";
import { Button, SearchInput, Skeleton } from "@/components/ui";
import { TAB_TRIGGER } from "@/components/ui/control-styles";
import { PageToolbar } from "@/components/ui/page-toolbar";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { PageHeader } from "@/components/dashboard/page-header";
import { useAskAgenticOS } from "@/hooks/use-ask-agenticos";
import { useExplore } from "@/hooks/use-explore";
import { quickRank, useQuickAccess } from "@/hooks/use-quick-access";
import { CATALOG_KINDS, choices, kindOf, matchesSearch, type CatalogItem } from "@/lib/explore";
import { taskScore } from "@/lib/listed-results";
import { crossfade } from "@/lib/page-swap";
import { cn } from "@/lib/utils";

function PinIcon({ item }: { item: CatalogItem }) {
  if (item.agent)
    return (
      <AgentAvatar
        agentId={item.agent.id}
        slug={item.agent.slug}
        colorSlot={item.agent.avatar_color}
        hasAvatar={item.agent.has_avatar}
        size="sm"
      />
    );
  if (item.project) return <ProjectAvatar name={item.project.name} size="sm" />;
  return (
    <span className="bg-foreground/5 flex size-6 shrink-0 items-center justify-center rounded-lg">
      {item.table ? (
        <ResourceIcon kind="table" icon={item.table.icon} className="size-6 rounded-lg" />
      ) : (
        <AppIcon className="size-4" aria-hidden />
      )}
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

/** A select has no empty value to hold, so "everything" goes by a name of its own. */
const EVERY = "@every";

function Filter({
  icon,
  label,
  options,
  value,
  onChange,
}: {
  icon: LucideIcon;
  label: string;
  options: { value: string; label: string }[];
  value: string;
  onChange: (value: string) => void;
}) {
  const t = useTranslations("explore");
  if (!options.length && !value) return null;
  return (
    <Select value={value || EVERY} onValueChange={(next) => onChange(next === EVERY ? "" : next)}>
      <SelectTrigger icon={icon} aria-label={label}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={EVERY}>{t("every")}</SelectItem>
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

const plain = (values: string[]) => values.map((value) => ({ value, label: value }));

export function ExploreCatalog() {
  const t = useTranslations("explore");
  const common = useTranslations("common");
  const { items, shortcuts, loading, error, retry } = useExplore();
  useListSize("explore", loading || error ? undefined : items.length);
  const [query, search] = useState("");
  const [type, setType] = useState("");
  const [department, setDepartment] = useState("");
  const [category, setCategory] = useState("");
  const [tag, setTag] = useState("");
  const strip = useRef<HTMLDivElement>(null);
  useTabIndicator(strip);
  useScrollFade(strip);
  const [section, setSection] = useState("all");
  const departments = choices(items.flatMap((item) => item.departments));
  const categories = choices(items.flatMap((item) => item.agent?.categories ?? []));
  const tags = choices(items.flatMap((item) => item.agent?.tags ?? []));
  const phone = usePhoneLayout();
  const ask = useAskAgenticOS();
  const filters = (
    <>
      <Filter
        icon={Shapes}
        label={t("types")}
        options={CATALOG_KINDS.filter((kind) => items.some((item) => kindOf(item) === kind)).map(
          (kind) => ({ value: kind, label: t(`kinds.${kind}`) }),
        )}
        value={type}
        onChange={setType}
      />
      <Filter
        icon={Users}
        label={t("department")}
        options={[
          ...(items.some((item) => item.organization)
            ? [{ value: ORGANIZATION, label: t("organization") }]
            : []),
          ...plain(departments),
        ]}
        value={department}
        onChange={setDepartment}
      />
      <Filter
        icon={LayoutGrid}
        label={t("category")}
        options={plain(categories)}
        value={category}
        onChange={setCategory}
      />
      <Filter icon={Tag} label={t("tag")} options={plain(tags)} value={tag} onChange={setTag} />
      {(query || type || department || category || tag) && (
        <Button
          variant="ghost"
          onClick={() => {
            search("");
            setType("");
            setDepartment("");
            setCategory("");
            setTag("");
          }}
        >
          {t("clear")}
        </Button>
      )}
    </>
  );
  const inView = items.filter((item) => {
    if (type && kindOf(item) !== type) return false;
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
    <div className="flex min-w-0 flex-1 flex-col gap-6 max-md:gap-3">
      <PageHeader title={t("title")} description={t("description")} />
      <PageToolbar>
        <div data-tour="explore" className="flex flex-wrap items-center gap-2 max-md:gap-3">
          <div
            ref={strip}
            data-tab-indicator="line"
            role="group"
            aria-label={t("title")}
            className={cn(
              "flex min-w-0 scrollbar-none gap-1 overflow-x-auto max-md:basis-full [&>*]:shrink-0",
              SCROLL_FADE,
            )}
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
          <div data-phone-search className="flex items-center gap-2">
            <SearchInput
              className="min-w-0 flex-1 md:w-72 md:flex-none max-md:[&_input]:h-11"
              placeholder={phone ? common("search") : t("search")}
              label={t("search")}
              value={query}
              onChange={search}
            />
            <ListFilters active={[type, department, category, tag].filter(Boolean).length}>
              {filters}
            </ListFilters>
          </div>
        </div>
      </PageToolbar>
      {error && (
        <p role="alert" className="text-sm">
          {t("failed")}{" "}
          <button type="button" className="underline" onClick={retry}>
            {common("retry")}
          </button>
        </p>
      )}
      {loading ? (
        <div>
          <Skeleton className="mb-3 h-5 w-16 max-md:mb-2" />
          <CatalogLoading kind="explore" />
        </div>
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
      {!loading &&
        CATALOG_KINDS.map((kind) => {
          const listed = visible.filter((item) => kindOf(item) === kind);
          if (!listed.length) return null;
          return (
            <section key={kind} aria-labelledby={`explore-${kind}`} className="min-w-0">
              <h2 id={`explore-${kind}`} className="mb-3 text-sm font-semibold max-md:mb-2">
                {t(`kinds.${kind}`)}
              </h2>
              <ul className="grid min-w-0 gap-4 max-md:gap-2 md:auto-rows-fr md:grid-cols-2 xl:grid-cols-3">
                {listed.map((item) => {
                  const pinned = shortcuts.pinned.includes(item.key);
                  return (
                    <li
                      key={item.key}
                      className="relative min-w-0 max-md:flex max-md:items-center [&_[data-preview-status]]:hidden max-md:[&>:first-child]:min-w-0 max-md:[&>:first-child]:flex-1"
                      onClickCapture={(event) => {
                        if (event.target instanceof Element && event.target.closest("a"))
                          shortcuts.visit(item.key);
                      }}
                    >
                      <ItemCard
                        item={item}
                        onAsk={(question) => {
                          shortcuts.visit(item.key);
                          ask(question, item.agent?.id);
                        }}
                      />
                      <button
                        type="button"
                        aria-pressed={pinned}
                        title={t(pinned ? "unpin" : "pin", { name: item.name })}
                        aria-label={t(pinned ? "unpin" : "pin", { name: item.name })}
                        onClick={() => shortcuts.pin(item.key)}
                        className="md:bg-card/90 focus-visible:ring-ring flex size-8 shrink-0 items-center justify-center rounded-full outline-none focus-visible:ring-2 max-md:size-11 md:absolute md:end-3 md:top-3"
                      >
                        <Pin
                          aria-hidden
                          className={cn(
                            "size-4",
                            pinned ? "fill-current" : "text-muted-foreground",
                          )}
                        />
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}
    </div>
  );
}

/** The card the item has on its own page, so one thing looks the same wherever it is found. */
function ItemCard({ item, onAsk }: { item: CatalogItem; onAsk: (question: string) => void }) {
  if (item.agent)
    return (
      <AgentCard
        agent={item.agent}
        start={{ href: item.href, question: item.agent.starters?.[0], onAsk }}
      />
    );
  if (item.app) return <ArtifactCard artifact={item.app} />;
  if (item.project) return <ProjectCard project={item.project} />;
  return item.table ? <TableCard table={item.table} /> : null;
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
    <div className="mt-3 flex flex-col gap-0.5">
      <p className="text-muted-foreground touch:min-h-10 flex h-7 items-center px-3 text-xs font-medium">
        {t("pinned")}
      </p>
      {pins.map((item) => (
        <div
          key={item.key}
          className="group text-foreground/80 hover:text-foreground hover:bg-foreground/5 touch:min-h-11 flex h-8 items-center rounded-lg px-3 transition-colors"
        >
          <Link
            href={item.href}
            className="-ms-1 flex h-full min-w-0 flex-1 items-center gap-1 text-sm"
            onClick={() => {
              shortcuts.visit(item.key);
              onNavigate?.();
            }}
          >
            <PinIcon item={item} />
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

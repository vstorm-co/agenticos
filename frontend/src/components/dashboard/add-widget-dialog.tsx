"use client";

import { Check, Plus, Search } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, Input } from "@/components/ui";
import { TAB_TRIGGER } from "@/components/ui/control-styles";
import { SCROLL_FADE, useScrollFade } from "@/components/ui/scroll-fade";
import type { Period } from "@/lib/dashboard/period";
import {
  CATEGORY_ORDER,
  type WidgetCategory,
  type WidgetDef,
  type WidgetId,
} from "@/lib/dashboard/registry";
import { DIALOG_BROAD, DIALOG_COLUMN } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import { CardContext } from "./card-context";
import { WIDGET_COMPONENTS } from "./widgets";

interface AddWidgetDialogProps {
  catalog: WidgetDef[];
  period: Period;
  /** The cards on the page already: one press more takes them off it. */
  placed: ReadonlySet<WidgetId>;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onToggle: (widget: WidgetId) => void;
}

const STILL = { still: true };

/** Every card this reader may have, drawn small with their own data. */
export function AddWidgetDialog({
  catalog,
  period,
  placed,
  open,
  onOpenChange,
  onToggle,
}: AddWidgetDialogProps) {
  const t = useTranslations("dashboard");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<WidgetCategory | null>(null);
  const strip = useRef<HTMLDivElement>(null);
  useScrollFade(strip);

  const needle = query.trim().toLowerCase();
  const shown = CATEGORY_ORDER.flatMap((group) =>
    catalog.filter(
      (def) =>
        def.category === group &&
        (category === null || category === group) &&
        t(`widgets.${def.id}.title`).toLowerCase().includes(needle),
    ),
  );
  const groups = CATEGORY_ORDER.filter((group) => catalog.some((def) => def.category === group));

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          setQuery("");
          setCategory(null);
        }
        onOpenChange(next);
      }}
    >
      <DialogContent className={cn(DIALOG_COLUMN, DIALOG_BROAD)} aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>{t("edit.addWidget")}</DialogTitle>
        </DialogHeader>
        <div className="relative">
          <Search
            className="text-muted-foreground pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2"
            aria-hidden
          />
          <Input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            aria-label={t("edit.searchLabel")}
            placeholder={t("edit.searchLabel")}
            className="ps-9"
          />
        </div>
        <div
          ref={strip}
          role="group"
          aria-label={t("edit.kinds")}
          className={cn("flex shrink-0 scrollbar-none gap-1 overflow-x-auto", SCROLL_FADE)}
        >
          {[null, ...groups].map((group) => (
            <button
              key={group ?? "all"}
              type="button"
              aria-pressed={category === group}
              onClick={() => setCategory(group)}
              className={cn(
                TAB_TRIGGER,
                category === group ? "bg-accent text-foreground" : "text-muted-foreground",
              )}
            >
              {t(`edit.groups.${group ?? "all"}`)}
            </button>
          ))}
        </div>
        <div className="-mx-1 min-h-0 flex-1 overflow-y-auto px-1 pb-1">
          {shown.length === 0 ? (
            <p className="text-muted-foreground py-12 text-center text-sm">
              {t("edit.noResults", { query: query.trim() })}
            </p>
          ) : (
            <ul className="grid grid-cols-2 gap-4 md:grid-cols-3">
              {shown.map((def) => (
                <CatalogCard
                  key={def.id}
                  widget={def.id}
                  period={period}
                  added={placed.has(def.id)}
                  onToggle={() => onToggle(def.id)}
                />
              ))}
            </ul>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

function CatalogCard({
  widget,
  period,
  added,
  onToggle,
}: {
  widget: WidgetId;
  period: Period;
  added: boolean;
  onToggle: () => void;
}) {
  const t = useTranslations("dashboard");
  const item = useRef<HTMLLIElement>(null);
  // Each preview is the live card and asks its own questions, so one is drawn
  // only once it has been scrolled to.
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    if (!item.current) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) setSeen(true);
      },
      { rootMargin: "200px" },
    );
    observer.observe(item.current);
    return () => observer.disconnect();
  }, []);
  const Widget = WIDGET_COMPONENTS[widget];
  const title = t(`widgets.${widget}.title`);

  return (
    <li ref={item} className="group/card relative min-w-0">
      <div
        inert
        aria-hidden
        className={cn(
          "bg-background group-hover/card:border-foreground/25 relative h-40 overflow-hidden rounded-xl border transition-colors max-md:h-32",
          added && "border-foreground/40",
        )}
      >
        {seen ? (
          <div className="absolute start-3 top-3 h-80 w-[25rem] origin-top-left scale-[0.62] max-md:scale-50 rtl:origin-top-right">
            <CardContext value={STILL}>
              <Widget title={title} period={period} />
            </CardContext>
          </div>
        ) : null}
      </div>
      <button
        type="button"
        aria-pressed={added}
        aria-label={title}
        onClick={onToggle}
        className="focus-visible:before:ring-ring flex min-h-10 w-full items-center gap-2 text-start text-sm font-medium outline-none before:absolute before:inset-0 before:rounded-xl focus-visible:before:ring-2"
      >
        <span className="min-w-0 flex-1 truncate">{title}</span>
        {added ? (
          <span className="text-muted-foreground flex shrink-0 items-center gap-1 text-xs font-normal">
            <Check className="size-4" aria-hidden />
            <span className="max-md:sr-only">{t("edit.added")}</span>
          </span>
        ) : (
          <Plus className="text-muted-foreground size-4 shrink-0" aria-hidden />
        )}
      </button>
    </li>
  );
}

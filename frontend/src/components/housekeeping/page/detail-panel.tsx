"use client";

import { useEffect, useEffectEvent, useRef } from "react";
import { ArrowLeft, ChevronLeft, ChevronRight, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { byPriority, resourceHref } from "@/components/dashboard/widgets/housekeeping-links";
import { ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { usePermissions, useResizablePanel } from "@/hooks";
import {
  useHousekeepingItem,
  usePrefetchHousekeepingItems,
} from "@/hooks/use-housekeeping-findings";
import { useTenantId } from "@/hooks/use-organizations";
import { ApiError } from "@/lib/api-error";
import type { HousekeepingFinding, HousekeepingItem } from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import { DetailActions } from "./detail-actions";
import { DetailActivity } from "./detail-activity";
import { DetailEstate } from "./detail-estate";
import { DetailHeader, DetailHistory, DetailNext, DetailWhy } from "./detail-sections";
import { hiddenHref } from "./hidden-tab";
import { itemRef, type ItemRef } from "./tabs";

const DEFAULT_WIDTH = 480;
const MIN_WIDTH = 400;
const MAX_WIDTH = 720;
const STORAGE_KEY = "housekeepingDetailWidth";
const KEYBOARD_STEP = 32;
const HEADING_ID = "hk-detail-heading";

/**
 * Where the open card sits in the list it was opened from: null when it has left that
 * list, undefined when it was opened from History, which lists no cards.
 */
export interface PanelPosition {
  index: number;
  total: number;
  title: string;
}

/**
 * The Housekeeping page's docked inspector: one resource beside the list it was opened
 * from, stepped through with the arrows on screen or on the keyboard, closed with Esc,
 * the close button or Back. Not a dialog: the list stays readable and Tab carries on
 * into the page.
 */
export function DetailPanel({
  item,
  position,
  prev,
  next,
  onStep,
  onClose,
  moneyVisible,
}: {
  item: ItemRef;
  position: PanelPosition | null | undefined;
  prev: ItemRef | null;
  next: ItemRef | null;
  onStep: (to: ItemRef) => void;
  onClose: () => void;
  moneyVisible: boolean;
}) {
  const t = useTranslations("housekeeping.detail");
  const tc = useTranslations("common");
  const { width, isDragging, onMouseDown, resizeBy } = useResizablePanel({
    storageKey: STORAGE_KEY,
    defaultWidth: DEFAULT_WIDTH,
    min: MIN_WIDTH,
    max: MAX_WIDTH,
  });
  const read = useHousekeepingItem(item.type, item.id);
  const shown = read.data;
  // A step holds the resource stepped away from until the next arrives; nothing may act
  // on the held one, or a double press would walk back and a dialog would change target.
  const settling = shown !== undefined && shown.resource_id !== item.id;
  const before = settling ? null : prev;
  const after = settling ? null : next;
  usePrefetchHousekeepingItems([
    before && itemRef(before.type, before.id),
    after && itemRef(after.type, after.id),
  ]);
  const heading = useRef<HTMLHeadingElement>(null);
  const scroller = useRef<HTMLDivElement>(null);

  const onKey = useEffectEvent((event: KeyboardEvent) => {
    // A menu, a dialog or a filled search field claims its own Esc by preventing it.
    if (event.defaultPrevented) return;
    if (event.key === "Escape") {
      onClose();
      return;
    }
    const target = event.target;
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (
      target instanceof HTMLElement &&
      (target.isContentEditable ||
        ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) ||
        target.closest(
          'button, a[href], [role="tab"], [role="button"], [role="menu"], [role="menuitem"], [role="listbox"], [role="option"], [role="slider"], [role="radiogroup"], [role="dialog"]',
        ) !== null)
    )
      return;
    const to = event.key === "ArrowLeft" ? before : after;
    if (to === null) return;
    event.preventDefault();
    onStep(to);
  });
  useEffect(() => {
    const listen = (event: KeyboardEvent) => onKey(event);
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);

  const shownId = shown?.resource_id;
  useEffect(() => {
    if (shownId === undefined) return;
    scroller.current!.scrollTop = 0;
    heading.current?.focus({ preventScroll: true });
  }, [shownId]);

  let body;
  if (read.error && !settling)
    body = (
      <div className="space-y-3 p-5">
        {read.error instanceof ApiError && read.error.status === 404 ? (
          <p className="text-sm">{t("notFound")}</p>
        ) : (
          <ErrorState
            description={t("loadFailed")}
            cta={{ label: tc("retry"), onClick: () => void read.refetch() }}
          />
        )}
        <Button type="button" variant="outline" size="sm" onClick={onClose}>
          {t("close")}
        </Button>
      </div>
    );
  else if (shown === undefined) body = <LoadingState variant="pending" />;
  else
    body = (
      <Body
        key={shown.resource_id}
        item={shown}
        moneyVisible={moneyVisible}
        headingRef={heading}
        settling={settling}
        onRemoved={onClose}
      />
    );

  return (
    <aside
      aria-labelledby={shown && !read.error ? HEADING_ID : undefined}
      aria-label={shown && !read.error ? undefined : t("label")}
      data-testid="housekeeping-detail"
      style={{ "--hk-panel-width": `${width}px` } as React.CSSProperties}
      className="border-border bg-card @container relative flex w-full flex-col overflow-hidden rounded-xl border @[62rem]/hk:sticky @[62rem]/hk:top-4 @[62rem]/hk:max-h-[calc(100dvh-4.5rem)] @[62rem]/hk:w-[var(--hk-panel-width)]"
    >
      <button
        type="button"
        aria-label={t("resize")}
        onMouseDown={onMouseDown}
        onKeyDown={(event) => {
          if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
          event.preventDefault();
          event.stopPropagation();
          resizeBy(event.key === "ArrowLeft" ? KEYBOARD_STEP : -KEYBOARD_STEP);
        }}
        className={cn(
          "group absolute top-0 left-0 z-20 hidden h-full w-1.5 cursor-col-resize @[62rem]/hk:block",
          "focus-visible:bg-primary/40 focus-visible:outline-none",
          isDragging && "bg-foreground/20",
        )}
      >
        <span className="bg-foreground/0 group-hover:bg-foreground/15 absolute top-1/2 left-1/2 h-12 w-1 -translate-x-1/2 -translate-y-1/2 rounded-full transition-colors" />
      </button>
      <div className="flex items-center gap-1 border-b px-3 py-2">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="@[62rem]/hk:hidden"
          onClick={onClose}
        >
          <ArrowLeft aria-hidden className="size-4" />
          {t("back")}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label={t("stepPrevious")}
          disabled={before === null}
          onClick={() => onStep(before!)}
        >
          <ChevronLeft aria-hidden className="size-4" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label={t("stepNext")}
          disabled={after === null}
          onClick={() => onStep(after!)}
        >
          <ChevronRight aria-hidden className="size-4" />
        </Button>
        <span className="text-muted-foreground min-w-0 flex-1 truncate text-xs">
          {position === null && t("notInList")}
          {position &&
            t("position", {
              index: position.index + 1,
              total: position.total,
              title: position.title,
            })}
        </span>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label={t("close")}
          className="hidden @[62rem]/hk:inline-flex"
          onClick={onClose}
        >
          <X aria-hidden className="size-4" />
        </Button>
      </div>
      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto">
        {body}
      </div>
      <p className="text-muted-foreground hidden border-t px-4 py-2 text-[11px] @[62rem]/hk:block">
        {t.rich("footer", {
          key: (chunks) => (
            <kbd className="bg-muted rounded border px-1 font-mono text-[10px]">{chunks}</kbd>
          ),
        })}
      </p>
    </aside>
  );
}

/** A pseudo-suggestion naming the resource, for the link builder when it has none open. */
function openHref(item: HousekeepingItem, lead: HousekeepingFinding | null, orgId: string | null) {
  if (lead !== null) return resourceHref(lead, orgId);
  return hiddenHref(
    {
      resource_type: item.resource_type,
      resource_id: item.resource_id,
      resource_name: item.name,
      identity: item.identity,
      parent_id: item.parent_id,
    },
    orgId,
  );
}

function Body({
  item,
  moneyVisible,
  headingRef,
  settling,
  onRemoved,
}: {
  item: HousekeepingItem;
  moneyVisible: boolean;
  headingRef: React.Ref<HTMLHeadingElement>;
  settling: boolean;
  onRemoved: () => void;
}) {
  const tWidget = useTranslations("dashboard.widgets.housekeeping");
  const orgId = useTenantId();
  const { can } = usePermissions();
  const suggestions = byPriority(item.suggestions);
  const lead = suggestions[0] ?? null;
  const href = openHref(item, lead, orgId);
  const member = !can(Perm.orgSettings);
  const flagged = item.suggestions.find((finding) => finding.rule === "agent_expensive_model");
  const flaggedModel = typeof flagged?.params.profile === "string" ? flagged.params.profile : null;
  return (
    <div
      inert={settling}
      className={cn("divide-border divide-y transition-opacity", settling && "opacity-60")}
    >
      <div className="p-5">
        <DetailHeader
          item={item}
          href={href}
          moneyVisible={moneyVisible}
          showOwner={!member}
          headingId={HEADING_ID}
          headingRef={headingRef}
        />
      </div>
      <div className="p-5">
        <DetailActivity item={item} flaggedModel={flaggedModel} />
      </div>
      {suggestions.length > 0 && (
        <div className="p-5">
          <DetailWhy suggestions={suggestions} moneyVisible={moneyVisible} />
        </div>
      )}
      {item.resource_type === "member" && (
        <div className="p-5">
          <DetailEstate membershipId={item.resource_id} onRemoved={onRemoved} />
        </div>
      )}
      <div className="p-5">
        <DetailNext item={item} member={member} />
      </div>
      <div className="p-5">
        <DetailActions
          item={item}
          lead={lead}
          open={{ key: "open", label: tWidget("open"), href }}
          moneyVisible={moneyVisible}
        />
      </div>
      <div className="p-5">
        <DetailHistory item={item} />
      </div>
    </div>
  );
}

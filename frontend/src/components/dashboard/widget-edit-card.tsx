"use client";

import { GripVertical, MoreHorizontal } from "lucide-react";
import { useTranslations } from "next-intl";
import { type PointerEvent as ReactPointerEvent, useEffect, useId, useRef, useState } from "react";
import { Button, Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { nearestSpan, spanCols } from "@/lib/dashboard/layouts";
import { resolvePreset, type Period } from "@/lib/dashboard/period";
import type { CardWidth } from "@/lib/dashboard/registry";
import { cn } from "@/lib/utils";
import { CardContext } from "./card-context";
import { CardSettings, type CardSettingsProps } from "./card-settings";
import { WIDGET_COMPONENTS } from "./widgets";

interface WidgetEditProps extends Omit<CardSettingsProps, "onWidth"> {
  dragging: boolean;
  /** A card held over this one: releasing it swaps the two. */
  dropTarget: boolean;
  onWidth: (span: CardWidth) => void;
}

function Grip({ className }: { className?: string }) {
  return (
    <span
      data-grip
      role="presentation"
      aria-hidden
      className={cn(
        "text-muted-foreground grid size-8 shrink-0 cursor-grab touch-none place-items-center active:cursor-grabbing",
        className,
      )}
    >
      <GripVertical className="size-4" />
    </span>
  );
}

/**
 * A card while its page is being arranged: the live card, lying still, with a
 * grip and a menu at the end of its title row and one corner to widen it by.
 */
export function WidgetEditCard({
  period,
  dragging,
  dropTarget,
  onWidth,
  ...settings
}: WidgetEditProps & { period: Period }) {
  const t = useTranslations("dashboard");
  const { entry } = settings;
  const title = t(`widgets.${entry.widget}.title`);
  const Widget = WIDGET_COMPONENTS[entry.widget];
  const card = useRef<HTMLDivElement>(null);
  const teardown = useRef<(() => void) | null>(null);
  useEffect(() => () => teardown.current?.(), []);

  const startResize = (event: ReactPointerEvent) => {
    event.preventDefault();
    event.stopPropagation();
    if (!card.current) return;
    const { width } = card.current.getBoundingClientRect();
    const column = width / spanCols(entry.span);
    const startX = event.clientX;
    const forwards = getComputedStyle(card.current).direction === "rtl" ? -1 : 1;
    const move = (moved: PointerEvent) =>
      onWidth(nearestSpan((width + forwards * (moved.clientX - startX)) / column));
    const finish = (ended?: PointerEvent) => {
      if (ended?.type === "pointercancel") onWidth(entry.span);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", finish);
      window.removeEventListener("pointercancel", finish);
      teardown.current = null;
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", finish);
    window.addEventListener("pointercancel", finish);
    teardown.current = finish;
  };

  return (
    <div
      ref={card}
      className={cn(
        "dash-editable relative h-full cursor-grab rounded-2xl transition select-none active:cursor-grabbing",
        dragging && "dash-dragging",
        dropTarget && "ring-foreground/40 ring-2",
      )}
    >
      <CardContext
        value={{
          still: true,
          controls: (
            <>
              <Grip />
              <Popover>
                <PopoverTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    data-no-drag
                    className="text-muted-foreground hover:text-foreground size-8"
                    aria-label={t("edit.optionsFor", { title })}
                  >
                    <MoreHorizontal aria-hidden />
                  </Button>
                </PopoverTrigger>
                <PopoverContent align="end" data-no-drag className="w-72">
                  <CardSettings {...settings} onWidth={onWidth} />
                </PopoverContent>
              </Popover>
            </>
          ),
        }}
      >
        <Widget
          title={title}
          period={entry.options?.period ? resolvePreset(entry.options.period) : period}
          options={entry.options}
        />
      </CardContext>
      <span
        data-resize
        role="presentation"
        aria-hidden
        onPointerDown={startResize}
        className="absolute end-0 bottom-0 z-10 grid size-8 cursor-ew-resize touch-none place-items-center"
      >
        <span className="border-muted-foreground size-2.5 rounded-ee border-e-2 border-b-2" />
      </span>
    </div>
  );
}

/** The same card on a phone: a line in a list, its settings opening under it. */
export function WidgetEditRow({
  dragging,
  dropTarget,
  onWidth: _width,
  ...settings
}: WidgetEditProps) {
  const t = useTranslations("dashboard");
  const id = useId();
  const [open, setOpen] = useState(false);
  const title = t(`widgets.${settings.entry.widget}.title`);
  return (
    <div
      className={cn(
        "bg-card select-none",
        dragging && "dash-dragging",
        dropTarget && "bg-foreground/[0.06]",
      )}
    >
      <div className="flex min-h-16 items-center gap-1 px-2">
        <Grip className="size-11" />
        <span className="min-w-0 flex-1 truncate font-medium">{title}</span>
        <Button
          variant="ghost"
          size="icon"
          data-no-drag
          className="text-muted-foreground size-11"
          aria-label={t("edit.optionsFor", { title })}
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen((current) => !current)}
        >
          <MoreHorizontal aria-hidden />
        </Button>
      </div>
      {open ? (
        <div id={id} data-no-drag className="px-4 pt-1 pb-4">
          <CardSettings {...settings} />
        </div>
      ) : null}
    </div>
  );
}

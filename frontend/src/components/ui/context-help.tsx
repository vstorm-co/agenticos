"use client";

import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { Info } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";
import { Popover, PopoverContent, PopoverTrigger } from "./popover";
import { Button } from "./button";

/** How long a mouse rests on the mark before the help opens: a pass over it is not a question. */
const HOVER_OPEN_MS = 300;
/** Time to travel from the mark into the open help without it closing under the pointer. */
const HOVER_CLOSE_MS = 200;

/**
 * Explanatory copy on demand; errors and field requirements stay beside their controls.
 *
 * Opens when a mouse rests on the mark, as an info mark is expected to, and on
 * a click, a tap or the keyboard. Opened by hovering, it leaves the focus where
 * it was and closes once the pointer leaves both the mark and the help; opened
 * any other way it stays until dismissed. Asking, or a click in the help, is not a
 * click on the row the mark stands in.
 *
 * `mark` stands in the text around it in place of the info icon, and needs a
 * `label` that says more than the sign does.
 */
export function ContextHelp({
  children,
  action,
  mark,
  label,
}: {
  children?: ReactNode;
  action?: { label: string; icon: ReactNode; onClick: () => void };
} & ({ mark: string; label: string } | { mark?: undefined; label?: undefined })) {
  const [open, setOpen] = useState(false);
  const byHover = useRef(false);
  const timer = useRef<number | undefined>(undefined);
  const t = useTranslations("common");
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const schedule = (next: boolean, delay: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      byHover.current = next;
      setOpen(next);
    }, delay);
  };
  const enter = (event: PointerEvent) => {
    if (event.pointerType !== "mouse") return;
    if (open) window.clearTimeout(timer.current);
    else schedule(true, HOVER_OPEN_MS);
  };
  const leave = (event: PointerEvent) => {
    if (event.pointerType !== "mouse") return;
    if (open && byHover.current) schedule(false, HOVER_CLOSE_MS);
    else window.clearTimeout(timer.current);
  };

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        window.clearTimeout(timer.current);
        byHover.current = false;
        setOpen(next);
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={label ?? t("moreInformation")}
          onPointerEnter={enter}
          onPointerLeave={leave}
          onClick={(event) => {
            event.stopPropagation();
            // A click on a mark that hovering already opened keeps the help
            // open, and from then on it stays until dismissed.
            if (open && byHover.current) {
              event.preventDefault();
              window.clearTimeout(timer.current);
              byHover.current = false;
            }
          }}
          className={cn(
            "text-muted-foreground hover:text-foreground focus-visible:ring-ring touch-hit rounded-md outline-none focus-visible:ring-2",
            mark === undefined && "inline-flex size-6 shrink-0 items-center justify-center",
            // A mark can end a table's last column, where 44px centred on it would scroll the table.
            mark !== undefined && "touch:after:-right-2 touch:after:left-[calc(100%-2.25rem)]",
          )}
        >
          {mark ?? <Info className="size-4" aria-hidden />}
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="w-80 text-sm leading-relaxed"
        onPointerEnter={enter}
        onPointerLeave={leave}
        onClick={(event) => event.stopPropagation()}
        onOpenAutoFocus={(event) => {
          if (byHover.current) event.preventDefault();
        }}
      >
        {children}
        {action && (
          <Button
            type="button"
            variant="secondary"
            className="mt-3 min-h-10 w-full first:mt-0"
            onClick={() => {
              byHover.current = false;
              setOpen(false);
              action.onClick();
            }}
          >
            {action.icon}
            {action.label}
          </Button>
        )}
      </PopoverContent>
    </Popover>
  );
}

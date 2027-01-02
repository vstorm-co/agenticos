"use client";

import { IconTooltip } from "@/components/ui/tooltip";
import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
  type TouchEventHandler,
} from "react";
import { haptic } from "@/lib/mobile/haptics";
import { ChevronRight, Plus, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import {
  ActionSheetButton,
  ActionSheetGroup,
  ActionSheetHeader,
} from "@/components/ui/action-sheet";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { useComposerOverlay } from "./use-composer-overlay";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { MENU_BUTTON_HOVER, MENU_ITEM_FOCUS, MENU_ROW } from "@/components/ui/control-styles";
import { cn } from "@/lib/utils";

interface ComposerAction {
  key: string;
  icon: LucideIcon;
  label: string;
  /** Why a muted row is muted: under it on a phone, over it at a desk. */
  description?: string;
  muted?: boolean;
  disabled?: boolean;
  /** Opens beside the row at a desk, in place of `run`. */
  panel?: (close: () => void) => ReactNode;
  /** A phone's sheet shows the panel too, rather than running `run`. */
  inSheet?: boolean;
  run?: () => void;
}

const ROW = cn(
  MENU_ITEM_FOCUS,
  MENU_BUTTON_HOVER,
  MENU_ROW,
  "focus-visible:ring-ring hover:bg-foreground/[0.09] w-full text-left focus-visible:ring-2 focus-visible:ring-inset disabled:opacity-50",
);

/** A row whose choices open beside it, the menu and the chat both staying in view. */
function PanelRow({
  action,
  panel,
  open,
  onOpenChange,
  onDone,
}: {
  action: ComposerAction;
  panel: (close: () => void) => ReactNode;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDone: () => void;
}) {
  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-composer-action
          disabled={action.disabled}
          onPointerEnter={(event) => {
            if (event.pointerType === "mouse") onOpenChange(true);
          }}
          // The pointer has opened it by the time it is pressed, which would close it.
          onClick={(event) => {
            event.preventDefault();
            onOpenChange(true);
          }}
          className={cn(ROW, "data-[state=open]:bg-foreground/[0.09]")}
        >
          <action.icon className="text-muted-foreground size-4 shrink-0" aria-hidden />
          <span className="min-w-0 flex-1 truncate">{action.label}</span>
          <ChevronRight className="text-muted-foreground size-4 shrink-0" aria-hidden />
        </button>
      </PopoverTrigger>
      <PopoverContent
        data-chat-popover
        aria-label={action.label}
        side="right"
        align="start"
        sideOffset={16}
        alignOffset={-8}
        collisionPadding={12}
        className="w-80 overflow-hidden p-0"
      >
        {panel(onDone)}
      </PopoverContent>
    </Popover>
  );
}

/** Keep a tap on + as the standard sheet. A sustained press can continue
 * into a picker row, but calls and recording always require their own tap. */
function usePressAndSlide(
  panel: RefObject<HTMLDivElement | null>,
  openSheet: () => void,
  enabled: boolean,
) {
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const start = useRef<{ x: number; y: number } | null>(null);
  const selected = useRef<HTMLButtonElement | null>(null);

  function cancel() {
    if (timer.current !== null) clearTimeout(timer.current);
    timer.current = null;
    start.current = null;
    selected.current?.removeAttribute("data-slide-active");
    selected.current = null;
  }
  useEffect(() => cancel, [enabled]);

  function rowAt(x: number, y: number) {
    const button = document.elementFromPoint(x, y)?.closest("button[data-slide-picker]:enabled");
    return button instanceof HTMLButtonElement && panel.current?.contains(button) ? button : null;
  }

  const onTouchStart: TouchEventHandler<HTMLButtonElement> = (event) => {
    cancel();
    const finger = event.touches[0];
    if (!enabled || !finger || event.touches.length !== 1) return;
    start.current = { x: finger.clientX, y: finger.clientY };
    timer.current = setTimeout(() => {
      timer.current = null;
      haptic("threshold");
      openSheet();
    }, 300);
  };
  const onTouchMove: TouchEventHandler<HTMLButtonElement> = (event) => {
    const origin = start.current;
    const finger = event.touches[0];
    if (!origin || !finger || event.touches.length !== 1) return cancel();
    const distance = Math.hypot(finger.clientX - origin.x, finger.clientY - origin.y);
    if (timer.current !== null) {
      if (distance > 12) cancel();
      return;
    }
    const next = distance > 24 ? rowAt(finger.clientX, finger.clientY) : null;
    if (next === selected.current) return;
    selected.current?.removeAttribute("data-slide-active");
    selected.current = next;
    if (next) {
      next.setAttribute("data-slide-active", "");
      haptic("selection");
    }
  };
  const onTouchEnd: TouchEventHandler<HTMLButtonElement> = (event) => {
    const current = selected.current;
    const finger = event.changedTouches[0];
    if (start.current && timer.current === null) event.preventDefault();
    cancel();
    if (
      current &&
      finger &&
      !event.touches.length &&
      rowAt(finger.clientX, finger.clientY) === current
    )
      current.click();
  };
  return { onTouchStart, onTouchMove, onTouchEnd, onTouchCancel: cancel };
}

/**
 * Secondary controls use a small anchored panel, not an always-visible toolbar.
 * On a phone the panel is an action sheet from the bottom edge instead: the
 * actions and the controls as grouped rows a thumb can reach.
 */
export function ChatComposerMenu({
  actions,
  disabled,
  marked,
  children,
}: {
  actions: readonly ComposerAction[];
  disabled?: boolean;
  /** Something is chosen behind the `+` - the chat's project - named as the trigger's title. */
  marked?: string;
  children?: ReactNode;
}) {
  const input = useTranslations("chat.input");
  const common = useTranslations("common");
  const [open, setOpen] = useComposerOverlay();
  const [beside, setBeside] = useState<string | null>(null);
  const panel = useRef<HTMLDivElement>(null);
  const phone = usePhoneLayout();
  const slide = usePressAndSlide(panel, () => setOpen(true), phone && !disabled);
  const trigger = (
    <button
      type="button"
      disabled={disabled}
      data-chat-attach-trigger
      data-no-edge-swipe
      {...(phone ? slide : {})}
      aria-label={input("addToMessage")}
      title={marked}
      onClick={phone ? () => setOpen(true) : undefined}
      className="chat-attach-trigger focus-visible:ring-ring hover:bg-muted relative grid size-9 shrink-0 place-items-center rounded-full outline-none focus-visible:ring-2 max-md:touch-none max-md:select-none max-md:[-webkit-touch-callout:none]"
    >
      <Plus className="size-5 transition-transform duration-200" aria-hidden />
      {marked && (
        <span
          data-testid="composer-project-mark"
          aria-hidden
          className="bg-foreground absolute top-1.5 right-1.5 size-1.5 rounded-full"
        />
      )}
    </button>
  );

  if (phone) {
    const inside = actions.find((action) => action.inSheet && action.key === beside);
    const close = () => {
      setBeside(null);
      setOpen(false);
    };
    return (
      <>
        {trigger}
        <Sheet open={open} onOpenChange={(next) => (next ? setOpen(true) : close())}>
          <SheetContent
            side="bottom"
            focusContent
            className="bg-background overflow-hidden rounded-t-3xl aria-hidden:invisible"
          >
            <ActionSheetHeader
              title={inside?.label ?? input("addToMessage")}
              back={inside !== undefined}
              closeLabel={inside ? common("back") : input("closeSheet")}
              onClose={() => (inside ? setBeside(null) : close())}
            />
            {inside?.panel?.(close)}
            <div
              ref={panel}
              hidden={inside !== undefined}
              className="min-h-0 space-y-3 overflow-y-auto overscroll-contain px-4 pt-2 pb-4"
            >
              {actions.length > 0 && (
                <ActionSheetGroup>
                  {actions.map((action) => (
                    <ActionSheetButton
                      key={action.key}
                      slidePicker={["camera", "photos", "files", "attach", "project"].includes(
                        action.key,
                      )}
                      icon={action.icon}
                      label={action.label}
                      hint={action.muted ? action.description : undefined}
                      muted={action.muted}
                      disabled={action.disabled}
                      onClick={() => {
                        if (action.inSheet) return setBeside(action.key);
                        setOpen(false);
                        action.run?.();
                      }}
                    />
                  ))}
                </ActionSheetGroup>
              )}
              {children && <ActionSheetGroup>{children}</ActionSheetGroup>}
            </div>
          </SheetContent>
        </Sheet>
      </>
    );
  }

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setBeside(null);
        setOpen(next);
      }}
    >
      <IconTooltip label={input("addToMessage")}>
        <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      </IconTooltip>
      <PopoverContent
        ref={panel}
        tabIndex={-1}
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          panel.current?.focus({ preventScroll: true });
        }}
        onCloseAutoFocus={(event) => {
          // A row may have moved focus on, into a call's bar for one: it stays there.
          const focused = document.activeElement;
          if (focused !== document.body && !panel.current?.contains(focused))
            event.preventDefault();
        }}
        data-chat-popover
        aria-label={input("addToMessage")}
        side="bottom"
        align="start"
        sideOffset={8}
        collisionPadding={12}
        className="max-h-[min(480px,var(--radix-popover-content-available-height))] w-72 max-w-[calc(100vw-1.5rem)] overflow-y-auto rounded-2xl p-2 [&:hover>[data-composer-action]:not(:hover)]:bg-transparent!"
        onInteractOutside={(event) => {
          if (
            document.querySelector(".driver-popover") ||
            (event.target instanceof Element &&
              event.target.closest("[data-coding-account-connect]"))
          )
            event.preventDefault();
        }}
      >
        {actions.map((action) =>
          action.panel ? (
            <PanelRow
              key={action.key}
              action={action}
              panel={action.panel}
              open={beside === action.key}
              // A menu on its way out can pass under a resting pointer: a panel opened
              // then would take the focus from what the chosen row just opened.
              onOpenChange={(next) => setBeside(next && open ? action.key : null)}
              onDone={() => {
                setBeside(null);
                setOpen(false);
              }}
            />
          ) : (
            <button
              type="button"
              data-composer-action
              key={action.key}
              disabled={action.disabled}
              className={cn(ROW, action.muted && "text-muted-foreground")}
              title={action.muted ? action.description : undefined}
              onPointerEnter={() => setBeside(null)}
              onClick={() => {
                setOpen(false);
                action.run?.();
              }}
            >
              <action.icon className="text-muted-foreground size-4 shrink-0" aria-hidden />
              <span className="min-w-0 flex-1 truncate">{action.label}</span>
            </button>
          ),
        )}
        {children && <div className="border-border mt-1 border-t pt-1">{children}</div>}
      </PopoverContent>
    </Popover>
  );
}

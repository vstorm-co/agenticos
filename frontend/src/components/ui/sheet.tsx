"use client";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import * as React from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { cn } from "@/lib/utils";
import { X } from "lucide-react";
import { useTranslations } from "next-intl";
import { PhoneSheetGrip } from "./phone-sheet-grip";

interface SheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  children: React.ReactNode;
}

interface SheetContentProps {
  children: React.ReactNode;
  className?: string;
  /** `bottom` is a phone's action sheet - full width, up from the bottom edge. */
  side?: "left" | "right" | "bottom";
  /** A submenu can reuse its parent's dimming while still catching outside taps. */
  dimBackground?: boolean;
  /** Navigation opens on its container, without selecting a close control or opening a keyboard. */
  focusContent?: boolean;
  /** A particular control to focus when this sheet opens. */
  initialFocusRef?: React.RefObject<HTMLElement | null>;
  /** A replacement dialog owns focus while this sheet closes. */
  restoreFocus?: boolean;
  onEscapeKeyDown?: React.ComponentProps<typeof DialogPrimitive.Content>["onEscapeKeyDown"];
  /** Follows the finger of `useEdgeSwipe` while it pulls this sheet out or pushes it back. */
  edgeDrawer?: boolean;
}

const SheetChange = React.createContext<SheetProps["onOpenChange"] | null>(null);

export function Sheet({ open, onOpenChange, children }: SheetProps) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <SheetChange.Provider value={onOpenChange}>{children}</SheetChange.Provider>
    </DialogPrimitive.Root>
  );
}

export function SheetContent({
  children,
  className,
  side: requestedSide = "left",
  dimBackground = true,
  focusContent = false,
  initialFocusRef,
  restoreFocus = true,
  onEscapeKeyDown,
  edgeDrawer = false,
}: SheetContentProps) {
  const phone = usePhoneLayout();
  const detailSheet = phone && requestedSide === "right";
  const side = detailSheet ? "bottom" : requestedSide;
  const phoneSheet = phone && side === "bottom";
  const change = React.useContext(SheetChange);
  const overlay = React.useRef<HTMLDivElement>(null);
  const opener = React.useRef<HTMLElement | null>(null);
  const content = React.useRef<HTMLDivElement>(null);
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay
        ref={overlay}
        data-phone-sheet-overlay={phoneSheet || undefined}
        data-edge-drawer-overlay={edgeDrawer || undefined}
        className={cn(
          "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=open]:fade-in-0 data-[state=closed]:fade-out-0 fixed inset-0 z-50 bg-black/40",
          !dimBackground && "bg-transparent",
        )}
      />
      <DialogPrimitive.Content
        data-phone-sheet={phoneSheet || undefined}
        data-detail-sheet={detailSheet || undefined}
        ref={content}
        data-side={side}
        data-edge-drawer-panel={edgeDrawer || undefined}
        tabIndex={-1}
        aria-describedby={undefined}
        onEscapeKeyDown={(event) => {
          // Radix handles Escape during capture, before the input can clear itself.
          const target = event.target;
          if (
            target instanceof HTMLInputElement &&
            target.hasAttribute("data-search-input") &&
            target.value
          )
            event.preventDefault();
          onEscapeKeyDown?.(event);
        }}
        onOpenAutoFocus={(event) => {
          // Most sheets are controlled by actions outside a Radix trigger.
          opener.current =
            document.activeElement instanceof HTMLElement ? document.activeElement : null;
          const target =
            initialFocusRef?.current ?? (focusContent || detailSheet ? content.current : null);
          if (target) {
            event.preventDefault();
            target.focus({ preventScroll: true });
          }
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          if (restoreFocus && opener.current?.isConnected)
            opener.current.focus({ preventScroll: true });
        }}
        // A side panel runs the screen's full height: in the phone app that is
        // under the status bar and over the gesture bar, so it keeps clear of
        // both. Inline, so a caller's own padding (`p-0`) cannot take it away.
        style={
          detailSheet
            ? {
                width: "100%",
                maxWidth: "100%",
                paddingBottom: "max(0px, calc(var(--safe-bottom) - var(--keyboard-lift, 0px)))",
              }
            : side === "bottom"
              ? undefined
              : { paddingTop: "var(--shell-inset-top, 0px)", paddingBottom: "var(--safe-bottom)" }
        }
        className={cn(
          "panel-strong fixed z-50 flex min-h-0 max-w-full flex-col overflow-y-auto overscroll-contain outline-none",
          "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=open]:fade-in-0 data-[state=closed]:fade-out-0 duration-[var(--duration-panel)]",
          side === "bottom"
            ? "data-[state=open]:slide-in-from-bottom-6 data-[state=closed]:slide-out-to-bottom-6 inset-x-0 bottom-[max(0px,calc(100dvh-var(--app-height,100dvh)))] max-h-[calc(var(--app-height,100dvh)-var(--shell-inset-top,0px)-1rem)] rounded-t-2xl pb-[max(0px,calc(var(--safe-bottom)-var(--keyboard-lift,0px)))]"
            : "top-0 h-[var(--app-height,100dvh)] w-72",
          // A side panel slides in from its own edge, as the finger pulls it.
          side === "left" &&
            "data-[state=closed]:slide-out-to-left data-[state=open]:slide-in-from-left left-0",
          side === "right" &&
            "data-[state=closed]:slide-out-to-right data-[state=open]:slide-in-from-right right-0",
          className,
          detailSheet && "rounded-t-3xl pt-3",
        )}
      >
        {children}
        {phoneSheet && change && (
          <PhoneSheetGrip overlay={overlay} onDismiss={() => change(false)} />
        )}
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}

export function SheetHeader({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      data-slot="sheet-heading"
      className={cn("flex items-center justify-between gap-2 border-b px-4 py-2", className)}
    >
      {children}
    </div>
  );
}

export function SheetTitle({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <DialogPrimitive.Title
      data-slot="sheet-title"
      className={cn("text-base font-semibold", className)}
    >
      {children}
    </DialogPrimitive.Title>
  );
}

export function SheetClose({ onClick, className }: { onClick: () => void; className?: string }) {
  const t = useTranslations("ui");
  return (
    <button
      data-slot="sheet-close"
      type="button"
      onClick={onClick}
      className={cn(
        "ring-offset-background rounded-sm opacity-70 transition-opacity",
        "focus-visible:ring-ring hover:opacity-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2",
        "touch-hit flex size-9 shrink-0 touch-manipulation items-center justify-center",
        className,
      )}
    >
      <X className="h-5 w-5" />
      <span className="sr-only">{t("close2")}</span>
    </button>
  );
}

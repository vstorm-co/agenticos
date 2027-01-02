"use client";

import * as React from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";
import { useTranslations } from "next-intl";
import { usePortalContainer } from "./portal-container";
import { prefersTouch } from "@/lib/touch";
import { PhoneSheetGrip } from "./phone-sheet-grip";

const Dialog = DialogPrimitive.Root;
const DialogTrigger = DialogPrimitive.Trigger;
const DialogPortal = DialogPrimitive.Portal;
const DialogClose = DialogPrimitive.Close;

const DialogOverlay = React.forwardRef<
  React.ComponentRef<typeof DialogPrimitive.Overlay>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Overlay>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Overlay
    ref={ref}
    data-dialog-veil
    className={cn(
      // A veil rather than a blackout: the page stays legible enough to say where
      // the dialog came from without blurring an entire scrolling viewport.
      "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 fixed inset-0 z-50 bg-black/40 duration-150",
      className,
    )}
    {...props}
  />
));
DialogOverlay.displayName = DialogPrimitive.Overlay.displayName;

const DialogContent = React.forwardRef<
  React.ComponentRef<typeof DialogPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Content> & {
    /** Keep the operation visible until its write has settled. */
    dismissible?: boolean;
    /**
     * On a phone a dialog is a sheet from the bottom edge, the way every phone
     * presents one; "center" keeps the floating card for the few that must.
     */
    mobilePresentation?: "center" | "sheet";
  }
>(
  (
    {
      className,
      children,
      onInteractOutside,
      onEscapeKeyDown,
      onOpenAutoFocus,
      onCloseAutoFocus,
      dismissible = true,
      mobilePresentation = "sheet",
      ...props
    },
    ref,
  ) => {
    const t = useTranslations("common");
    // Radix gives focus back to a `DialogTrigger` on close. A dialog opened from state
    // has none, so without this keyboard focus would fall to the page's body.
    const opener = React.useRef<HTMLElement | null>(null);
    const overlay = React.useRef<HTMLDivElement>(null);
    const close = React.useRef<HTMLButtonElement>(null);
    const sheet = mobilePresentation === "sheet";
    const container = usePortalContainer();
    return (
      <DialogPortal container={container}>
        <DialogOverlay ref={overlay} data-phone-sheet-overlay={sheet || undefined} />
        <DialogPrimitive.Content
          ref={ref}
          data-mobile-presentation={mobilePresentation}
          data-phone-sheet={sheet || undefined}
          onOpenAutoFocus={(event) => {
            opener.current =
              document.activeElement instanceof HTMLElement ? document.activeElement : null;
            onOpenAutoFocus?.(event);
            if (event.defaultPrevented || !(event.target instanceof HTMLElement)) return;
            // On a touch screen focusing a field opens the keyboard over half the
            // sheet before the person has read it. The dialog itself takes focus,
            // so a screen reader still starts inside it, and the keyboard waits
            // for a tap on the field.
            if (prefersTouch()) {
              event.preventDefault();
              event.target.focus({ preventScroll: true });
              return;
            }
            const field = event.target.querySelector<HTMLElement>(
              "[data-initial-focus]:not(:disabled)",
            );
            if (!field || field.getClientRects().length === 0 || field.closest("[inert]")) return;
            event.preventDefault();
            field.focus({ preventScroll: true });
          }}
          onCloseAutoFocus={(event) => {
            onCloseAutoFocus?.(event);
            const target = opener.current;
            opener.current = null;
            if (event.defaultPrevented || !target?.isConnected) return;
            // Focus a dialog's own action moved elsewhere stays where it was put.
            const focused = document.activeElement;
            const lost =
              focused === null ||
              focused === document.body ||
              (event.target instanceof Node && event.target.contains(focused));
            if (!lost) return;
            event.preventDefault();
            target.focus({ preventScroll: true });
          }}
          onInteractOutside={(event) => {
            onInteractOutside?.(event);
            if (!dismissible) event.preventDefault();
            // While the onboarding coach is guiding this dialog, its freeze is the whole
            // point — the reader operates only the field being pointed at. Radix would
            // dismiss on any outside interaction (the backdrop, or the coach's own card,
            // which sits outside the dialog), stranding the walk on a step whose dialog
            // is gone. Keep it open; the coach's close button ends the walk, and the
            // dialog's own Cancel still closes it. A no-op when no coach is active
            // (`[data-coach-card]` renders only while a flow runs). The check is global
            // on purpose: while any flow runs — a `roam` step included, where the page
            // is fully interactive — every dialog in the app ignores Escape and
            // outside-click, not only the one being guided. Deliberate, and X and Cancel
            // still close, so nobody is trapped.
            if (document.querySelector("[data-coach-card]")) event.preventDefault();
          }}
          onEscapeKeyDown={(event) => {
            onEscapeKeyDown?.(event);
            if (!dismissible) event.preventDefault();
            const target = event.target;
            if (
              target instanceof HTMLInputElement &&
              target.hasAttribute("data-search-input") &&
              target.value
            )
              event.preventDefault();
            // Escape strands the coach the same way an outside click does — block it too
            // while a flow is guiding this dialog.
            if (document.querySelector("[data-coach-card]")) event.preventDefault();
          }}
          className={cn(
            "console-dialog",
            // Dialogs use the form surface; popover gray is reserved for short-lived menus.
            // A short entrance keeps small forms responsive without moving their fields far.
            "bg-card text-card-foreground data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=open]:slide-in-from-bottom-4 border-border fixed top-[var(--dialog-center)] left-[50%] z-50 grid max-h-[var(--dialog-available-height)] w-[calc(100%-1.5rem)] max-w-lg min-w-0 translate-x-[-50%] translate-y-[-50%] grid-cols-1 gap-3 overflow-y-auto overscroll-contain rounded-2xl border p-6 shadow-[var(--shadow-dialog)] duration-[var(--duration-panel)] data-[state=closed]:duration-120 data-[state=open]:ease-[var(--ease-out)] sm:gap-6 sm:p-6",
            className,
          )}
          {...props}
        >
          {children}
          {sheet && dismissible && (
            <PhoneSheetGrip overlay={overlay} onDismiss={() => close.current?.click()} />
          )}
          <DialogPrimitive.Close
            ref={close}
            data-slot="dialog-close"
            disabled={!dismissible}
            className="text-muted-foreground hover:text-foreground hover:bg-accent focus-visible:ring-ring pressable-icon touch-hit absolute top-2.5 right-2.5 flex size-9 touch-manipulation items-center justify-center rounded-lg transition-colors duration-150 focus:outline-none focus-visible:ring-2 disabled:pointer-events-none disabled:opacity-50"
          >
            <X className="h-4 w-4" />
            <span className="sr-only">{t("close")}</span>
          </DialogPrimitive.Close>
        </DialogPrimitive.Content>
      </DialogPortal>
    );
  },
);
DialogContent.displayName = DialogPrimitive.Content.displayName;

function DialogHeader({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      data-slot="dialog-header"
      // Clear of the close button in the corner, which a long title ran under.
      // One unprefixed class, so a caller's own padding replaces it whole.
      className={cn(
        "flex min-w-0 shrink-0 flex-col space-y-1 pr-10 text-left sm:space-y-2",
        className,
      )}
      {...props}
    />
  );
}

function DialogFooter({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      data-slot="dialog-footer"
      className={cn(
        "border-border mt-2 flex min-w-0 shrink-0 flex-row flex-wrap items-center justify-end gap-2 border-t pt-3 sm:pt-4 max-sm:[&>button]:h-auto max-sm:[&>button]:min-h-10 max-sm:[&>button]:max-w-full max-sm:[&>button]:whitespace-normal",
        className,
      )}
      {...props}
    />
  );
}

const DialogTitle = React.forwardRef<
  React.ComponentRef<typeof DialogPrimitive.Title>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Title>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Title
    ref={ref}
    data-slot="dialog-title"
    className={cn(
      "min-w-0 text-base leading-tight font-semibold tracking-tight break-words",
      className,
    )}
    {...props}
  />
));
DialogTitle.displayName = DialogPrimitive.Title.displayName;

const DialogDescription = React.forwardRef<
  React.ComponentRef<typeof DialogPrimitive.Description>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Description>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Description
    ref={ref}
    data-slot="dialog-description"
    className={cn("text-muted-foreground text-sm leading-relaxed", className)}
    {...props}
  />
));
DialogDescription.displayName = DialogPrimitive.Description.displayName;

export {
  Dialog,
  DialogPortal,
  DialogOverlay,
  DialogClose,
  DialogTrigger,
  DialogContent,
  DialogHeader,
  DialogFooter,
  DialogTitle,
  DialogDescription,
};

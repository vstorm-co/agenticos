"use client";

import * as React from "react";
import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { cn } from "@/lib/utils";

/**
 * Whether a shared tooltip provider is above, and whether a tooltip already
 * labels the element being rendered. An icon button names itself in a tooltip
 * (`IconTooltip`) only where nobody else does, and borrows the shared provider
 * so moving along a toolbar opens the next label at once.
 */
const ProviderAbove = React.createContext(false);
const LabelledAbove = React.createContext(false);

function TooltipProvider({
  delayDuration = 350,
  skipDelayDuration = 600,
  ...props
}: React.ComponentProps<typeof TooltipPrimitive.Provider>) {
  return (
    <ProviderAbove.Provider value>
      <TooltipPrimitive.Provider
        delayDuration={delayDuration}
        skipDelayDuration={skipDelayDuration}
        {...props}
      />
    </ProviderAbove.Provider>
  );
}
const Tooltip = TooltipPrimitive.Root;

const TooltipTrigger = React.forwardRef<
  React.ComponentRef<typeof TooltipPrimitive.Trigger>,
  React.ComponentPropsWithoutRef<typeof TooltipPrimitive.Trigger>
>((props, ref) => (
  <LabelledAbove.Provider value>
    <TooltipPrimitive.Trigger ref={ref} {...props} />
  </LabelledAbove.Provider>
));
TooltipTrigger.displayName = TooltipPrimitive.Trigger.displayName;

const TooltipContent = React.forwardRef<
  React.ComponentRef<typeof TooltipPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof TooltipPrimitive.Content>
>(({ className, sideOffset = 4, ...props }, ref) => (
  <TooltipPrimitive.Portal>
    <TooltipPrimitive.Content
      ref={ref}
      sideOffset={sideOffset}
      className={cn(
        // Deliberately NOT the accent. A tooltip is a neutral inverse surface:
        // it labels whatever it points at, so tinting it would imply the
        // labelled thing is the primary action.
        "bg-foreground text-background data-[state=delayed-open]:animate-in data-[state=instant-open]:animate-in data-[state=closed]:animate-out fade-in-0 fade-out-0 z-50 max-w-[min(20rem,calc(100vw-1.5rem))] origin-[var(--radix-tooltip-content-transform-origin)] rounded-xl px-3 py-2 text-xs leading-relaxed break-words duration-[var(--duration-fast)]",
        className,
      )}
      {...props}
    />
  </TooltipPrimitive.Portal>
));
TooltipContent.displayName = TooltipPrimitive.Content.displayName;

/**
 * Names an icon-only control on hover and keyboard focus.
 *
 * An icon says what it does only to somebody who already knows; the accessible
 * name is there for a screen reader, and this shows the same words to
 * everybody else. Renders the child alone when there is no label, or when a
 * tooltip around it already says something - two would cover each other.
 */
function IconTooltip({
  label,
  suppressed = false,
  contentClassName,
  children,
}: {
  label?: string | null;
  /** Keeps the wrapper but never opens - for a control that is disabled for now. */
  suppressed?: boolean;
  contentClassName?: string;
  children: React.ReactElement;
}) {
  const labelled = React.useContext(LabelledAbove);
  const shared = React.useContext(ProviderAbove);
  const [open, setOpen] = React.useState(false);
  // Opens for a pointer resting on the control or for focus the keyboard
  // moved there - not for focus a script moved, as a menu or panel does to
  // its first control when it opens. Open, a tooltip takes the next Escape
  // for itself, and that Escape was meant to close the panel.
  const invited = React.useRef(false);
  React.useEffect(watchModality, []);
  if (!label || labelled) return children;
  const tooltip = (
    <TooltipPrimitive.Root
      open={open && !suppressed}
      onOpenChange={(next) => {
        if (!next || invited.current) setOpen(next);
      }}
    >
      <TooltipPrimitive.Trigger
        asChild
        onPointerEnter={() => {
          invited.current = true;
        }}
        onPointerLeave={() => {
          invited.current = false;
        }}
        // Focus decides alone: a pointer resting on the control when a script
        // returns focus to it - closing the search it opened - is no invitation.
        onFocus={() => {
          invited.current = keyboardFocus();
        }}
        onBlur={() => {
          invited.current = false;
        }}
      >
        {children}
      </TooltipPrimitive.Trigger>
      <TooltipContent className={contentClassName}>{label}</TooltipContent>
    </TooltipPrimitive.Root>
  );
  return shared ? tooltip : <TooltipProvider>{tooltip}</TooltipProvider>;
}

/**
 * How the person last reached for the page: focus right after a key press is
 * the keyboard's, focus after a pointer press is a script's or a click's.
 * Escape counts with the pointer: it closes something, and the focus that
 * follows is the script handing it back, not the person moving it.
 * One pair of listeners for the whole page, added by the first icon tooltip.
 */
let modality: "keyboard" | "pointer" = "pointer";
let watching = false;
function watchModality() {
  if (watching || typeof document === "undefined") return;
  watching = true;
  document.addEventListener(
    "keydown",
    (event) => (modality = event.key === "Escape" ? "pointer" : "keyboard"),
    true,
  );
  document.addEventListener("pointerdown", () => (modality = "pointer"), true);
}

/** Whether this focus came from the keyboard, rather than from a click or a script. */
function keyboardFocus(): boolean {
  return modality === "keyboard";
}

export { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider, IconTooltip };

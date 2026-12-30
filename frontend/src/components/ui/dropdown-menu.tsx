"use client";

import {
  MENU_ITEM_FOCUS,
  FLOATING_PANEL,
  MENU_ROW,
  MENU_LABEL,
  MENU_SEPARATOR,
} from "./control-styles";

import * as React from "react";
import * as DropdownMenuPrimitive from "@radix-ui/react-dropdown-menu";
import { Check, ChevronRight, Circle } from "lucide-react";
import { cn } from "@/lib/utils";
import { usePortalContainer } from "./portal-container";
import { PhoneSheetGrip } from "./phone-sheet-grip";

const DropdownState = React.createContext<{
  open: boolean;
  change: (open: boolean) => void;
} | null>(null);

function DropdownMenu({
  open: controlled,
  defaultOpen = false,
  onOpenChange,
  children,
  ...props
}: React.ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.Root>) {
  const [uncontrolled, setUncontrolled] = React.useState(defaultOpen);
  const open = controlled ?? uncontrolled;
  const change = (next: boolean) => {
    if (controlled === undefined) setUncontrolled(next);
    onOpenChange?.(next);
  };
  return (
    <DropdownState.Provider value={{ open, change }}>
      <DropdownMenuPrimitive.Root {...props} open={open} onOpenChange={change}>
        {children}
      </DropdownMenuPrimitive.Root>
    </DropdownState.Provider>
  );
}

const DropdownMenuTrigger = React.forwardRef<
  React.ComponentRef<typeof DropdownMenuPrimitive.Trigger>,
  React.ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.Trigger>
>(
  (
    { onPointerDown, onPointerUp, onPointerCancel, onClick, onKeyDown, disabled, ...props },
    ref,
  ) => {
    const state = React.useContext(DropdownState);
    const touch = React.useRef<{ id: number; x: number; y: number } | null>(null);
    // i18n-exempt: developer error for invalid component composition, not interface copy
    if (!state) throw new Error("DropdownMenuTrigger requires DropdownMenu");
    return (
      <DropdownMenuPrimitive.Trigger
        {...props}
        ref={ref}
        disabled={disabled}
        onPointerDown={(event) => {
          touch.current = null;
          onPointerDown?.(event);
          if (event.defaultPrevented || event.pointerType !== "touch" || event.ctrlKey) return;
          // Wait for release so the opening finger cannot also select a menu item.
          event.preventDefault();
          if (!disabled && event.isPrimary && event.button === 0) {
            touch.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
          }
        }}
        onPointerUp={(event) => {
          onPointerUp?.(event);
          const tap = touch.current;
          if (!tap || tap.id !== event.pointerId) return;
          if (
            event.defaultPrevented ||
            Math.hypot(event.clientX - tap.x, event.clientY - tap.y) > 10
          ) {
            touch.current = null;
            return;
          }
          // WebKit can suppress the click after a cancelled pointerdown. Other
          // browsers send it normally and clear this tap before the next frame.
          const trigger = event.currentTarget;
          requestAnimationFrame(() => {
            if (touch.current === tap && trigger.isConnected) trigger.click();
          });
        }}
        onPointerCancel={(event) => {
          touch.current = null;
          onPointerCancel?.(event);
        }}
        onKeyDown={(event) => {
          touch.current = null;
          onKeyDown?.(event);
        }}
        onClick={(event) => {
          onClick?.(event);
          const completedTouch = touch.current;
          touch.current = null;
          if (completedTouch && !disabled && !event.defaultPrevented) state.change(!state.open);
        }}
      />
    );
  },
);
DropdownMenuTrigger.displayName = "DropdownMenuTrigger";
const DropdownMenuGroup = DropdownMenuPrimitive.Group;
const DropdownMenuPortal = DropdownMenuPrimitive.Portal;
const DropdownMenuSub = DropdownMenuPrimitive.Sub;
const DropdownMenuRadioGroup = DropdownMenuPrimitive.RadioGroup;

const DropdownMenuSubTrigger = React.forwardRef<
  React.ComponentRef<typeof DropdownMenuPrimitive.SubTrigger>,
  React.ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.SubTrigger> & { inset?: boolean }
>(({ className, inset, children, ...props }, ref) => (
  <DropdownMenuPrimitive.SubTrigger
    ref={ref}
    className={cn(
      MENU_ITEM_FOCUS,
      MENU_ROW,
      "data-[state=open]:bg-foreground/[0.09]",
      inset && "pl-8",
      className,
    )}
    {...props}
  >
    {children}
    <ChevronRight className="ml-auto" />
  </DropdownMenuPrimitive.SubTrigger>
));
DropdownMenuSubTrigger.displayName = DropdownMenuPrimitive.SubTrigger.displayName;

const DropdownMenuSubContent = React.forwardRef<
  React.ComponentRef<typeof DropdownMenuPrimitive.SubContent>,
  React.ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.SubContent>
>(({ className, ...props }, ref) => (
  // Portalled like the menu itself. Rendered in place, a submenu is a child of
  // a menu that clips its overflow, so it opened beside the menu and was cut
  // off at its edge - the account menu's theme and language lists showed as a
  // sliver behind it.
  <DropdownMenuPrimitive.Portal>
    <DropdownMenuPrimitive.SubContent
      ref={ref}
      data-slot="menu"
      collisionPadding={8}
      className={cn(
        FLOATING_PANEL,
        "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[side=bottom]:slide-in-from-top-1 data-[side=left]:slide-in-from-right-1 data-[side=right]:slide-in-from-left-1 data-[side=top]:slide-in-from-bottom-1 z-50 max-h-[calc(var(--radix-dropdown-menu-content-available-height)-var(--panel-inset,0px))] max-w-[calc(100vw-1.5rem)] min-w-[8rem] origin-[var(--radix-dropdown-menu-content-transform-origin)] overflow-y-auto overscroll-contain p-1.5",
        className,
      )}
      {...props}
    />
  </DropdownMenuPrimitive.Portal>
));
DropdownMenuSubContent.displayName = DropdownMenuPrimitive.SubContent.displayName;

function PhoneMenuGrip() {
  const menu = React.useContext(DropdownState);
  return menu && <PhoneSheetGrip onDismiss={() => menu.change(false)} />;
}

const DropdownMenuContent = React.forwardRef<
  React.ComponentRef<typeof DropdownMenuPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.Content> & {
    "data-phone-actions"?: boolean;
  }
>(({ className, sideOffset = 4, ...props }, ref) => (
  <DropdownMenuPrimitive.Portal container={usePortalContainer()}>
    <DropdownMenuPrimitive.Content
      ref={ref}
      data-slot="menu"
      collisionPadding={8}
      sideOffset={sideOffset}
      className={cn(
        FLOATING_PANEL,
        "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[side=bottom]:slide-in-from-top-1 data-[side=left]:slide-in-from-right-1 data-[side=right]:slide-in-from-left-1 data-[side=top]:slide-in-from-bottom-1 z-50 max-h-[calc(var(--radix-dropdown-menu-content-available-height)-var(--panel-inset,0px))] max-w-[calc(100vw-1.5rem)] min-w-[8rem] origin-[var(--radix-dropdown-menu-content-transform-origin)] overflow-y-auto overscroll-contain p-1.5",
        className,
      )}
      {...props}
    >
      {props["data-phone-actions"] && !props.asChild ? (
        <>
          <PhoneMenuGrip />
          {props.children}
        </>
      ) : (
        props.children
      )}
    </DropdownMenuPrimitive.Content>
  </DropdownMenuPrimitive.Portal>
));
DropdownMenuContent.displayName = DropdownMenuPrimitive.Content.displayName;

const DropdownMenuItem = React.forwardRef<
  React.ComponentRef<typeof DropdownMenuPrimitive.Item>,
  React.ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.Item> & { inset?: boolean }
>(({ className, inset, ...props }, ref) => (
  <DropdownMenuPrimitive.Item
    ref={ref}
    className={cn(MENU_ITEM_FOCUS, MENU_ROW, inset && "pl-8", className)}
    {...props}
  />
));
DropdownMenuItem.displayName = DropdownMenuPrimitive.Item.displayName;

// Checkbox and radio items read from the left edge like every other item, with
// the tick on the right as `SelectItem` draws it: a left gutter kept for a tick
// most rows do not show indented the whole list.
const DropdownMenuCheckboxItem = React.forwardRef<
  React.ComponentRef<typeof DropdownMenuPrimitive.CheckboxItem>,
  React.ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.CheckboxItem>
>(({ className, children, checked, ...props }, ref) => (
  <DropdownMenuPrimitive.CheckboxItem
    ref={ref}
    className={cn(MENU_ITEM_FOCUS, MENU_ROW, "pr-9", className)}
    checked={checked}
    {...props}
  >
    <span aria-hidden className="absolute right-3 flex h-3.5 w-3.5 items-center justify-center">
      <DropdownMenuPrimitive.ItemIndicator>
        <Check className="h-4 w-4" />
      </DropdownMenuPrimitive.ItemIndicator>
    </span>
    {children}
  </DropdownMenuPrimitive.CheckboxItem>
));
DropdownMenuCheckboxItem.displayName = DropdownMenuPrimitive.CheckboxItem.displayName;

const DropdownMenuRadioItem = React.forwardRef<
  React.ComponentRef<typeof DropdownMenuPrimitive.RadioItem>,
  React.ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.RadioItem> & {
    indicator?: "dot" | "check";
  }
>(({ className, children, indicator = "dot", ...props }, ref) => (
  <DropdownMenuPrimitive.RadioItem
    ref={ref}
    className={cn(MENU_ITEM_FOCUS, MENU_ROW, "pr-9", className)}
    {...props}
  >
    <span aria-hidden className="absolute right-3 flex h-3.5 w-3.5 items-center justify-center">
      <DropdownMenuPrimitive.ItemIndicator>
        {indicator === "check" ? (
          <Check className="size-4" />
        ) : (
          <Circle className="h-2 w-2 fill-current" />
        )}
      </DropdownMenuPrimitive.ItemIndicator>
    </span>
    {children}
  </DropdownMenuPrimitive.RadioItem>
));
DropdownMenuRadioItem.displayName = DropdownMenuPrimitive.RadioItem.displayName;

const DropdownMenuLabel = React.forwardRef<
  React.ComponentRef<typeof DropdownMenuPrimitive.Label>,
  React.ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.Label> & { inset?: boolean }
>(({ className, inset, ...props }, ref) => (
  <DropdownMenuPrimitive.Label
    ref={ref}
    className={cn(MENU_LABEL, inset && "pl-8", className)}
    {...props}
  />
));
DropdownMenuLabel.displayName = DropdownMenuPrimitive.Label.displayName;

const DropdownMenuSeparator = React.forwardRef<
  React.ComponentRef<typeof DropdownMenuPrimitive.Separator>,
  React.ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.Separator>
>(({ className, ...props }, ref) => (
  <DropdownMenuPrimitive.Separator ref={ref} className={cn(MENU_SEPARATOR, className)} {...props} />
));
DropdownMenuSeparator.displayName = DropdownMenuPrimitive.Separator.displayName;

const DropdownMenuShortcut = ({ className, ...props }: React.HTMLAttributes<HTMLSpanElement>) => {
  return (
    <span className={cn("ml-auto text-xs tracking-widest opacity-60", className)} {...props} />
  );
};
DropdownMenuShortcut.displayName = "DropdownMenuShortcut";

/**
 * An item's name with a grey line under it saying what it does - for the menus
 * whose actions are consequential enough that a word alone leaves somebody
 * guessing (archive or delete?). Its item takes `DESCRIBED_ITEM`, which tops the
 * icon to the name rather than centring it on two lines.
 */
const DropdownMenuItemText = ({ label, description }: { label: string; description: string }) => (
  <span className="min-w-0">
    <span className="block">{label}</span>
    <span className="text-muted-foreground block text-xs leading-snug font-normal">
      {description}
    </span>
  </span>
);

/** The item class that goes with `DropdownMenuItemText`. */
const DESCRIBED_ITEM = "items-start py-2 [&>svg]:mt-0.5";

export {
  DESCRIBED_ITEM,
  DropdownMenuItemText,
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuCheckboxItem,
  DropdownMenuRadioItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuGroup,
  DropdownMenuPortal,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuRadioGroup,
};

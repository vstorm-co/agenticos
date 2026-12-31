"use client";

import * as React from "react";
import * as SelectPrimitive from "@radix-ui/react-select";
import { Check, ChevronDown, ChevronUp, ListFilter, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import {
  FILTER_CONTROL,
  FORM_CONTROL,
  MENU_ITEM_FOCUS,
  FLOATING_PANEL,
  MENU_ROW,
  MENU_LABEL,
  MENU_SEPARATOR,
} from "./control-styles";
import { BESIDE, FILTER_ROW, FilterMenuContext, FilterRowText } from "./filter-menu";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { cn } from "@/lib/utils";

const Select = SelectPrimitive.Root;
const SelectGroup = SelectPrimitive.Group;
const SelectValue = SelectPrimitive.Value;

const SelectTrigger = React.forwardRef<
  React.ComponentRef<typeof SelectPrimitive.Trigger>,
  React.ComponentPropsWithoutRef<typeof SelectPrimitive.Trigger> & {
    /**
     * `sm` is a filter in a row of filters: 36px, 13px text, a quieter edge - the
     * height of the filter disclosure and search box beside it.
     */
    size?: "default" | "sm";
    /** Semantic icon; compact toolbar filters default to the filter glyph. */
    icon?: LucideIcon;
  }
>(({ className, children, size = "default", icon, ...props }, ref) => {
  const Icon = icon ?? (size === "sm" ? ListFilter : undefined);
  if (React.useContext(FilterMenuContext))
    return (
      <SelectPrimitive.Trigger ref={ref} className={FILTER_ROW} {...props}>
        <FilterRowText icon={icon} label={props["aria-label"]}>
          {children}
        </FilterRowText>
      </SelectPrimitive.Trigger>
    );
  return (
    <SelectPrimitive.Trigger
      ref={ref}
      className={cn(
        FORM_CONTROL,
        "group/select data-[state=open]:border-foreground/50 data-[state=open]:bg-control touch-hit touch:min-h-10 flex h-10 touch-manipulation items-center justify-between gap-2 px-3.5 py-1.5 text-sm max-md:min-h-10 [&>span:first-of-type]:min-w-0 [&>span:first-of-type]:flex-1 [&>span:first-of-type]:truncate [&>span:first-of-type]:text-left [&>span:last-child]:shrink-0",
        size === "sm" && FILTER_CONTROL,
        className,
      )}
      {...props}
    >
      {Icon && <Icon aria-hidden className="size-3.5 shrink-0 opacity-70" strokeWidth={1.75} />}
      {children}
      <SelectPrimitive.Icon asChild>
        <ChevronDown
          className={cn(
            "text-foreground/60 shrink-0 stroke-2 transition-transform duration-[var(--duration-fast)] group-data-[state=open]/select:rotate-180 motion-reduce:transition-none",
            size === "sm" ? "h-3.5 w-3.5" : "h-4 w-4",
          )}
        />
      </SelectPrimitive.Icon>
    </SelectPrimitive.Trigger>
  );
});
SelectTrigger.displayName = SelectPrimitive.Trigger.displayName;

const SelectScrollUpButton = React.forwardRef<
  React.ComponentRef<typeof SelectPrimitive.ScrollUpButton>,
  React.ComponentPropsWithoutRef<typeof SelectPrimitive.ScrollUpButton>
>(({ className, ...props }, ref) => (
  <SelectPrimitive.ScrollUpButton
    ref={ref}
    className={cn("flex cursor-default items-center justify-center py-1", className)}
    {...props}
  >
    <ChevronUp className="h-4 w-4" />
  </SelectPrimitive.ScrollUpButton>
));
SelectScrollUpButton.displayName = SelectPrimitive.ScrollUpButton.displayName;

const SelectScrollDownButton = React.forwardRef<
  React.ComponentRef<typeof SelectPrimitive.ScrollDownButton>,
  React.ComponentPropsWithoutRef<typeof SelectPrimitive.ScrollDownButton>
>(({ className, ...props }, ref) => (
  <SelectPrimitive.ScrollDownButton
    ref={ref}
    className={cn("flex cursor-default items-center justify-center py-1", className)}
    {...props}
  >
    <ChevronDown className="h-4 w-4" />
  </SelectPrimitive.ScrollDownButton>
));
SelectScrollDownButton.displayName = SelectPrimitive.ScrollDownButton.displayName;

/**
 * The open list. A list with no options says so - `empty`, or a generic line -
 * instead of opening as a bare sliver of panel, which reads as a broken
 * control. The line stays in the tree and CSS hides it once an option is
 * there, so it holds however a caller builds its items (a map, groups, a
 * fragment).
 */
const SelectContent = React.forwardRef<
  React.ComponentRef<typeof SelectPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof SelectPrimitive.Content> & {
    /** What an empty list says, in the caller's words: "No keys yet". */
    empty?: React.ReactNode;
  }
>(
  (
    {
      className,
      children,
      empty,
      position = "popper",
      sideOffset = 6,
      collisionPadding = 12,
      ...props
    },
    ref,
  ) => {
    const phone = usePhoneLayout();
    const beside = React.useContext(FilterMenuContext) && !phone;
    return (
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content
          ref={ref}
          className={cn(
            FLOATING_PANEL,
            "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[side=bottom]:slide-in-from-top-1 data-[side=left]:slide-in-from-right-1 data-[side=right]:slide-in-from-left-1 data-[side=top]:slide-in-from-bottom-1 relative z-50 max-h-[min(24rem,calc(var(--radix-select-content-available-height,24rem)-var(--panel-inset,0px)))] max-w-[calc(100vw-1.5rem)] min-w-[8rem] origin-[var(--radix-select-content-transform-origin)] overflow-hidden",
            className,
          )}
          position={position}
          sideOffset={sideOffset}
          collisionPadding={collisionPadding}
          {...(beside && BESIDE)}
          {...props}
        >
          <SelectScrollUpButton />
          <SelectPrimitive.Viewport
            className={cn(
              "group/options overscroll-contain p-2",
              position === "popper" &&
                "h-[var(--radix-select-trigger-height)] w-full min-w-[var(--radix-select-trigger-width)]",
              beside && "min-w-56",
            )}
          >
            {children}
            <SelectEmpty>{empty}</SelectEmpty>
          </SelectPrimitive.Viewport>
          <SelectScrollDownButton />
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    );
  },
);
SelectContent.displayName = SelectPrimitive.Content.displayName;

function SelectEmpty({ children }: { children?: React.ReactNode }) {
  const t = useTranslations("ui");
  return (
    <p className="text-muted-foreground px-3 py-2 text-sm in-[[class~='group/options']:has([role=option])]:hidden">
      {children ?? t("selectEmpty")}
    </p>
  );
}

const SelectLabel = React.forwardRef<
  React.ComponentRef<typeof SelectPrimitive.Label>,
  React.ComponentPropsWithoutRef<typeof SelectPrimitive.Label>
>(({ className, ...props }, ref) => (
  <SelectPrimitive.Label ref={ref} className={cn(MENU_LABEL, className)} {...props} />
));
SelectLabel.displayName = SelectPrimitive.Label.displayName;

/**
 * One option.
 *
 * `children` is the option's text, and Radix mirrors it into `SelectValue`: the
 * closed trigger draws whatever an item drew, which is how a brand mark reaches
 * the trigger for free. The same mechanism is why a badge that only makes sense
 * against the other options - a tick meaning "this one already has a key" - must
 * not go in `children`, where the trigger would repeat it as if it meant
 * "selected". `trailing` renders outside `ItemText`, so it stays in the list;
 * give it `ml-auto` to put it at the right-hand edge of the content box, which
 * `pr-8` keeps clear of the selected-item indicator.
 *
 * One thing `children` costs: an item with no `textValue` takes its
 * type-to-search key from its own `textContent`, so children carrying anything
 * but the label - a brand mark's `<title>`, a monogram's initial - need
 * `textValue` as well. See `ProviderRow`.
 */
const SelectItem = React.forwardRef<
  React.ComponentRef<typeof SelectPrimitive.Item>,
  React.ComponentPropsWithoutRef<typeof SelectPrimitive.Item> & { trailing?: React.ReactNode }
>(({ className, children, trailing, ...props }, ref) => (
  <SelectPrimitive.Item
    ref={ref}
    className={cn(
      MENU_ITEM_FOCUS,
      MENU_ROW,
      "data-[state=checked]:bg-foreground/[0.05] w-full cursor-pointer pr-9 data-[state=checked]:font-medium",
      className,
    )}
    {...props}
  >
    <span className="absolute right-3 flex h-3.5 w-3.5 items-center justify-center">
      <SelectPrimitive.ItemIndicator>
        <Check className="h-3.5 w-3.5" />
      </SelectPrimitive.ItemIndicator>
    </span>
    <SelectPrimitive.ItemText>{children}</SelectPrimitive.ItemText>
    {trailing}
  </SelectPrimitive.Item>
));
SelectItem.displayName = SelectPrimitive.Item.displayName;

const SelectSeparator = React.forwardRef<
  React.ComponentRef<typeof SelectPrimitive.Separator>,
  React.ComponentPropsWithoutRef<typeof SelectPrimitive.Separator>
>(({ className, ...props }, ref) => (
  <SelectPrimitive.Separator ref={ref} className={cn(MENU_SEPARATOR, className)} {...props} />
));
SelectSeparator.displayName = SelectPrimitive.Separator.displayName;

export {
  Select,
  SelectGroup,
  SelectValue,
  SelectTrigger,
  SelectContent,
  SelectLabel,
  SelectItem,
  SelectSeparator,
  SelectScrollUpButton,
  SelectScrollDownButton,
};

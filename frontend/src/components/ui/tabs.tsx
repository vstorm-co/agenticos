"use client";

import { useTabIndicator } from "@/components/ui/use-tab-indicator";
import * as React from "react";
import * as TabsPrimitive from "@radix-ui/react-tabs";
import { TAB_TRIGGER } from "./control-styles";
import { crossfade } from "@/lib/page-swap";
import { cn } from "@/lib/utils";

import { SCROLL_FADE, useScrollFade } from "./scroll-fade";

/** Radix's tabs, with one panel crossfading into the next wherever they are used. */
const Tabs = React.forwardRef<
  React.ComponentRef<typeof TabsPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof TabsPrimitive.Root>
>(({ value, defaultValue = "", onValueChange, ...props }, ref) => {
  const root = React.useRef<HTMLDivElement | null>(null);
  const [own, setOwn] = React.useState(defaultValue);
  // One press asks twice, on the press and on the focus it brings. The second
  // would start over from a page that has already changed.
  const asked = React.useRef<string | null>(null);
  React.useImperativeHandle(ref, () => root.current!, []);
  return (
    <TabsPrimitive.Root
      ref={root}
      value={value ?? own}
      onValueChange={(next) => {
        if (asked.current === next) return;
        asked.current = next;
        crossfade(root.current, () => {
          asked.current = null;
          setOwn(next);
          onValueChange?.(next);
        });
      }}
      {...props}
    />
  );
});
Tabs.displayName = TabsPrimitive.Root.displayName;

const TabsList = React.forwardRef<
  React.ComponentRef<typeof TabsPrimitive.List>,
  React.ComponentPropsWithoutRef<typeof TabsPrimitive.List>
>(({ className, ...props }, ref) => {
  const strip = React.useRef<HTMLDivElement | null>(null);
  useScrollFade(strip);
  useTabIndicator(strip);
  React.useEffect(() => {
    const list = strip.current;
    if (!list) return;
    const reveal = () => {
      const active = list.querySelector<HTMLElement>('[role="tab"][data-state="active"]');
      if (!active) return;
      const bounds = list.getBoundingClientRect();
      const tab = active.getBoundingClientRect();
      const style = getComputedStyle(list);
      const left = bounds.left + (parseFloat(style.scrollPaddingLeft) || 0);
      const right = bounds.right - (parseFloat(style.scrollPaddingRight) || 0);
      // Keep selected labels outside the edge fades, moving only the strip.
      if (tab.left < left) list.scrollLeft += tab.left - left;
      else if (tab.right > right) list.scrollLeft += tab.right - right;
    };
    reveal();
    const selection = new MutationObserver(reveal);
    selection.observe(list, { subtree: true, attributes: true, attributeFilter: ["data-state"] });
    const size = new ResizeObserver(reveal);
    size.observe(list);
    // A count that arrives later widens its tab without resizing the strip.
    for (const tab of list.querySelectorAll('[role="tab"]')) size.observe(tab);
    return () => {
      selection.disconnect();
      size.disconnect();
    };
  }, []);
  return (
    <TabsPrimitive.List
      data-tab-indicator="line"
      ref={(node) => {
        strip.current = node;
        if (typeof ref === "function") ref(node);
        else if (ref) ref.current = node;
      }}
      className={cn(
        // Filled pills are the console's one tab dialect, so every tab strip
        // reads the same.
        // A strip wider than a phone scrolls itself rather than widening the
        // page: it pushed the main column sideways, and focusing a tab scrolled
        // the whole page out from under the reader.
        "text-foreground/80 relative flex max-w-full min-w-0 scrollbar-none gap-1 overflow-x-auto overflow-y-hidden overscroll-x-contain bg-transparent [&>*]:shrink-0",
        SCROLL_FADE,
        className,
      )}
      {...props}
    />
  );
});
TabsList.displayName = TabsPrimitive.List.displayName;

const TabsTrigger = React.forwardRef<
  React.ComponentRef<typeof TabsPrimitive.Trigger>,
  React.ComponentPropsWithoutRef<typeof TabsPrimitive.Trigger>
>(({ className, onFocus, ...props }, ref) => (
  <TabsPrimitive.Trigger
    ref={ref}
    onFocus={(event) => {
      onFocus?.(event);
      // Focus selects a tab only as the arrow keys bring it from the one beside it.
      // Handed back by a dialog that closed, it would ask again for the tab the
      // reader has just decided not to open.
      const strip = event.currentTarget.closest('[role="tablist"]');
      if (!strip?.contains(event.relatedTarget)) event.preventDefault();
    }}
    className={cn(
      // The active tab carries the ink on a filled pill; the shared marker
      // takes the fill over once it has measured the strip.
      TAB_TRIGGER,
      "focus-visible:-outline-offset-2 disabled:pointer-events-none disabled:opacity-50",
      "hover:bg-foreground/[0.04] hover:text-foreground data-[state=active]:bg-foreground/10 data-[state=active]:text-foreground",
      className,
    )}
    {...props}
  />
));
TabsTrigger.displayName = TabsPrimitive.Trigger.displayName;

const TabsContent = React.forwardRef<
  React.ComponentRef<typeof TabsPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof TabsPrimitive.Content>
>(({ className, ...props }, ref) => (
  <TabsPrimitive.Content
    ref={ref}
    className={cn(
      "tab-panel focus-visible:ring-ring mt-2 focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset data-[state=inactive]:hidden",
      className,
    )}
    {...props}
  />
));
TabsContent.displayName = TabsPrimitive.Content.displayName;

export { Tabs, TabsList, TabsTrigger, TabsContent };

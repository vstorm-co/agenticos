"use client";

import * as React from "react";
import * as SwitchPrimitives from "@radix-ui/react-switch";
import { CONTROL_DISABLED, CONTROL_FOCUS, CONTROL_INVALID } from "./control-styles";
import { haptic } from "@/lib/mobile/haptics";
import { cn } from "@/lib/utils";

const Switch = React.forwardRef<
  React.ComponentRef<typeof SwitchPrimitives.Root>,
  React.ComponentPropsWithoutRef<typeof SwitchPrimitives.Root>
>(({ className, onCheckedChange, ...props }, ref) => (
  <SwitchPrimitives.Root
    onCheckedChange={(checked) => {
      haptic("selection");
      onCheckedChange?.(checked);
    }}
    className={cn(
      `${CONTROL_FOCUS} ${CONTROL_DISABLED} ${CONTROL_INVALID} peer group/switch touch-hit touch:h-10 touch:w-11 inline-flex h-5 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full max-md:min-h-6 max-md:min-w-11`,
      className,
    )}
    {...props}
    ref={ref}
  >
    <span className="bg-field border-foreground/55 group-aria-checked/switch:border-foreground group-aria-checked/switch:bg-foreground group-aria-invalid/switch:border-destructive-ink group-[:enabled:hover]/switch:border-foreground/60 pointer-events-none inline-flex h-5 w-9 shrink-0 items-center rounded-full border-2 transition-colors duration-[var(--duration-fast)] max-md:h-6 max-md:w-11">
      <SwitchPrimitives.Thumb className="bg-muted-foreground data-[state=checked]:bg-background block h-4 w-4 rounded-full shadow-sm ring-0 transition-transform duration-[var(--duration-fast)] data-[state=checked]:translate-x-4 data-[state=unchecked]:translate-x-0 max-md:size-5 max-md:data-[state=checked]:translate-x-5" />
    </span>
  </SwitchPrimitives.Root>
));
Switch.displayName = SwitchPrimitives.Root.displayName;

export { Switch };

import * as React from "react";

import { FORM_CONTROL } from "./control-styles";
import { cn } from "@/lib/utils";

/**
 * Native options and keyboard behaviour, with the same surface as SelectTrigger.
 * Where the browser lets a page draw the open list, `globals.css` draws it as
 * `SelectContent`; a touch screen and other browsers keep their own picker.
 */
export const NativeSelect = React.forwardRef<HTMLSelectElement, React.ComponentProps<"select">>(
  ({ className, ...props }, ref) => (
    <select
      ref={ref}
      data-native-select
      className={cn(
        FORM_CONTROL,
        "touch:min-h-10 h-10 px-3.5 py-1.5 text-base md:text-sm",
        className,
      )}
      {...props}
    />
  ),
);
NativeSelect.displayName = "NativeSelect";

import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * A field's name. It keeps the desktop height on touch too: the 40px touch
 * minimum belongs to the control, and on a label it set the name as far from
 * its own field as from the field above.
 */
const Label = React.forwardRef<HTMLLabelElement, React.LabelHTMLAttributes<HTMLLabelElement>>(
  ({ className, ...props }, ref) => {
    return (
      // Reusable primitive: htmlFor / nested control are supplied by callers,
      // so the static association can't be verified at the definition site.
      // eslint-disable-next-line jsx-a11y/label-has-associated-control
      <label
        ref={ref}
        className={cn(
          "text-foreground flex min-h-6 items-center text-[13px] leading-5 font-medium peer-disabled:cursor-not-allowed peer-disabled:opacity-70",
          className,
        )}
        {...props}
      />
    );
  },
);
Label.displayName = "Label";

export { Label };

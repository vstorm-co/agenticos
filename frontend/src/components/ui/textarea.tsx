import * as React from "react";
import { FORM_CONTROL } from "./control-styles";
import { cn } from "@/lib/utils";

const Textarea = React.forwardRef<
  HTMLTextAreaElement,
  React.TextareaHTMLAttributes<HTMLTextAreaElement>
>(({ className, rows, style, ...props }, ref) => {
  return (
    <textarea
      className={cn(
        // Matches `Input`: `FormField` marks a refused value with
        // `aria-invalid`, and that has to be visible on the control itself.
        FORM_CONTROL,
        // Grows with what is typed, up to half the screen, instead of a fixed
        // box with a drag handle in its corner; `rows` stays the least it shows.
        "flex field-sizing-content max-h-[50vh] min-h-24 resize-none scroll-m-4 rounded-[1.125rem] px-3.5 py-2.5 text-base leading-relaxed md:text-sm",
        className,
      )}
      ref={ref}
      rows={rows}
      style={rows ? { minBlockSize: `calc(${rows}lh + 1.25rem + 2px)`, ...style } : style}
      {...props}
    />
  );
});
Textarea.displayName = "Textarea";

export { Textarea };

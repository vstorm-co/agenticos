import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { Check } from "lucide-react";
import { Spinner } from "./spinner";
import { IconTooltip } from "./tooltip";
import { CONTROL_DISABLED, CONTROL_FOCUS } from "./control-styles";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  `${CONTROL_FOCUS} ${CONTROL_DISABLED} pressable-control inline-flex touch-hit touch-manipulation items-center justify-center gap-2 whitespace-nowrap rounded-xl font-medium transition-colors duration-[var(--duration-fast)] disabled:pointer-events-none aria-disabled:pointer-events-none aria-disabled:opacity-50 data-[loading=true]:opacity-100 [&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0`,
  {
    variants: {
      // Primary actions carry full contrast; repeated row actions use softer fills.
      variant: {
        // Unavailable, the primary action is a quiet neutral control with
        // muted text: half-transparent ink read as a muddy grey slab.
        default:
          "border border-foreground/10 bg-action text-action-foreground hover:border-foreground/15 hover:bg-action-hover active:bg-action-active not-data-[loading=true]:disabled:border-transparent not-data-[loading=true]:disabled:bg-control not-data-[loading=true]:disabled:text-muted-foreground not-data-[loading=true]:disabled:opacity-100",
        destructive:
          "bg-destructive text-destructive-foreground hover:bg-destructive/90 active:bg-destructive/80",
        "destructive-ghost":
          "text-destructive-ink hover:bg-destructive/10 hover:text-destructive-ink active:bg-destructive/15",
        // An edge and no fill, as the search field and filters beside it; a phone's
        // round buttons keep the fill that makes them easy to see.
        outline:
          "border border-field-border bg-transparent text-foreground hover:bg-control-hover active:bg-control-active max-md:border-control-edge max-md:bg-control",
        secondary:
          "border border-transparent bg-control text-foreground hover:bg-control-hover active:bg-control-active",
        ghost: "text-foreground hover:bg-accent hover:text-accent-foreground active:bg-accent/75",
        link: "text-brand underline-offset-4 hover:text-brand-hover hover:underline",
      },
      size: {
        default: "h-(--control-height) px-3 py-1.5 text-(length:--control-text)",
        sm: "h-8 px-3 text-sm",
        lg: "h-10 px-4 text-sm",
        icon: "pressable-icon h-(--control-height) w-(--control-height) text-sm",
        "icon-sm": "pressable-icon h-8 w-8 text-sm [&_svg]:size-3.5",
        "icon-lg": "pressable-icon h-10 w-10 text-sm",
      },
    },
    // The small secondary buttons - Export CSV, a filter, a period - are lower
    // and set at 13px, so a row of them reads as controls beside the content
    // rather than a second toolbar above it.
    compoundVariants: [
      {
        variant: "outline",
        size: "sm",
        class: "h-8 gap-2 px-3 text-sm [&_svg]:size-3.5",
      },
    ],
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
);

export interface ButtonProps
  // i18n-exempt: a generic type parameter, not a text node
  extends React.ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {
  asChild?: boolean;
  /** Keep the action label and dimensions while preventing repeated submissions. */
  loading?: boolean;
  /** The action just succeeded: for a moment the button closes into a tick, where it stands. */
  done?: boolean;
  /**
   * What an icon-only button's tooltip says: its `title`, else its
   * `aria-label`, unless given here. False for a button whose name is already
   * visible beside it.
   */
  tooltip?: string | false;
}

const ICON_SIZES = new Set(["icon", "icon-sm", "icon-lg"]);

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  (
    {
      className,
      variant,
      size,
      asChild = false,
      loading = false,
      done = false,
      disabled,
      children,
      onClick,
      tooltip,
      title,
      ...props
    },
    ref,
  ) => {
    const Comp = asChild ? Slot : "button";
    const unavailable = disabled || loading;
    // An icon-only button shows its name in a tooltip rather than the
    // browser's slow, unstyled title. A disabled one keeps the title: it gets
    // no pointer events, so a tooltip would never open, and its title is
    // usually the reason it cannot be used. The wrapper stays either way, so
    // becoming disabled does not remount the button and lose its focus.
    const iconOnly = size != null && ICON_SIZES.has(size);
    const label = iconOnly && tooltip !== false ? (tooltip ?? title ?? props["aria-label"]) : null;
    const button = (
      <Comp
        {...props}
        title={label && !unavailable ? undefined : title}
        // A title that says more than the name - a shortcut, a caveat - stays
        // readable to a screen reader while the tooltip is closed.
        aria-description={
          label && !unavailable && title && title !== props["aria-label"]
            ? title
            : props["aria-description"]
        }
        // A layout can align by the drawn edge: a ghost button's text sits
        // its padding in from where its box starts.
        data-variant={variant ?? "default"}
        className={cn(
          buttonVariants({ variant, size, className }),
          (loading || done) && "relative",
        )}
        ref={ref}
        disabled={asChild ? undefined : unavailable}
        aria-disabled={asChild && unavailable ? true : props["aria-disabled"]}
        aria-busy={loading || props["aria-busy"]}
        data-loading={loading || undefined}
        data-done={done || undefined}
        onClick={onClick}
        onClickCapture={
          asChild && unavailable
            ? (event) => {
                event.preventDefault();
                event.stopPropagation();
              }
            : props.onClickCapture
        }
      >
        {(loading || done) && !asChild ? (
          <>
            <span className="inline-flex items-center justify-center gap-[inherit] opacity-0">
              {children}
            </span>
            {done ? (
              <Check data-drawn-tick className="absolute" aria-hidden="true" />
            ) : (
              <Spinner className="absolute size-4" aria-hidden="true" />
            )}
          </>
        ) : (
          children
        )}
      </Comp>
    );
    return label ? (
      <IconTooltip label={label} suppressed={unavailable}>
        {button}
      </IconTooltip>
    ) : (
      button
    );
  },
);
Button.displayName = "Button";

export { Button, buttonVariants };

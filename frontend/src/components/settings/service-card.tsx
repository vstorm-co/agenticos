"use client";

import { useId, useState, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { CardHeading } from "@/components/ui/card-heading";
import { DisclosureContent } from "@/components/ui/disclosure-content";
import { useChanged } from "@/hooks/use-changed";
import { cn } from "@/lib/utils";

interface ServiceCardProps {
  title: string;
  description?: string;
  /** The header's right side - a switch for the whole service, a select. */
  action: ReactNode;
  /** Keep a larger header control right-aligned without squeezing phone headings. */
  responsiveAction?: boolean;
  status?: ReactNode;
  children?: ReactNode;
  collapsible?: boolean;
  defaultOpen?: boolean;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  id?: string;
  testId?: string;
  toggleTour?: string;
}

/**
 * A settings card whose header carries the setting itself - a service switched on
 * or off, a value chosen - and, when collapsible, folds what configures it. The
 * header is the section card's: title and description, no icon tile.
 */
export function ServiceCard({
  title,
  description,
  action,
  responsiveAction = false,
  status,
  children,
  collapsible = false,
  defaultOpen = false,
  open: controlledOpen,
  onOpenChange,
  id,
  testId,
  toggleTour,
}: ServiceCardProps) {
  const generatedId = useId();
  const panelId = id ?? generatedId;
  const [internalOpen, setInternalOpen] = useState(defaultOpen);
  if (useChanged(defaultOpen) && defaultOpen) setInternalOpen(true);
  const open = controlledOpen ?? internalOpen;
  const expandable = collapsible && Boolean(children);
  const changeOpen = (next: boolean) => {
    setInternalOpen(next);
    onOpenChange?.(next);
  };
  return (
    <section
      aria-label={title}
      data-slot="service-card"
      data-testid={testId}
      className={cn(
        "bg-card border-border min-w-0 overflow-hidden rounded-xl border",
        responsiveAction && "@container/service-card",
      )}
    >
      <header
        className={cn(
          "has-[[data-slot=service-trigger]:hover]:bg-control-hover has-[[data-slot=service-trigger]:active]:bg-control-active relative isolate flex items-start gap-x-4 gap-y-3 px-(--card-pad) pt-(--card-pad) transition-colors",
          children && !expandable ? "pb-4" : "pb-(--card-pad)",
          responsiveAction && "flex-wrap @min-[480px]/service-card:flex-nowrap",
        )}
      >
        <CardHeading
          descriptionId={description ? `${panelId}-description` : undefined}
          status={status && <div className="relative z-10 empty:hidden">{status}</div>}
          title={
            expandable ? (
              <button
                id={`${panelId}-toggle`}
                data-tour={toggleTour}
                data-slot="service-trigger"
                data-press-feedback="quiet"
                type="button"
                aria-describedby={description ? `${panelId}-description` : undefined}
                aria-expanded={open}
                aria-controls={panelId}
                onClick={() => changeOpen(!open)}
                // The native button's hit area and focus boundary cover the header;
                // independent status/actions remain above it as sibling controls.
                className="focus-visible:after:outline-ring flex items-center gap-1.5 text-start outline-none select-none after:absolute after:inset-0 after:cursor-pointer focus-visible:after:outline-2 focus-visible:after:-outline-offset-2"
              >
                <ChevronDown
                  aria-hidden
                  className={cn(
                    "text-muted-foreground size-4 shrink-0 transition-transform motion-reduce:transition-none",
                    !open && "-rotate-90",
                  )}
                />
                {title}
              </button>
            ) : (
              title
            )
          }
          description={description}
        />
        {action != null && (
          <div
            data-slot="service-action"
            className={cn(
              "relative z-10 flex min-w-0 shrink-0 items-center",
              responsiveAction &&
                "ms-auto max-w-full basis-full justify-end @min-[480px]/service-card:basis-auto",
            )}
          >
            {action}
          </div>
        )}
      </header>
      {children && (
        <DisclosureContent
          id={panelId}
          open={!expandable || open}
          triggerId={expandable ? `${panelId}-toggle` : undefined}
          mountOnOpen={false}
          onReveal={() => changeOpen(true)}
        >
          <div
            className={cn(
              "space-y-4 px-(--card-pad) pb-(--card-pad)",
              expandable && "border-border border-t pt-(--card-pad)",
            )}
          >
            {children}
          </div>
        </DisclosureContent>
      )}
    </section>
  );
}

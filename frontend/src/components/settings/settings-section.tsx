"use client";

import { useId, useState } from "react";
import { ChevronDown } from "lucide-react";
import { useChanged } from "@/hooks/use-changed";
import { DisclosureContent } from "@/components/ui/disclosure-content";
import { DISCLOSURE_TRIGGER } from "@/components/ui/control-styles";
import { CardHeading } from "@/components/ui/card-heading";
import { ContextHelp } from "@/components/ui/context-help";
import { Label } from "@/components/ui/label";
import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * A card header with an action on its right: one row from `sm` up, and on a
 * phone the title and description take the full width with the action on its
 * own line under them, at its natural size. Side by side at 390px the title
 * was squeezed to 150px and wrapped word by word beside a button.
 */
const HEADER_WITH_ACTION = "flex justify-between gap-3 max-sm:flex-col sm:gap-x-4";
const HEADER_ACTION = cn(
  "flex shrink-0 flex-wrap items-center gap-2 max-sm:self-start",
  // Stacked, a ghost button's text lines up with the title above it rather
  // than its padding's width in from it.
  "max-sm:[&>[data-variant=ghost]:first-child]:-ms-3.5",
);

interface SectionCardProps {
  title: string;
  description?: ReactNode;
  /** The header's right side: "Reset to default", a status badge, a list's primary action. */
  action?: ReactNode;
  /** Beside the title. */
  status?: ReactNode;
  children?: ReactNode;
  /** Only for the unframed section other surfaces embed; a settings card has no icon tile. */
  icon?: LucideIcon;
  danger?: boolean;
  /**
   * The settings card: one per section, title and description always shown. Unframed is
   * a section that sits inside a frame somebody else draws - a dialog, an onboarding
   * step, the desktop app's panels - and keeps its description behind a help button.
   */
  framed?: boolean;
  tour?: string;
  className?: string;
  contentClassName?: string;
}

export function SectionCard({
  title,
  description,
  action,
  status,
  children,
  icon: Icon,
  danger = false,
  framed = false,
  tour,
  className,
  contentClassName,
}: SectionCardProps) {
  if (framed || danger) {
    return (
      <section
        data-slot="settings-card"
        className={cn(
          "bg-card min-w-0 rounded-xl border",
          danger ? "border-destructive/25" : "border-border",
          className,
        )}
      >
        <header
          data-tour={tour}
          className={cn(
            HEADER_WITH_ACTION,
            "px-(--card-pad) pt-(--card-pad) sm:items-start",
            children ? "pb-4" : "pb-(--card-pad)",
          )}
        >
          <CardHeading
            title={title}
            description={description}
            status={status}
            tone={danger ? "danger" : "default"}
          />
          {action && <div className={HEADER_ACTION}>{action}</div>}
        </header>
        {children && (
          <div className={cn("px-(--card-pad) pb-(--card-pad)", contentClassName)}>{children}</div>
        )}
      </section>
    );
  }
  return (
    <section className={cn("border-border min-w-0 border-b", className)}>
      <header data-tour={tour} className={cn(HEADER_WITH_ACTION, "py-4 sm:items-center")}>
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          {Icon && (
            <span className="text-muted-foreground grid size-5 shrink-0 place-items-center">
              <Icon className="size-[18px]" strokeWidth={1.75} aria-hidden />
            </span>
          )}
          <div className="min-w-0">
            <div className="flex items-center gap-1">
              <h2 className="console-section-title text-foreground">{title}</h2>
              {description && <ContextHelp>{description}</ContextHelp>}
              {status}
            </div>
          </div>
        </div>
        {action && <div className={HEADER_ACTION}>{action}</div>}
      </header>
      {children && <div className={cn("py-5", contentClassName)}>{children}</div>}
    </section>
  );
}

/**
 * One setting inside a settings card: what it is and what it does on the left,
 * its control on the right, or underneath when a wide control runs out of room.
 * Without a label it is only the row's place in the card's rhythm, for a stacked
 * field (`FormField`) or a block of its own; rows next to each other are parted
 * by a hairline.
 */
/**
 * Rows of short switches side by side once the page's container is wide enough
 * (`@container` on the page), parted by space rather than hairlines, so a list of
 * six on-off choices takes three lines instead of six.
 */
/**
 * A card's fields as rows parted by hairlines, the rhythm `SettingsRow` keeps,
 * for cards built from `FormField layout="row"` rather than `SettingsRow`.
 */
export const SETTINGS_ROWS =
  "divide-border divide-y [&>*:not(:first-child)]:pt-4 [&>*:not(:last-child)]:pb-4";

export const SETTINGS_ROW_GRID =
  "grid gap-x-10 gap-y-5 @3xl:grid-cols-2 [&>[data-slot=settings-row]]:border-0! [&>[data-slot=settings-row]]:p-0!";

export function SettingsRow({
  label,
  description,
  descriptionId,
  htmlFor,
  control,
  children,
  tour,
  className,
}: {
  label?: ReactNode;
  description?: ReactNode;
  /** For the control's `aria-describedby`, so a switch is announced with what it does. */
  descriptionId?: string;
  /** The control's id, so the label names it; without one the label is plain text. */
  htmlFor?: string;
  control?: ReactNode;
  /** Under the label and control, full width: a note, a warning, the fields a switch opens. */
  children?: ReactNode;
  tour?: string;
  className?: string;
}) {
  return (
    <div
      data-slot="settings-row"
      data-tour={tour}
      className={cn(
        "border-border min-w-0 not-first:border-t not-first:pt-4 not-last:pb-4",
        className,
      )}
    >
      {label !== undefined && (
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 has-[>[data-slot=settings-control]>[role=switch]]:flex-nowrap sm:gap-x-6">
          <div className="min-w-0 flex-1 basis-56">
            {htmlFor ? (
              <Label htmlFor={htmlFor} className="text-sm">
                {label}
              </Label>
            ) : (
              <p className="text-foreground text-sm leading-5 font-medium">{label}</p>
            )}
            {description && (
              <p id={descriptionId} className="text-muted-foreground mt-0.5 text-[13px] leading-5">
                {description}
              </p>
            )}
          </div>
          {control && (
            <div
              data-slot="settings-control"
              className="flex max-w-full shrink-0 flex-wrap items-center gap-2"
            >
              {control}
            </div>
          )}
        </div>
      )}
      {children && <div className={cn(label !== undefined && "mt-3")}>{children}</div>}
    </div>
  );
}

interface SettingsSectionProps {
  tour?: string;
  toggleTour?: string;
  collapsible?: boolean;
  defaultOpen?: boolean;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  title: string;
  status?: ReactNode;
  description?: string;
  /** Right-aligned action (e.g. "Save changes" button). */
  action?: ReactNode;
  /** Subdued danger styling for destructive sections. */
  danger?: boolean;
  children: ReactNode;
  className?: string;
}

export function SettingsSection({
  tour,
  toggleTour,
  collapsible = false,
  defaultOpen = false,
  open: controlledOpen,
  onOpenChange,
  title,
  status,
  description,
  action,
  danger,
  children,
  className,
}: SettingsSectionProps) {
  const panelId = useId();
  const [internalOpen, setInternalOpen] = useState(defaultOpen);
  if (useChanged(defaultOpen) && defaultOpen) setInternalOpen(true);
  const open = controlledOpen ?? internalOpen;
  const setOpen = (next: boolean) => {
    setInternalOpen(next);
    onOpenChange?.(next);
  };
  return (
    <section
      data-tour={tour}
      className={cn(
        "min-w-0",
        danger
          ? "border-destructive/30 bg-destructive/[0.03] rounded-xl border p-4 sm:p-5"
          : "border-border border-b py-5",
        className,
      )}
    >
      <header
        className={cn(
          HEADER_WITH_ACTION,
          "sm:items-center",
          children && (!collapsible || open) ? "mb-4" : "",
        )}
      >
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1">
            <h2
              className={cn(
                "console-section-title",
                danger ? "text-destructive" : "text-foreground",
              )}
            >
              {collapsible ? (
                <button
                  id={`${panelId}-toggle`}
                  type="button"
                  data-tour={toggleTour}
                  aria-expanded={open}
                  aria-controls={panelId}
                  onClick={() => setOpen(!open)}
                  data-press-feedback="quiet"
                  className={DISCLOSURE_TRIGGER}
                >
                  {title}
                  <ChevronDown
                    aria-hidden
                    className={cn(
                      "text-muted-foreground size-3.5 shrink-0 transition-transform motion-reduce:transition-none",
                      open && "rotate-180",
                    )}
                  />
                </button>
              ) : (
                title
              )}
            </h2>
            {description && !danger && !collapsible && <ContextHelp>{description}</ContextHelp>}
            {status}
          </div>
          {description && (danger || collapsible) && (
            <p className="text-muted-foreground mt-1 max-w-3xl text-sm leading-relaxed">
              {description}
            </p>
          )}
        </div>
        {action && <div className={HEADER_ACTION}>{action}</div>}
      </header>
      {collapsible ? (
        <DisclosureContent
          id={panelId}
          open={open}
          triggerId={`${panelId}-toggle`}
          mountOnOpen={false}
          onReveal={() => setOpen(true)}
        >
          {children}
        </DisclosureContent>
      ) : (
        <div>{children}</div>
      )}
    </section>
  );
}

/**
 * Settings most people never change, folded into one row that says where they stand.
 *
 * Closed, it is a single card: the group's name and a summary of its state ("As your
 * organization set them", "2 changes"), so a page leads with what matters and still
 * shows that the rest exists. Open, the group's own cards follow it as siblings rather
 * than inside it - a card holding cards is the nested box the console does not draw.
 * The cards stay mounted while folded, so a unified save still sees their fields.
 */
export function SettingsFold({
  title,
  summary,
  defaultOpen = false,
  tour,
  children,
}: {
  title: string;
  summary: ReactNode;
  defaultOpen?: boolean;
  /** `data-tour` of the toggle, for a tour step whose target is folded inside. */
  tour?: string;
  children: ReactNode;
}) {
  const panelId = useId();
  const [open, setOpen] = useState(defaultOpen);
  return (
    <>
      <section
        data-slot="settings-fold"
        className="bg-card border-border min-w-0 rounded-xl border"
      >
        <button
          id={`${panelId}-toggle`}
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          data-tour={tour}
          onClick={() => setOpen(!open)}
          data-press-feedback="quiet"
          className="hover:bg-foreground/[0.03] focus-visible:outline-ring flex w-full items-center gap-4 rounded-xl px-(--card-pad) py-3.5 text-start transition-colors focus-visible:outline-2 focus-visible:-outline-offset-2"
        >
          <span className="min-w-0 flex-1">
            <span className="text-foreground block text-[15px] leading-6 font-semibold">
              {title}
            </span>
            <span className="text-muted-foreground block text-[13px] leading-5">{summary}</span>
          </span>
          <ChevronDown
            aria-hidden
            className={cn(
              "text-muted-foreground size-4 shrink-0 transition-transform motion-reduce:transition-none",
              open && "rotate-180",
            )}
          />
        </button>
      </section>
      <DisclosureContent
        id={panelId}
        open={open}
        triggerId={`${panelId}-toggle`}
        mountOnOpen={false}
        onReveal={() => setOpen(true)}
        // Folded, it is an empty item in the page's column: take back the gap above it.
        className={cn("min-w-0", !open && "-mt-4")}
      >
        <div className="flex min-w-0 flex-col gap-4">{children}</div>
      </DisclosureContent>
    </>
  );
}

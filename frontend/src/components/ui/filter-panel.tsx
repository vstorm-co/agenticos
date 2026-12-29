"use client";
import type { ReactElement, ReactNode } from "react";
import { useTranslations } from "next-intl";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { Button } from "./button";
import { Dialog, DialogTrigger, DialogContent, DialogTitle, DialogClose } from "./dialog";
import { Popover, PopoverTrigger, PopoverContent } from "./popover";

/** Keep the same filters and trigger when the available space calls for a sheet. */
export function FilterPanel({
  title,
  trigger,
  children,
  className,
  open,
  onOpenChange,
}: {
  title: string;
  trigger: ReactElement;
  children: ReactNode;
  className: string;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const phone = usePhoneLayout();
  if (phone)
    return (
      <PhoneFilters title={title} trigger={trigger} open={open} onOpenChange={onOpenChange}>
        {children}
      </PhoneFilters>
    );
  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      <PopoverContent align="end" aria-label={title} className={className}>
        {children}
      </PopoverContent>
    </Popover>
  );
}
export function PhoneFilters({
  title,
  trigger,
  children,
  open,
  onOpenChange,
}: {
  title: string;
  trigger: ReactElement;
  children: ReactNode;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const t = useTranslations("common");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogTrigger
        asChild
        onMouseDown={(event) => {
          // The dock shrinks on blur. Let the sheet take focus after the click.
          if (event.currentTarget.closest("[data-phone-search]")?.contains(document.activeElement))
            event.preventDefault();
        }}
      >
        {trigger}
      </DialogTrigger>
      <DialogContent
        className="grid-rows-[auto_minmax(0,1fr)_auto] gap-3 overflow-hidden px-4"
        aria-describedby={undefined}
      >
        <DialogTitle className="min-h-9 content-center px-10 text-center">{title}</DialogTitle>
        <div className="min-h-0 space-y-3 overflow-y-auto overscroll-contain [&_[role=combobox]]:min-h-11">
          {children}
        </div>
        <DialogClose asChild>
          <Button type="button" className="h-11 w-full">
            {t("done")}
          </Button>
        </DialogClose>
      </DialogContent>
    </Dialog>
  );
}

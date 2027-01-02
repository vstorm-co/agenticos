"use client";

import { useTranslations } from "next-intl";
import { useState, type ComponentProps, type ReactNode } from "react";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import type { Column } from "./data-table";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "./dialog";
import { PhoneResourceRow } from "./phone-resource-row";

type Summary = Pick<
  ComponentProps<typeof PhoneResourceRow>,
  "name" | "avatar" | "access" | "subtitle" | "detail" | "label" | "trailing" | "data-tour"
>;

/** Resources without a detail route keep the list in place under a sheet. */
export function PhoneResourceDetails({ children, ...summary }: Summary & { children: ReactNode }) {
  const t = useTranslations("common");
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <PhoneResourceRow {...summary} aria-haspopup="dialog" onOpen={() => setOpen(true)} />
      <DialogContent className={cn(DIALOG_FORM, DIALOG_COLUMN)} aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>
            {t("details")}
            <span className="sr-only"> — {summary.name}</span>
          </DialogTitle>
        </DialogHeader>
        <div
          className={cn(
            DIALOG_BODY,
            "@container/table text-sm [overflow-wrap:anywhere] [&_button]:min-h-11 [&_button]:min-w-11",
          )}
        >
          {children}
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Use the table's own cells so permissions, status messages and actions stay identical. */
export function PhoneTableDetails<T>({ row, columns }: { row: T; columns: Column<T>[] }) {
  return (
    <>
      <div className="min-w-0 pb-3 [&_.truncate]:whitespace-normal">{columns[0]?.cell(row)}</div>
      <dl className="border-border/60 divide-border/60 divide-y border-t">
        {columns.slice(1).map((column) => {
          const value = column.cell(row);
          if (value == null || value === false) return null;
          return (
            <div
              className={cn(
                "flex min-w-0 gap-2 py-3 last:pb-0",
                column.align === "right"
                  ? "flex-wrap items-center justify-between [&>dd]:ms-auto"
                  : "flex-col",
              )}
              key={column.key}
            >
              <dt className="text-muted-foreground text-xs font-medium">
                {column.stackedLabel ?? column.header}
              </dt>
              <dd className="min-w-0">{value}</dd>
            </div>
          );
        })}
      </dl>
    </>
  );
}

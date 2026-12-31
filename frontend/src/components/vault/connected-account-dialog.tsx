"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { ContextHelp } from "@/components/ui/context-help";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";

export function ConnectedAccountDialog({
  title,
  description,
  icon,
  onClose,
  primaryAction,
  children,
}: {
  title: string;
  /** What there is to know before connecting: behind the "?", never above the first field. */
  description: string;
  /** The service's own mark. */
  icon?: ReactNode;
  onClose: () => void;
  primaryAction?: ReactNode;
  children: ReactNode;
}) {
  const t = useTranslations("common");
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className={cn(DIALOG_FORM, DIALOG_COLUMN)}>
        <DialogHeader className="flex-row items-center gap-3 space-y-0">
          {icon && (
            <span className="grid size-11 shrink-0 place-items-center rounded-xl border bg-white">
              {icon}
            </span>
          )}
          <DialogTitle>{title}</DialogTitle>
          <ContextHelp>{description}</ContextHelp>
          <DialogDescription className="sr-only">{description}</DialogDescription>
        </DialogHeader>
        <div className={cn(DIALOG_BODY, "overscroll-contain")}>{children}</div>
        {primaryAction && (
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            {primaryAction}
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  );
}

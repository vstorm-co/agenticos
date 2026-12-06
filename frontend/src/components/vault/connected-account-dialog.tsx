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
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";

export function ConnectedAccountDialog({
  title,
  description,
  onClose,
  primaryAction,
  children,
}: {
  title: string;
  description: string;
  onClose: () => void;
  primaryAction?: ReactNode;
  children: ReactNode;
}) {
  const t = useTranslations("common");
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className={cn(DIALOG_FORM, DIALOG_COLUMN)}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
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

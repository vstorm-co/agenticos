"use client";

import { useTranslations } from "next-intl";

import { ConfirmDialog } from "@/components/ui/confirm-dialog";

/**
 * The explicit way past a test: saving without one is allowed, but only after
 * being told what it risks. The server records that the save was unverified.
 */
export function UnverifiedSaveDialog({
  open,
  onOpenChange,
  onConfirm,
  affected,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
  /** How many knowledge bases the change reaches. */
  affected: number;
}) {
  const t = useTranslations("kb");
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("unverifiedTitle")}
      description={t("unverifiedBody")}
      cancelLabel={t("cancel")}
      confirmLabel={t("unverifiedConfirm")}
      destructive
      onConfirm={() => {
        onOpenChange(false);
        onConfirm();
      }}
    >
      {affected > 0 && (
        <p className="text-muted-foreground text-sm">
          {t("unverifiedAffected", { count: affected })}
        </p>
      )}
    </ConfirmDialog>
  );
}

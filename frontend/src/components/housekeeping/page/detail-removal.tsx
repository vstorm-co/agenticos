"use client";

import { useState } from "react";
import { UserMinus } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useRemoveMember } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import type { MemberRemoval } from "@/lib/housekeeping-api";

/**
 * Removal, offered on a review once the member is past the organization's removal
 * threshold. The confirmation lists what removal ends, says what stays theirs, and says
 * it cannot be undone.
 */
export function DetailRemoval({
  membershipId,
  name,
  removal,
  onRemoved,
}: {
  membershipId: string;
  name: string;
  removal: MemberRemoval;
  onRemoved: () => void;
}) {
  const t = useTranslations("housekeeping.detail.removal");
  const tErrors = useTranslations("errors");
  const remove = useRemoveMember(membershipId);
  const [open, setOpen] = useState(false);
  const ends = removal.revokes.filter((step) => step.count !== 0);

  async function confirm() {
    try {
      await remove.mutateAsync();
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
      return;
    }
    setOpen(false);
    toast.success(t("removed", { name }));
    onRemoved();
  }

  return (
    <div className="border-destructive/40 space-y-2 rounded-lg border p-3">
      <p className="text-sm font-medium">{t("title")}</p>
      <p className="text-muted-foreground text-xs">
        {t("past", { days: removal.days_inactive, threshold: removal.threshold_days })}
      </p>
      <Button type="button" size="sm" variant="outline" onClick={() => setOpen(true)}>
        <UserMinus aria-hidden className="size-4" />
        {t("open", { name })}
      </Button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={t("confirmTitle", { name })}
        description={t("ends")}
        confirmLabel={t("confirm")}
        destructive
        loading={remove.isPending}
        onConfirm={confirm}
      >
        <div className="space-y-3 text-sm">
          <ul className="list-disc space-y-1 pl-5">
            {ends.map((step) => (
              <li key={step.what}>{t(`steps.${step.what}`, { count: step.count ?? 0 })}</li>
            ))}
          </ul>
          <p className="text-muted-foreground">{t("stays", { count: removal.owned })}</p>
          <p className="text-destructive font-medium">{t("irreversible")}</p>
        </div>
      </ConfirmDialog>
    </div>
  );
}

"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { displayName } from "@/components/orgs/member-identity";
import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Label,
} from "@/components/ui";
import { useMembers } from "@/hooks";
import { usePermissions, useRoleCatalog } from "@/hooks/use-permissions";
import { useTransferOwner } from "@/hooks/use-transfer-owner";
import { fieldProblems, getErrorMessage } from "@/lib/api-error";
import { DIALOG_FORM } from "@/lib/dialog-sizes";
import { HANDS_OVER_ANY, keepsPreviousOwner, recipients, type OwnerTarget } from "@/lib/ownership";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";
import { encodeSubject } from "./grants";
import { SubjectPicker } from "./subject-picker";

interface TransferOwnerDialogProps {
  target: OwnerTarget;
  ownerId: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/**
 * Hands something to another member: pick who, then a step that says what changes for
 * this kind before anything is sent. The switch is immediate. Rendered only for a caller
 * the server or the permission set says may make it, and mounted only while open, so each
 * opening starts from an empty choice. A refusal is shown under the picker.
 */
export function TransferOwnerDialog({
  target,
  ownerId,
  open,
  onOpenChange,
}: TransferOwnerDialogProps) {
  const t = useTranslations("ownership");
  const tErrors = useTranslations("errors");
  const activeOrgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const userId = useAuthStore((state) => state.user?.id ?? null);
  const { members } = useMembers(activeOrgId);
  const { catalog } = useRoleCatalog();
  const { scopeOf } = usePermissions();
  const transfer = useTransferOwner(target, ownerId);
  const [subject, setSubject] = useState("");
  const [keep, setKeep] = useState(true);
  const [confirming, setConfirming] = useState(false);
  const candidates = recipients(members, target.kind, { ownerId, catalog });
  const chosen = candidates.find(
    (member) => encodeSubject({ kind: "user", id: member.user_id }) === subject,
  );
  const review = confirming && chosen !== undefined ? chosen : null;
  // A previous owner who left the organization gets no grant, so they are not offered one.
  const owner = members.find((member) => member.user_id === ownerId);
  const offerKeep = keepsPreviousOwner(target.kind) && owner !== undefined;
  const refusal =
    transfer.error === null
      ? null
      : (fieldProblems(transfer.error).find((problem) => problem.field === "user_id")?.message ??
        getErrorMessage(transfer.error, tErrors));
  const losesIt = ownerId === userId && scopeOf(HANDS_OVER_ANY[target.kind]) !== "all";

  function send(member: NonNullable<typeof chosen>) {
    transfer.handOver(
      { userId: member.user_id, keepPreviousOwner: offerKeep && keep, name: displayName(member) },
      () => onOpenChange(false),
    );
    setConfirming(false);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={DIALOG_FORM}>
        <DialogHeader>
          <DialogTitle>{t("title", { kind: target.kind })}</DialogTitle>
          <DialogDescription>
            {review ? t(`consequence.${target.kind}`, { name: displayName(review) }) : t("why")}
          </DialogDescription>
        </DialogHeader>
        {review === null ? (
          <div className="space-y-3">
            <div className="space-y-2">
              <Label htmlFor="new-owner">{t("newOwner")}</Label>
              <SubjectPicker
                id="new-owner"
                members={candidates}
                groups={[]}
                value={subject}
                onChange={(value) => {
                  setSubject(value);
                  transfer.reset();
                }}
                placeholder={t("choose")}
              />
              {refusal && (
                <p role="alert" className="text-destructive text-xs">
                  {refusal}
                </p>
              )}
            </div>
            {offerKeep && (
              <label className="flex items-center gap-2 text-sm">
                <Checkbox checked={keep} onCheckedChange={(value) => setKeep(value === true)} />
                {ownerId === userId ? t("keepMine") : t("keepTheirs", { name: displayName(owner) })}
              </label>
            )}
          </div>
        ) : (
          losesIt && <p className="text-muted-foreground text-sm">{t("noTakingBack")}</p>
        )}
        <DialogFooter>
          <Button
            variant="outline"
            disabled={transfer.pending}
            onClick={() => (review ? setConfirming(false) : onOpenChange(false))}
          >
            {review ? t("back") : t("cancel")}
          </Button>
          {review ? (
            <Button disabled={transfer.pending} onClick={() => send(review)}>
              {t("submit")}
            </Button>
          ) : (
            <Button disabled={!chosen || transfer.pending} onClick={() => setConfirming(true)}>
              {t("continue")}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

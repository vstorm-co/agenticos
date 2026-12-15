"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { displayName } from "@/components/orgs/member-identity";
import { encodeSubject } from "@/components/sharing/grants";
import { SubjectPicker } from "@/components/sharing/subject-picker";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Label,
} from "@/components/ui";
import { useMembers } from "@/hooks";
import { useTenantId } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { getErrorMessage } from "@/lib/api-error";
import type { EstateItem, MemberEstate, WindDownItem } from "@/lib/housekeeping-api";
import { HANDS_OVER_ANY, transferOwner, type OwnerTarget } from "@/lib/ownership";
import type { OrganizationMember } from "@/types";

/** Whether the review may hand this item to someone else. */
export const transferable = (item: EstateItem) => item.actions.includes("transfer");

/** The owner route that hands an item back, for Undo; null where it has none. */
export function ownerTarget(
  item: Pick<EstateItem, "resource_type" | "resource_id" | "agent_id">,
): OwnerTarget | null {
  switch (item.resource_type) {
    case "agent":
    case "workflow":
    case "skill":
      return { kind: item.resource_type, id: item.resource_id };
    case "knowledge_base":
      return { kind: "collection", id: item.resource_id };
    case "routine":
      return item.agent_id
        ? { kind: "routine", agentId: item.agent_id, id: item.resource_id }
        : null;
    default:
      return null;
  }
}

/**
 * Undo for a review's hand-over: each item goes back to the member through its own owner
 * route, which only a caller who may hand over anybody's can use, so only those are offered.
 */
export function useHandBack(estate: Pick<MemberEstate, "user_id">) {
  const t = useTranslations("housekeeping.detail.estate");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const { scopeOf } = usePermissions();

  function targets(done: readonly WindDownItem[], items: readonly EstateItem[]): OwnerTarget[] {
    const handed = new Set(
      done.map((outcome) => `${outcome.resource_type}:${outcome.resource_id}`),
    );
    return items
      .filter((item) => handed.has(`${item.resource_type}:${item.resource_id}`))
      .flatMap((item) => {
        const target = ownerTarget(item);
        return target && scopeOf(HANDS_OVER_ANY[target.kind]) === "all" ? [target] : [];
      })
      .sort((a, b) => Number(a.kind !== "agent") - Number(b.kind !== "agent"));
  }

  async function run(back: readonly OwnerTarget[]) {
    let returned = 0;
    let routines = false;
    try {
      for (const target of back) {
        await transferOwner(target, estate.user_id, false);
        returned += 1;
        routines ||= target.kind === "routine";
      }
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
    await queryClient.invalidateQueries();
    if (returned > 0) {
      toast.success(t("handedBack", { count: returned, routines: routines ? "yes" : "no" }));
    }
  }

  return { targets, run };
}

/**
 * "Transfer to…" for the items picked in a member's review: one member receives all of
 * them, and the member under review keeps no access. Neither they nor anyone else who
 * stopped acting here is offered; the server refuses both as well.
 */
export function EstateTransfer({
  member,
  inactive,
  picked,
  pending,
  onTransfer,
}: {
  member: { user_id: string; name: string };
  inactive: readonly string[];
  picked: EstateItem[];
  pending: boolean;
  onTransfer: (to: OrganizationMember) => void;
}) {
  const t = useTranslations("housekeeping.detail.estate");
  const tOwner = useTranslations("ownership");
  const orgId = useTenantId() ?? "";
  const { members } = useMembers(orgId);
  const [open, setOpen] = useState(false);
  const [subject, setSubject] = useState("");
  const moving = picked.filter(transferable);
  const candidates = members.filter(
    (candidate) => candidate.user_id !== member.user_id && !inactive.includes(candidate.user_id),
  );
  const chosen = candidates.find(
    (candidate) => encodeSubject({ kind: "user", id: candidate.user_id }) === subject,
  );
  const close = () => {
    setOpen(false);
    setSubject("");
  };

  return (
    <>
      <Button
        type="button"
        size="sm"
        variant="outline"
        disabled={moving.length === 0 || pending}
        onClick={() => setOpen(true)}
      >
        {t("transferTo")}
      </Button>
      <Dialog open={open} onOpenChange={close}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("transferTitle", { count: moving.length })}</DialogTitle>
            <DialogDescription>{t("transferWhy", { name: member.name })}</DialogDescription>
          </DialogHeader>
          <div className="space-y-2">
            <Label htmlFor="estate-new-owner">{tOwner("newOwner")}</Label>
            <SubjectPicker
              id="estate-new-owner"
              members={candidates}
              groups={[]}
              value={subject}
              onChange={setSubject}
              placeholder={tOwner("choose")}
            />
            {picked.length > moving.length && (
              <p className="text-muted-foreground text-xs">
                {t("transferSkipped", { count: picked.length - moving.length })}
              </p>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={close}>
              {tOwner("cancel")}
            </Button>
            {chosen ? (
              <Button
                onClick={() => {
                  close();
                  onTransfer(chosen);
                }}
              >
                {t("transferSubmit", { count: moving.length, name: displayName(chosen) })}
              </Button>
            ) : (
              <Button disabled>{tOwner("submit")}</Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

"use client";

import { useState } from "react";
import { UserRoundCog } from "lucide-react";
import { useTranslations } from "next-intl";

import { ActionTooltip, Button, TooltipProvider } from "@/components/ui";
import { usePermissions } from "@/hooks/use-permissions";
import { HANDS_OVER_ANY, type OwnerTarget } from "@/lib/ownership";
import { useAuthStore } from "@/stores";
import { TransferOwnerDialog } from "./transfer-owner-dialog";

/**
 * A row's "Transfer ownership" icon, for kinds without a sharing panel. Shown to its owner
 * signed in as themselves, or to a caller who may hand over anybody's; the server decides.
 */
export function TransferOwnerButton({
  target,
  ownerId,
}: {
  target: OwnerTarget;
  ownerId: string | null;
}) {
  const t = useTranslations("ownership");
  const me = useAuthStore((state) => state.user?.id ?? null);
  const impersonating = useAuthStore((state) => Boolean(state.user?.impersonation));
  const { scopeOf } = usePermissions();
  const [open, setOpen] = useState(false);
  const mayTransfer =
    !impersonating &&
    me !== null &&
    (me === ownerId || scopeOf(HANDS_OVER_ANY[target.kind]) === "all");
  if (!mayTransfer) return null;
  return (
    <>
      <TooltipProvider>
        <ActionTooltip label={t("transferAria")}>
          <Button
            variant="ghost"
            size="icon"
            className="h-8 w-8"
            aria-label={t("transferAria")}
            onClick={() => setOpen(true)}
          >
            <UserRoundCog className="h-4 w-4" />
          </Button>
        </ActionTooltip>
      </TooltipProvider>
      {open && (
        <TransferOwnerDialog target={target} ownerId={ownerId} open onOpenChange={setOpen} />
      )}
    </>
  );
}

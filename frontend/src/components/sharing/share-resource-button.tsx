"use client";

import { useState, type ReactNode } from "react";
import { MoreHorizontal, UserPlus } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Button,
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import type { SharingResourceType } from "@/types/sharing";
import { SharingPanel } from "./sharing-panel";

/**
 * Share, on a resource that already exists: who reaches it, changed in place.
 *
 * A skill, a knowledge base or a context file was shared once, in the dialog
 * that created it, and never again - somebody who made a skill for themselves
 * could not hand it to the organization or a group afterwards. This is the
 * agent page's Share button and panel, for any resource the sharing API
 * serves. Shown to everyone who can open the resource, so they can see who
 * else does; only `canManage` may change it.
 */
export function ShareResourceButton({
  resourceType,
  resourceId,
  name,
  canManage,
  className,
  compact = false,
  phoneActions,
}: {
  resourceType: SharingResourceType;
  resourceId: string;
  /** What the dialog's title calls the resource. */
  name: string;
  canManage: boolean;
  className?: string;
  /** Keep only the icon on phones when this sits beside the editor actions. */
  compact?: boolean;
  /** Additional menu rows when a phone toolbar has room for only one trigger. */
  phoneActions?: ReactNode;
}) {
  const t = useTranslations("sharing");
  const common = useTranslations("common");
  const [open, setOpen] = useState(false);
  return (
    <>
      {phoneActions ? (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="outline"
              size="icon"
              className="size-11 rounded-full"
              aria-label={common("resourceActions", { name })}
            >
              <MoreHorizontal aria-hidden />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            data-phone-actions
            align="start"
            className="[&_[role=menuitem]]:min-h-11"
          >
            <DropdownMenuItem onSelect={() => setOpen(true)}>
              <UserPlus aria-hidden />
              {t("share")}
            </DropdownMenuItem>
            {phoneActions}
          </DropdownMenuContent>
        </DropdownMenu>
      ) : (
        <Button
          variant="outline"
          onClick={() => setOpen(true)}
          aria-label={t("share")}
          className={cn(compact && "max-md:size-9 max-md:p-0", className)}
        >
          <UserPlus className="h-4 w-4" />
          <span className={cn(compact && "max-md:sr-only")}>{t("share")}</span>
        </Button>
      )}
      <ShareResourceDialog
        open={open}
        onOpenChange={setOpen}
        resourceType={resourceType}
        resourceId={resourceId}
        name={name}
        canManage={canManage}
      />
    </>
  );
}

/** The same panel for a caller whose Share sits in a menu, and so opens it itself. */
export function ShareResourceDialog({
  open,
  onOpenChange,
  resourceType,
  resourceId,
  name,
  canManage,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  resourceType: SharingResourceType;
  resourceId: string;
  name: string;
  canManage: boolean;
}) {
  const t = useTranslations("sharing");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent mobilePresentation="sheet" className={cn(DIALOG_COLUMN, DIALOG_FORM)}>
        <DialogHeader>
          <DialogTitle>{t("shareNamed", { name })}</DialogTitle>
        </DialogHeader>
        <div className={DIALOG_BODY}>
          <SharingPanel resourceType={resourceType} resourceId={resourceId} canManage={canManage} />
        </div>
      </DialogContent>
    </Dialog>
  );
}

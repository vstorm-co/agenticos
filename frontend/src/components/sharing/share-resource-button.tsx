"use client";

import { useState, type ReactNode } from "react";
import { UserPlus } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button, Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui";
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
}: {
  resourceType: SharingResourceType;
  resourceId: string;
  /** What the dialog's title calls the resource. */
  name: string;
  canManage: boolean;
  className?: string;
  /** Keep only the icon on phones when this sits beside the editor actions. */
  compact?: boolean;
}) {
  return (
    <ShareButton name={name} compact={compact} className={className}>
      <SharingPanel resourceType={resourceType} resourceId={resourceId} canManage={canManage} />
    </ShareButton>
  );
}

/** Share actions open the same dialog on desktop and a sheet on phones. */
export function ShareButton({
  name,
  compact = false,
  className,
  children,
}: {
  name: string;
  compact?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const t = useTranslations("sharing");
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        variant="outline"
        onClick={() => setOpen(true)}
        aria-label={t("share")}
        className={cn(compact && "max-md:size-9 max-md:p-0", className)}
      >
        <UserPlus className="h-4 w-4" />
        <span className={cn(compact && "max-md:sr-only")}>{t("share")}</span>
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          aria-describedby={undefined}
          mobilePresentation="sheet"
          className={cn(DIALOG_COLUMN, DIALOG_FORM)}
        >
          <DialogHeader>
            <DialogTitle>{t("shareNamed", { name })}</DialogTitle>
          </DialogHeader>
          <div className={DIALOG_BODY}>{children}</div>
        </DialogContent>
      </Dialog>
    </>
  );
}

"use client";

import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { SectionCard } from "@/components/settings/settings-section";
import { Button } from "@/components/ui/button";
import { useBlockedMembers, useUnblockMember } from "@/hooks/use-moderation";
import { getErrorMessage } from "@/lib/api-error";
import { formatDate } from "@/lib/utils";

/** The members the reader blocked in this organization, each with a way back. */
export function BlockedMembersSection() {
  const t = useTranslations("moderation");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const blocks = useBlockedMembers();
  const unblock = useUnblockMember();

  const lift = async (userId: string, name: string) => {
    try {
      await unblock.mutateAsync(userId);
      toast.success(t("unblocked", { name }));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors, t("unblockFailed")));
    }
  };

  return (
    <SectionCard framed title={t("blockedTitle")} description={t("blockedDescription")}>
      {blocks.isError ? (
        <p role="alert" className="text-destructive text-sm">
          {t("failedLoad")}
        </p>
      ) : blocks.data && blocks.data.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("noBlocked")}</p>
      ) : (
        <ul className="divide-border divide-y">
          {blocks.data?.map((block) => (
            <li key={block.user_id} className="flex items-center gap-3 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">{block.name}</p>
                <p className="text-muted-foreground truncate text-xs">
                  {t("blockedOn", {
                    email: block.email,
                    date: formatDate(block.blocked_at, locale),
                  })}
                </p>
              </div>
              <Button
                variant="outline"
                size="sm"
                disabled={unblock.isPending}
                onClick={() => void lift(block.user_id, block.name)}
              >
                {t("unblock")}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </SectionCard>
  );
}

"use client";

import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { PersonFace } from "@/components/chat/person-face";
import { SectionCard } from "@/components/settings/settings-section";
import { Button } from "@/components/ui";
import { useBlockedMembers, useUnblockMember } from "@/hooks/use-moderation";
import { getErrorMessage } from "@/lib/api-error";
import { timeAgo } from "@/lib/utils";

/** The members the reader blocked in this organization, each with a way back. */
export function BlockedMembersSection() {
  const t = useTranslations("moderation");
  const tTime = useTranslations("time");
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
        <p role="alert" className="text-destructive-ink text-sm">
          {t("failedLoad")}
        </p>
      ) : blocks.data && blocks.data.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("noBlocked")}</p>
      ) : (
        // Rules between rows, not a bordered box inside the card's own.
        <ul className="divide-border border-border divide-y border-y">
          {blocks.data?.map((block) => (
            <li key={block.user_id} className="flex items-center justify-between gap-3 py-3">
              <div className="flex min-w-0 items-center gap-3">
                <PersonFace person={block} className="size-9 shrink-0 text-xs" />
                <div className="min-w-0">
                  <p className="text-foreground truncate text-sm font-medium">{block.name}</p>
                  <p className="text-muted-foreground truncate text-xs">
                    {t("blockedOn", {
                      email: block.email,
                      ago: timeAgo(block.blocked_at, tTime, locale),
                    })}
                  </p>
                </div>
              </div>
              <Button
                variant="ghost"
                size="sm"
                className="text-muted-foreground h-8 shrink-0"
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

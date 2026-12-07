"use client";

import { useTranslations } from "next-intl";

import { FindingActions, FindingBadge, type FindingAction } from "@/components/housekeeping";
import { ConfirmDialog } from "@/components/ui";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { ChannelBot } from "@/types/channels";

interface BotReviewProps {
  bot: ChannelBot;
  finding: HousekeepingFinding;
  onDeactivate: (bot: ChannelBot) => void;
  onDelete: (bot: ChannelBot) => void;
}

/**
 * Why housekeeping suggests a bot, and what to do about it: a bot nobody
 * messages is switched off, and one off for long is deleted.
 */
export function BotReview({ bot, finding, onDeactivate, onDelete }: BotReviewProps) {
  const t = useTranslations("housekeeping.actions");
  const action: FindingAction =
    finding.reason_key === "deactivated_long"
      ? { key: "delete", label: t("delete"), destructive: true, onSelect: () => onDelete(bot) }
      : { key: "deactivate", label: t("deactivate"), onSelect: () => onDeactivate(bot) };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <FindingBadge finding={finding} />
      <FindingActions finding={finding} actions={[action]} />
    </div>
  );
}

interface DeleteBotDialogProps {
  bot: ChannelBot;
  pending: boolean;
  onConfirm: () => void;
  onClose: () => void;
}

/** Deleting a bot housekeeping suggested, once its name is typed. */
export function DeleteBotDialog({ bot, pending, onConfirm, onClose }: DeleteBotDialogProps) {
  const t = useTranslations("housekeeping.delete");
  return (
    <ConfirmDialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("title", { name: bot.name })}
      description={t("botDescription")}
      confirmLabel={t("confirm")}
      confirmText={bot.name}
      destructive
      loading={pending}
      onConfirm={onConfirm}
    />
  );
}

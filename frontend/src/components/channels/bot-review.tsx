"use client";

import { useTranslations } from "next-intl";

import type { FindingAction } from "@/components/housekeeping";
import { ConfirmDialog } from "@/components/ui";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { ChannelBot } from "@/types/channels";

interface BotReviewHandlers {
  onDeactivate: (bot: ChannelBot) => void;
  onDelete: (bot: ChannelBot) => void;
}

/**
 * What a bot's Review menu offers for its suggestion: a bot nobody messages is
 * paused, and one paused for long is deleted.
 */
export function useBotReviewActions({ onDeactivate, onDelete }: BotReviewHandlers) {
  const t = useTranslations("housekeeping.actions");
  return (bot: ChannelBot, finding: HousekeepingFinding): FindingAction[] => [
    finding.reason_key === "deactivated_long"
      ? { key: "delete", label: t("delete"), destructive: true, onSelect: () => onDelete(bot) }
      : { key: "deactivate", label: t("deactivate"), onSelect: () => onDeactivate(bot) },
  ];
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

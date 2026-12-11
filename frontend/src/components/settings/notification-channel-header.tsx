"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";

import { ChannelPlatformIcon } from "@/components/channels/channel-platform-icon";
import {
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import {
  CHAT_NOTIFICATION_CHANNELS,
  type ChatNotificationChannel,
  type NotificationChannel,
} from "@/lib/notification-preferences-api";
import { cn } from "@/lib/utils";
import { CHANNEL_LABEL } from "./notification-event-catalog";
import { NotificationChannelMenu } from "./notification-channel-menu";

/** The channels every event offers a column for; the fourth is the chat platform picked in its header. */
export const FIXED_CHANNELS = [
  "in_app",
  "email",
  "push",
] as const satisfies readonly NotificationChannel[];

/**
 * One column per channel, shared by the header and every row so the switches line up under it.
 * Capped at the row's width: at 320px the card is narrower than the 18.5rem, and the columns
 * give way rather than pushing the last switches past the card's edge.
 */
export const MATRIX =
  "grid w-[18.5rem] max-w-full shrink-0 grid-cols-[repeat(3,minmax(0,3.5rem))_minmax(0,8rem)] gap-0 lg:w-[23rem] lg:grid-cols-[repeat(3,minmax(0,4rem))_minmax(0,11rem)]";

interface NotificationChannelHeaderProps {
  query: string;
  onQuery: (query: string) => void;
  chatChannel: ChatNotificationChannel;
  onChatChannel: (channel: ChatNotificationChannel) => void;
  loading: boolean;
  summary: (channel: NotificationChannel) => { on: number; total: number };
  locked: (channel: NotificationChannel) => boolean;
  onApply: (channel: NotificationChannel, enabled: boolean) => void;
}

/** The search box and, above each column of switches, the menu that switches the whole column. */
export function NotificationChannelHeader({
  query,
  onQuery,
  chatChannel,
  onChatChannel,
  loading,
  summary,
  locked,
  onApply,
}: NotificationChannelHeaderProps) {
  const t = useTranslations("pages.settings");
  const channelId = useId();
  const menu = (channel: NotificationChannel, compact = false) => (
    <NotificationChannelMenu
      channel={channel}
      summary={summary(channel)}
      disabled={loading || locked(channel)}
      onApply={(enabled) => onApply(channel, enabled)}
      compact={compact}
    />
  );
  return (
    // Pinned on a phone: the column names are only in this row, and a
    // screen below it was a wall of unlabelled switches. Lifted by the
    // page inset, which a sticky row otherwise leaves open above it.
    <div className="max-sm:bg-card flex flex-col gap-3 max-sm:sticky max-sm:-top-(--page-inset-top) max-sm:z-10 max-sm:py-2 sm:flex-row sm:items-center sm:gap-4">
      <SearchInput
        value={query}
        onChange={onQuery}
        placeholder={t("notificationSearch")}
        className="w-full min-w-0 sm:flex-1"
      />
      <div className={cn(MATRIX, "items-center self-end text-center text-xs sm:self-auto")}>
        {FIXED_CHANNELS.map((channel) => (
          <span key={channel} className="flex min-w-0 justify-center">
            {menu(channel)}
          </span>
        ))}
        <span className="flex min-w-0 items-center gap-1">
          <Select
            value={chatChannel}
            onValueChange={(value) => {
              const channel = CHAT_NOTIFICATION_CHANNELS.find((item) => item === value);
              if (channel) onChatChannel(channel);
            }}
          >
            <SelectTrigger
              id={channelId}
              aria-label={t("chatChannelPreferences")}
              // Below lg the column only fits the platform's icon beside the menu button.
              className="h-8 min-w-0 flex-1 px-2 text-xs max-sm:px-1 max-lg:[&_[data-platform-name]]:sr-only"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {CHAT_NOTIFICATION_CHANNELS.map((channel) => (
                <SelectItem key={channel} value={channel}>
                  <span className="flex items-center gap-2">
                    <ChannelPlatformIcon platform={channel} className="size-5 bg-transparent" />
                    <span data-platform-name>{t(CHANNEL_LABEL[channel])}</span>
                  </span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {menu(chatChannel, true)}
        </span>
      </div>
    </div>
  );
}

"use client";

import { ChevronDown } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui";
import type { NotificationChannel } from "@/lib/notification-preferences-api";
import { cn } from "@/lib/utils";
import { CHANNEL_LABEL, channelSelector } from "./notification-event-catalog";

interface NotificationChannelMenuProps {
  channel: NotificationChannel;
  /** The server's pairs for this channel, on all pages. */
  summary: { on: number; total: number };
  disabled: boolean;
  onApply: (enabled: boolean) => void;
  /** Only the chevron, for the chat column, whose label is the platform picker beside it. */
  compact?: boolean;
}

/** A column header that opens a menu to switch the whole channel on or off. */
export function NotificationChannelMenu({
  channel,
  summary,
  disabled,
  onApply,
  compact = false,
}: NotificationChannelMenuProps) {
  const t = useTranslations("pages.settings");
  const { on, total } = summary;
  const state = on === 0 ? "none" : on === total ? "all" : "mixed";
  const stateText =
    state === "all"
      ? t("channelStateAll")
      : state === "none"
        ? t("channelStateNone")
        : t("channelStateSome", { on, total });
  const name = t(CHANNEL_LABEL[channel]);
  const label =
    total === 0
      ? name
      : t("channelMenuLabel", {
          channel: channelSelector(channel),
          platform: name,
          state: stateText,
        });
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild disabled={disabled}>
        <Button
          type="button"
          variant="ghost"
          size={compact ? "icon-sm" : "sm"}
          disabled={disabled}
          aria-label={label}
          data-summary={state}
          className={cn(
            "text-muted-foreground shrink-0 font-normal",
            // A label wraps between words only; the chevron needs room the narrow columns lack.
            !compact &&
              "h-auto min-h-8 w-full min-w-0 gap-1 px-0.5 py-1 text-xs leading-tight whitespace-normal [&_svg]:size-3 max-lg:[&_svg]:hidden",
          )}
        >
          {compact ? null : <span className="min-w-0 [overflow-wrap:normal]">{name}</span>}
          {state === "mixed" ? (
            <span aria-hidden className="bg-primary size-1.5 shrink-0 rounded-full" />
          ) : null}
          <ChevronDown aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {total === 0 ? null : <DropdownMenuLabel>{stateText}</DropdownMenuLabel>}
        <DropdownMenuItem disabled={on === total} onSelect={() => onApply(true)}>
          {t("channelTurnOn")}
        </DropdownMenuItem>
        <DropdownMenuItem disabled={on === 0} onSelect={() => onApply(false)}>
          {t("channelTurnOff")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

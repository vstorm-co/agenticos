"use client";

import { PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { PhoneResourceDetails, PhoneTableDetails } from "@/components/ui/phone-resource-details";

import { Fragment, useMemo, useState, type ReactNode } from "react";
import {
  MoreHorizontal,
  Pause,
  Pencil,
  Play,
  Trash2,
  Users,
  Stethoscope,
  type LucideIcon,
} from "lucide-react";

import { BotAgentCell } from "./bot-agent-cell";
import type { PublishAnswer } from "./unbind-slot";
import { ChannelDiagnosticsDialog } from "./channel-diagnostics-dialog";
import { ChannelPlatformIcon } from "@/components/channels/channel-platform-icon";
import { FindingActions, FindingBadge, type FindingAction } from "@/components/housekeeping";
import { ReviewSlot } from "@/components/housekeeping/review-slot";
import {
  ActionTooltip,
  Badge,
  Button,
  DataTable,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  TooltipProvider,
  type Column,
} from "@/components/ui";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";
import type { BotAgent, ChannelBot, ChannelPlatform } from "@/types/channels";
import { useTranslations } from "next-intl";

const PLATFORM_LABEL: Record<ChannelPlatform, string> = {
  telegram: "Telegram",
  slack: "Slack",
  mattermost: "Mattermost",
  // i18n-exempt: a product\'s own name, written the same in every language
  teams: "Microsoft Teams",
  // i18n-exempt: Twilio is the provider's own name
  sms: "SMS (Twilio)",
  // i18n-exempt: the name of the protocol, written the same in every language
  email: "Email",
  imessage: "iMessage",

  discord: "Discord",
  matrix: "Matrix",
  // i18n-exempt: a product\'s own name, written the same in every language
  whatsapp: "WhatsApp",
  // i18n-exempt: a product's own name, written the same in every language
  google_chat: "Google Chat",
  // i18n-exempt: a product's own name, written the same in every language
  feishu: "Feishu / Lark",
};

interface ChannelBotsTableProps {
  bots: readonly ChannelBot[];
  busy: boolean;
  loading?: boolean;
  empty?: ReactNode;
  onEdit: (bot: ChannelBot) => void;
  onToggleActive: (bot: ChannelBot) => void;
  onDelete: (bot: ChannelBot) => void;
  /**
   * Opens a Discord bot's role mappings (#2569). Passed only to somebody holding
   * `members:manage`, which every mapping call takes, so nobody else sees the button.
   */
  onMapRoles?: (bot: ChannelBot) => void;
  /** Opens a WhatsApp bot's customers; offered on that platform's rows only. */
  onCustomers?: (bot: ChannelBot) => void;
  /** Passed only to somebody who may bind: `channels:manage` and `agents:view`. */
  onBind?: (bot: ChannelBot) => void;
  onUnbind?: (bot: ChannelBot, agent: BotAgent) => void;
  /** Which agents the viewer may publish, once the agents read has answered. */
  mayPublish?: PublishAnswer;
  /**
   * A bot's housekeeping suggestion and what its Review menu offers; passed only to
   * somebody who may act on one. Its chip goes by the name, its Review first in the
   * actions.
   */
  review?: (bot: ChannelBot) => BotReviewing | undefined;
}

interface BotReviewing {
  finding: HousekeepingFinding;
  actions: FindingAction[];
}

/**
 * What a bot is missing before it can answer anything.
 *
 * Said in the listing rather than discovered by messaging a silent bot, which
 * is how each of these was found the first time. Mattermost does not sign
 * bodies, so the token in the payload is the whole check and a webhook without
 * one refuses every call.
 *
 * **Which credential Slack needs is decided by its transport, not by Slack.**
 * On the Events API the signing secret is what verifies an inbound event, and
 * a bot without one answers 500 to all of them - including the
 * `url_verification` challenge, so Slack reports the Request URL as broken. On
 * Socket Mode nothing inbound is signed and the signing secret is never read;
 * what the bot cannot do without is the `xapp-` App-Level Token, because the
 * socket is opened from this side and there is nothing to open it with.
 *
 * This asked for the signing secret in both modes and never for the app token,
 * which is the worst of the three possible answers: a Socket Mode bot with no
 * transport at all was badged as needing a credential it does not use, and the
 * one it did need went unmentioned. The only evidence was a `logger.warning`
 * inside the container.
 */
function missingCredential(
  bot: ChannelBot,
): "webhookToken" | "noSigningSecret" | "noAppToken" | null {
  if (bot.platform === "mattermost" && bot.webhook_mode && !bot.has_webhook_secret) {
    return "webhookToken";
  }
  if (bot.platform === "slack") {
    if (bot.webhook_mode) return bot.has_slack_signing_secret ? null : "noSigningSecret";
    return bot.has_slack_app_token ? null : "noAppToken";
  }
  return null;
}

/**
 * Dims a paused bot's row, cell by cell, since the table styles rows itself. A bot
 * paused long enough to be suggested for deletion is marked by its chip alone.
 */
function paused(bot: ChannelBot, chip: boolean): string | false {
  return !bot.is_active && !chip && "opacity-60";
}

function pausedChip(reviewing: BotReviewing | undefined): boolean {
  return reviewing?.finding.reason_key === "deactivated_long";
}

/**
 * The organization's channel bots, one row each.
 *
 * A table for the reason the vault is one: every question asked here is a
 * comparison across rows - which of these is live, which has nobody answering
 * on it, which is about to shout a cost footer into a busy channel - and cards
 * put those answers in a different place on every row.
 */
/** A row's action: an icon button beside the row on a wide screen, a menu row on a phone. */
interface BotAction {
  key: string;
  label: string;
  icon: LucideIcon;
  onSelect: () => void;
  tour?: string;
  destructive?: boolean;
}

/**
 * On a phone a bot is one compact block - its name with "…" at the end, its
 * delivery and the agent answering under it - instead of four labelled rows
 * ending in a line of five icons.
 */
const NARROW = {
  bot: "@max-md/table:min-w-0 @max-md/table:flex-1 @max-md/table:basis-[calc(100%-3rem)] @max-md/table:pb-1",
  rest: "@max-md/table:order-1 @max-md/table:pt-0",
  actions: "@max-md/table:w-10 @max-md/table:px-1",
  label: "@max-md/table:[&>[data-slot=stacked-column-label]]:hidden",
};

export function ChannelBotsTable({
  bots,
  busy,
  loading = false,
  empty,
  onEdit,
  onToggleActive,
  onDelete,
  onMapRoles,
  onCustomers,
  onBind,
  onUnbind,
  mayPublish,
  review,
}: ChannelBotsTableProps) {
  const t = useTranslations("pages.channels");
  const tCommon = useTranslations("common");

  const [diagnosticBot, setDiagnosticBot] = useState<ChannelBot | null>(null);
  const rows = useMemo(() => [...bots], [bots]);

  const columns = useMemo<Column<ChannelBot>[]>(
    () => [
      {
        key: "bot",
        header: t("columnBot"),
        className: cn("pl-5", NARROW.bot, NARROW.label),
        cell: (bot) => {
          const reviewing = review?.(bot);
          return (
            <div className="flex items-center gap-3">
              <span className={cn("shrink-0", paused(bot, pausedChip(review?.(bot))))}>
                <ChannelPlatformIcon platform={bot.platform} />
              </span>
              <div className="min-w-0">
                <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                  <p
                    className={cn(
                      "truncate text-sm font-medium",
                      paused(bot, pausedChip(review?.(bot))),
                    )}
                  >
                    {bot.name}
                  </p>
                  {reviewing && <FindingBadge finding={reviewing.finding} />}
                </div>
                <p
                  className={cn(
                    "text-muted-foreground truncate text-xs",
                    paused(bot, pausedChip(review?.(bot))),
                  )}
                >
                  {/* The server, where a platform has one of its own.
                      Mattermost is self-hosted, so "Mattermost" alone does
                      not say which of them this row is about. */}
                  {bot.platform === "feishu" && bot.feishu_region
                    ? t(bot.feishu_region === "cn" ? "feishuRegionCn" : "feishuRegionIntl")
                    : bot.api_base_url
                      ? `${PLATFORM_LABEL[bot.platform] ?? bot.platform} · ${bot.api_base_url}`
                      : (PLATFORM_LABEL[bot.platform] ?? bot.platform)}
                </p>
              </div>
            </div>
          );
        },
      },
      {
        key: "delivery",
        header: t("columnDelivery"),
        className: cn(NARROW.rest, NARROW.label),
        cell: (bot) => {
          const missing = missingCredential(bot);
          return (
            <div
              className={cn(
                "flex flex-col items-start gap-1 @max-md/table:flex-row @max-md/table:flex-wrap",
                paused(bot, pausedChip(review?.(bot))),
              )}
            >
              <Badge variant="outline">
                {bot.webhook_mode
                  ? t("webhook")
                  : t(bot.platform === "feishu" ? "feishuSocket" : "polling")}
              </Badge>
              {missing && <Badge variant="secondary">{t(missing)}</Badge>}
              {/* A live WhatsApp bot with no template holds any answer that
                  is ready after the customer's 24-hour window (#2076). */}
              {bot.is_active && bot.platform === "whatsapp" && !bot.whatsapp_late_template && (
                <Badge variant="secondary">{t("whatsappNoLateTemplate")}</Badge>
              )}
              {/* Only "down", and only on a live bot. A paused one has no
                  connection by design and already says so on the next line, and
                  an unknown state is not a fault to report. A WhatsApp bot has
                  no socket: its "down" is Meta refusing a send. */}
              {bot.is_active && bot.connection?.state === "down" && (
                <Badge variant="destructive" title={bot.connection.reason ?? undefined}>
                  {bot.platform === "whatsapp" ? t("whatsappSendDown") : t("connectionDown")}
                </Badge>
              )}
              {/* Customers with no account are answered here. Whether a spending
                  limit stands behind it is not worked out per row: the edit
                  dialog's warning says so. */}
              {bot.platform === "whatsapp" && bot.access_policy.answer_unlinked_direct === true && (
                <Badge variant="outline">{t("publicLineBadge")}</Badge>
              )}
              {!bot.is_active && !pausedChip(review?.(bot)) && (
                <Badge variant="secondary">{t("paused")}</Badge>
              )}
            </div>
          );
        },
      },
      {
        key: "answering",
        header: t("columnAnswering"),
        className: cn(NARROW.rest, "@max-md/table:min-w-0 @max-md/table:basis-full", NARROW.label),
        cell: (bot) => (
          <BotAgentCell
            bot={bot}
            className={paused(bot, pausedChip(review?.(bot))) || undefined}
            busy={busy}
            onBind={onBind}
            onUnbind={onUnbind}
            mayPublish={mayPublish}
          />
        ),
      },
      {
        key: "actions",
        header: t("columnActions"),
        align: "right",
        className: cn("w-40 pr-5", NARROW.actions, NARROW.label),
        cell: (bot) => {
          const reviewing = review?.(bot);
          const actions: BotAction[] = [
            ...(bot.platform === "whatsapp" && onCustomers
              ? [
                  {
                    key: "customers",
                    label: t("customersOf", { bot: bot.name }),
                    icon: Users,
                    tour: "channels-customers",
                    onSelect: () => onCustomers(bot),
                  },
                ]
              : []),
            {
              key: "diagnostics",
              label: t("diagnostics.open", { bot: bot.name }),
              icon: Stethoscope,
              tour: "channels-diagnostics",
              onSelect: () => setDiagnosticBot(bot),
            },
            {
              key: "edit",
              label: t("editBot", { bot: bot.name }),
              icon: Pencil,
              onSelect: () => onEdit(bot),
            },
            ...(onMapRoles && bot.platform === "discord"
              ? [
                  {
                    key: "roles",
                    label: t("mapDiscordRoles", { bot: bot.name }),
                    icon: Users,
                    tour: "channels-discord-roles",
                    onSelect: () => onMapRoles(bot),
                  },
                ]
              : []),
            {
              key: "toggle",
              label: bot.is_active
                ? t("pauseBot", { bot: bot.name })
                : t("resumeBot", { bot: bot.name }),
              icon: bot.is_active ? Pause : Play,
              onSelect: () => onToggleActive(bot),
            },
            {
              key: "remove",
              label: t("removeBot", { bot: bot.name }),
              icon: Trash2,
              destructive: true,
              onSelect: () => onDelete(bot),
            },
          ];
          return (
            <div className="flex items-center justify-end gap-1">
              {/* The narrow row keeps only the column's menu, so a row with nothing
                  to review gives up the Review placeholder's width there. */}
              {review && (
                <div className={cn(!reviewing && "@max-md/table:hidden")}>
                  <ReviewSlot>
                    {reviewing && (
                      <FindingActions finding={reviewing.finding} actions={reviewing.actions} />
                    )}
                  </ReviewSlot>
                </div>
              )}
              <TooltipProvider>
                <div
                  className={cn(
                    "flex justify-end gap-1 @max-md/table:hidden",
                    paused(bot, pausedChip(reviewing)),
                  )}
                >
                  {actions.map(({ key, label, icon: Icon, onSelect, tour, destructive }) => (
                    <ActionTooltip key={key} label={label} disabled={busy}>
                      <Button
                        variant={destructive ? "destructive-ghost" : "ghost"}
                        size="icon"
                        disabled={busy}
                        data-tour={tour}
                        aria-label={label}
                        onClick={onSelect}
                      >
                        <Icon className="h-4 w-4" />
                      </Button>
                    </ActionTooltip>
                  ))}
                </div>
              </TooltipProvider>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    disabled={busy}
                    className="hidden @max-md/table:inline-flex"
                    aria-label={tCommon("resourceActions", { name: bot.name })}
                  >
                    <MoreHorizontal className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" data-phone-actions>
                  {actions.map(({ key, label, icon: Icon, onSelect, destructive }) => (
                    <Fragment key={key}>
                      {destructive && <DropdownMenuSeparator />}
                      <DropdownMenuItem
                        onSelect={onSelect}
                        className={destructive ? "text-destructive" : undefined}
                      >
                        <Icon className="h-4 w-4" /> {label}
                      </DropdownMenuItem>
                    </Fragment>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          );
        },
      },
    ],
    [
      busy,
      onEdit,
      onToggleActive,
      onDelete,
      onMapRoles,
      onCustomers,
      onBind,
      onUnbind,
      mayPublish,
      review,
      t,
      tCommon,
    ],
  );

  return (
    <>
      {diagnosticBot && (
        <ChannelDiagnosticsDialog bot={diagnosticBot} onClose={() => setDiagnosticBot(null)} />
      )}
      <DataTable
        // Paged only past one page: the card's header already counts the bots,
        // and a "0-0 of 0 · 1/1" bar under an empty list said nothing.
        clientPagination
        empty={empty}
        fillHeight
        columns={columns}
        phoneRow={(bot) => (
          <PhoneResourceDetails
            name={bot.name}
            avatar={
              <PhoneResourceIcon>
                <ChannelPlatformIcon platform={bot.platform} />
              </PhoneResourceIcon>
            }
            subtitle={bot.is_active ? (PLATFORM_LABEL[bot.platform] ?? bot.platform) : t("paused")}
          >
            <PhoneTableDetails row={bot} columns={columns} />
          </PhoneResourceDetails>
        )}
        rows={rows}
        loading={loading}
        skeletonRows={3}
        stackOnNarrow
        getRowKey={(bot) => bot.id}
        className="rounded-none border-0 bg-transparent"
      />
    </>
  );
}

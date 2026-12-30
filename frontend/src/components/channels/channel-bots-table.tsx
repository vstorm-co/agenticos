"use client";

import { PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { PhoneResourceDetails, PhoneTableDetails } from "@/components/ui/phone-resource-details";

import { useMemo, useState, type ReactNode } from "react";
import { Pause, Pencil, Play, Trash2, Users, Stethoscope } from "lucide-react";

import { BotAgentCell } from "./bot-agent-cell";
import type { PublishAnswer } from "./unbind-slot";
import { ChannelDiagnosticsDialog } from "./channel-diagnostics-dialog";
import { ChannelPlatformIcon } from "@/components/channels/channel-platform-icon";
import { StatusText, DataTable, type Column } from "@/components/ui";
import { cn } from "@/lib/utils";
import type { BotAgent, ChannelBot, ChannelPlatform } from "@/types/channels";
import { useTranslations } from "next-intl";

import { RowActions, type RowAction } from "@/components/ui/row-actions";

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
  zalo: "Zalo",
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

/** Dims a paused bot's row, cell by cell, since the table styles rows itself. */
function paused(bot: ChannelBot): string | false {
  return !bot.is_active && "opacity-60";
}

/**
 * The organization's channel bots, one row each.
 *
 * A table for the reason the vault is one: every question asked here is a
 * comparison across rows - which of these is live, which has nobody answering
 * on it, which is about to shout a cost footer into a busy channel - and cards
 * put those answers in a different place on every row.
 */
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
}: ChannelBotsTableProps) {
  const t = useTranslations("pages.channels");
  const tCommon = useTranslations("common");

  const [diagnosticBot, setDiagnosticBot] = useState<ChannelBot | null>(null);
  const rows = useMemo(() => [...bots], [bots]);

  const columns = useMemo<Column<ChannelBot>[]>(() => {
    const transport = (bot: ChannelBot) =>
      bot.webhook_mode ? t("webhook") : t(bot.platform === "feishu" ? "feishuSocket" : "polling");
    return [
      {
        key: "bot",
        kind: "text",
        value: (bot) => bot.name,
        header: t("columnBot"),
        className: cn("pl-6", NARROW.bot, NARROW.label),
        cell: (bot) => (
          <div className={cn("flex items-center gap-3", paused(bot))}>
            <ChannelPlatformIcon platform={bot.platform} />
            <div className="min-w-0">
              <p className="truncate text-sm font-medium">{bot.name}</p>
              <p className="text-muted-foreground truncate text-xs">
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
        ),
      },
      {
        key: "delivery",
        kind: "choice",
        value: transport,
        header: t("columnDelivery"),
        className: cn(NARROW.rest, NARROW.label),
        cell: (bot) => {
          const missing = missingCredential(bot);
          return (
            <div
              className={cn(
                "flex flex-col items-start gap-1 @max-md/table:flex-row @max-md/table:flex-wrap",
                paused(bot),
              )}
            >
              <span className="text-muted-foreground text-xs">{transport(bot)}</span>
              {missing && <StatusText tone="warning">{t(missing)}</StatusText>}
              {/* A live WhatsApp bot with no template holds any answer that
                  is ready after the customer's 24-hour window (#2076). */}
              {bot.is_active && bot.platform === "whatsapp" && !bot.whatsapp_late_template && (
                <StatusText tone="warning">{t("whatsappNoLateTemplate")}</StatusText>
              )}
              {/* Only "down", and only on a live bot. A paused one has no
                  connection by design and already says so on the next line, and
                  an unknown state is not a fault to report. A WhatsApp bot has
                  no socket: its "down" is Meta refusing a send. */}
              {bot.is_active && bot.connection?.state === "down" && (
                <StatusText tone="destructive" title={bot.connection.reason ?? undefined}>
                  {bot.platform === "whatsapp" ? t("whatsappSendDown") : t("connectionDown")}
                </StatusText>
              )}
              {/* Customers with no account are answered here. Whether a spending
                  limit stands behind it is not worked out per row: the edit
                  dialog's warning says so. */}
              {bot.platform === "whatsapp" && bot.access_policy.answer_unlinked_direct === true && (
                <StatusText>{t("publicLineBadge")}</StatusText>
              )}
              {!bot.is_active && <StatusText>{t("paused")}</StatusText>}
            </div>
          );
        },
      },
      {
        key: "answering",
        kind: "text",
        value: (bot) => bot.agents.map((agent) => agent.name).join(", "),
        // Named, so the column with the bind button stays when no bot has an agent yet.
        missingLabel: t("noAgentBound"),
        header: t("columnAnswering"),
        className: cn(NARROW.rest, "@max-md/table:min-w-0 @max-md/table:basis-full", NARROW.label),
        cell: (bot) => (
          <BotAgentCell
            bot={bot}
            className={paused(bot) || undefined}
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
        className: cn("w-14 pr-6", NARROW.actions, NARROW.label),
        cell: (bot) => {
          const actions: RowAction[] = [
            ...(bot.platform === "whatsapp" && onCustomers
              ? [
                  {
                    key: "customers",
                    label: t("customers"),
                    icon: Users,
                    tour: "channels-customers",
                    onSelect: () => onCustomers(bot),
                  },
                ]
              : []),
            {
              key: "diagnostics",
              label: t("inspect"),
              icon: Stethoscope,
              tour: "channels-diagnostics",
              onSelect: () => setDiagnosticBot(bot),
            },
            {
              key: "edit",
              label: tCommon("edit"),
              icon: Pencil,
              onSelect: () => onEdit(bot),
            },
            ...(onMapRoles && bot.platform === "discord"
              ? [
                  {
                    key: "roles",
                    label: t("discordRoles"),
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
              label: tCommon("remove"),
              icon: Trash2,
              destructive: true,
              onSelect: () => onDelete(bot),
            },
          ];
          return (
            <RowActions
              name={bot.name}
              actions={actions}
              disabled={busy}
              className={paused(bot) || undefined}
            />
          );
        },
      },
    ];
  }, [
    busy,
    onEdit,
    onToggleActive,
    onDelete,
    onMapRoles,
    onCustomers,
    onBind,
    onUnbind,
    mayPublish,
    t,
    tCommon,
  ]);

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
        pageList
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
      />
    </>
  );
}

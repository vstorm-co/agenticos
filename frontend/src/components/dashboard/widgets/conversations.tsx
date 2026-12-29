"use client";

import { ChatIcon as MessageSquare } from "@/components/icons/product-icons";
import { useLocale, useTranslations } from "next-intl";

import { ConversationAgents } from "@/components/agents/conversation-agents";
import { HARNESS_NAME } from "@/components/chat/tool-results/coding-agent";
import { useRecentConversations } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { timeAgo } from "@/lib/utils";
import { CardRows } from "../primitives/card-rows";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** The chats the reader was in last, each a way back into it. */
export function ConversationsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.conversations");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { conversations, isLoading, error, refetch } = useRecentConversations(4);

  return (
    <WidgetFrame title={title} seeAll={seeAll} seeAllLabel={t("all")} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : conversations.length === 0 ? (
        <WidgetEmpty widget="conversations" />
      ) : (
        <CardRows
          next="conversations"
          rows={conversations.map((conversation) => ({
            id: conversation.id,
            mark:
              conversation.agents?.length || conversation.coding_agents?.length ? (
                <ConversationAgents
                  agents={conversation.agents}
                  codingAgents={conversation.coding_agents}
                  showName={false}
                  size="md"
                />
              ) : (
                <span className="bg-muted text-muted-foreground grid size-8 place-items-center rounded-full">
                  <MessageSquare className="size-4" />
                </span>
              ),
            title: conversation.title ?? t("untitled"),
            sub: [
              conversation.agents?.[0]?.name ??
                (conversation.coding_agents?.[0] && HARNESS_NAME[conversation.coding_agents[0]]),
              timeAgo(conversation.updated_at || conversation.created_at, tTime, locale),
            ]
              .filter(Boolean)
              .join(", "),
            href: `${ROUTES.CHAT}?id=${conversation.id}`,
          }))}
        />
      )}
    </WidgetFrame>
  );
}

"use client";

import { useEffect, type ReactNode } from "react";
import { useOnboardingStore } from "@/stores/onboarding-store";
import { useTranslations } from "next-intl";
import { MessageSquare } from "lucide-react";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { PageHeader } from "@/components/dashboard/page-header";
import { ErrorState } from "@/components/states";
import { ResourceUnavailable } from "@/components/states/resource-unavailable";
import { Button } from "@/components/ui";
import { useAgentCard } from "@/hooks/use-agent-card";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { ApiError } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { useAgentSelectionStore } from "@/stores/agent-selection-store";
import { useConversationStore } from "@/stores/conversation-store";

/** Mount the Builder only after the server has authorized configuration access. */
export function AgentAccessPage({
  agentId,
  loading,
  children,
}: {
  agentId: string;
  /** The Builder's own skeleton: most who open an agent get that page next. */
  loading: ReactNode;
  children: ReactNode;
}) {
  const { data: card, isPending, error, refetch } = useAgentCard(agentId);
  const t = useTranslations("pages.agents");
  const common = useTranslations("common");
  const router = useConsoleRouter();
  const phone = usePhoneLayout();
  const select = useAgentSelectionStore((state) => state.select);
  const reset = useConversationStore((state) => state.reset);
  const setChatOnlyAgentPage = useOnboardingStore((state) => state.setChatOnlyAgentPage);
  const chatOnly = card?.can_view_configuration === false;
  useEffect(() => {
    setChatOnlyAgentPage(chatOnly);
    return () => setChatOnlyAgentPage(false);
  }, [chatOnly, setChatOnlyAgentPage]);

  if (error instanceof ApiError && [403, 404].includes(error.status)) {
    return <ResourceUnavailable back={ROUTES.AGENTS} label={common("back")} />;
  }
  if (error && !card)
    return <ErrorState cta={{ label: common("retry"), onClick: () => void refetch() }} />;
  if (isPending || !card) return loading;
  if (card.can_view_configuration) return children;

  function openChat() {
    select(agentId);
    reset();
    router.push(ROUTES.CHAT);
  }

  const action =
    card.kind === "agent" && card.can_run && card.status === "published" ? (
      <Button
        onClick={openChat}
        className="max-md:h-13 max-md:w-full max-md:rounded-full max-md:text-base"
      >
        <MessageSquare className="size-4 max-md:size-5" aria-hidden />
        {t("openChat")}
      </Button>
    ) : null;
  const topics = [...new Set([...card.categories, ...card.tags])].slice(0, 3);

  return (
    <div
      className="mx-auto w-full max-w-3xl max-md:flex max-md:max-w-md max-md:flex-1 max-md:flex-col max-md:px-2 md:space-y-6 md:p-6"
      data-tour="agent-chat-card"
    >
      <div className="max-md:my-auto max-md:py-8 max-md:text-center md:contents">
        <PageHeader
          className="agent-chat-profile"
          title={card.name}
          breadcrumbs={
            phone ? [{ label: t("agents"), href: ROUTES.AGENTS }, { label: card.name }] : undefined
          }
          icon={
            <AgentAvatar
              agentId={card.id}
              slug={card.slug}
              hasAvatar={card.has_avatar}
              colorSlot={card.avatar_color}
              size={phone ? "xl" : "lg"}
              alive={phone}
            />
          }
          description={phone ? null : card.description}
          descriptionMode="summary"
          actions={phone ? undefined : action}
        />
        {phone && card.description && (
          <p className="text-muted-foreground mx-auto mt-3 max-w-xs text-base leading-6 text-pretty [overflow-wrap:anywhere] whitespace-pre-line">
            {card.description}
          </p>
        )}
        {phone && topics.length > 0 && (
          <ul className="text-muted-foreground mt-6 flex flex-wrap justify-center gap-2 text-xs">
            {topics.map((topic) => (
              <li
                key={topic}
                className="bg-muted min-w-0 rounded-full px-3 py-1.5 [overflow-wrap:anywhere]"
              >
                {topic}
              </li>
            ))}
          </ul>
        )}
      </div>
      {phone && action && (
        <div className="from-background via-background sticky bottom-0 -mb-(--safe-bottom) bg-linear-to-t via-80% to-transparent pt-6 pb-[calc(var(--safe-bottom)+0.25rem)]">
          {action}
        </div>
      )}
    </div>
  );
}

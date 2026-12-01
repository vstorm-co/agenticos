"use client";

import { useEffect, type ReactNode } from "react";
import { useOnboardingStore } from "@/stores/onboarding-store";
import { useTranslations } from "next-intl";
import { MessageSquare } from "lucide-react";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { PageHeader } from "@/components/dashboard/page-header";
import { LoadingState, ErrorState } from "@/components/states";
import { ResourceUnavailable } from "@/components/states/resource-unavailable";
import { Button } from "@/components/ui";
import { useAgentCard } from "@/hooks/use-agent-card";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { ApiError } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { useAgentSelectionStore } from "@/stores/agent-selection-store";
import { useConversationStore } from "@/stores/conversation-store";

/** Mount the Builder only after the server has authorized configuration access. */
export function AgentAccessPage({ agentId, children }: { agentId: string; children: ReactNode }) {
  const { data: card, isPending, error, refetch } = useAgentCard(agentId);
  const t = useTranslations("pages.agents");
  const common = useTranslations("common");
  const router = useConsoleRouter();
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
  if (isPending || !card) return <LoadingState variant="pending" />;
  if (card.can_view_configuration) return children;

  function openChat() {
    select(agentId);
    reset();
    router.push(ROUTES.CHAT);
  }

  return (
    <div className="mx-auto w-full max-w-3xl space-y-6 p-4 sm:p-6" data-tour="agent-chat-card">
      <PageHeader
        title={card.name}
        icon={
          <AgentAvatar
            agentId={card.id}
            slug={card.slug}
            hasAvatar={card.has_avatar}
            colorSlot={card.avatar_color}
            size="lg"
          />
        }
        description={card.description}
        descriptionMode="summary"
        actions={
          card.kind === "agent" && card.can_run && card.status === "published" ? (
            <Button onClick={openChat}>
              <MessageSquare className="h-4 w-4" />
              {t("openChat")}
            </Button>
          ) : undefined
        }
      />
    </div>
  );
}

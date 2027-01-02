"use client";

import { Lightbulb, Palette, Wrench, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ChatContainer } from "@/components/chat/chat-container";
import { ChatWelcome } from "@/components/chat/chat-welcome";
import { IconButton } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import { ChatScope } from "@/stores/chat-scope";
import type { AgentDetail } from "@/types/agents";
import type { ArtifactDetail } from "@/types/artifact";

/** What people ask of an app they are looking at. */
const STARTERS = [
  { key: "explain", icon: Lightbulb },
  { key: "restyle", icon: Palette },
  { key: "fix", icon: Wrench },
] as const;

/**
 * The agent that made this app, answering beside it.
 *
 * The console's own chat in a `ChatScope` of its own, so nothing here is the
 * main chat's. Every message carries the app's address, which is how "this
 * chart" means the one on screen; what the agent publishes replaces the page
 * through the ordinary live update. Hidden rather than unmounted when closed:
 * the conversation, and a turn still running in it, stay.
 */
export function AppChat({
  artifact,
  agent,
  open,
  onClose,
}: {
  artifact: Pick<ArtifactDetail, "id" | "title">;
  agent: Pick<AgentDetail, "id" | "slug" | "name" | "has_avatar" | "avatar_color">;
  open: boolean;
  onClose: () => void;
}) {
  const t = useTranslations("artifacts.chat");
  const face = (size: "sm" | "lg") => (
    <AgentAvatar
      agentId={agent.id}
      slug={agent.slug}
      hasAvatar={agent.has_avatar ?? false}
      colorSlot={agent.avatar_color}
      size={size}
    />
  );
  return (
    <aside
      aria-label={t("label", { agent: agent.name })}
      className={cn(
        "bg-background md:bg-panel absolute inset-0 z-10 flex min-h-0 flex-col overflow-hidden md:static md:me-2 md:mb-2 md:w-[26rem] md:shrink-0 md:rounded-2xl",
        !open && "hidden",
      )}
    >
      <header className="flex shrink-0 items-center gap-2 px-4 py-2">
        {face("sm")}
        <h2 className="min-w-0 flex-1 truncate text-sm font-semibold">{agent.name}</h2>
        <IconButton aria-label={t("close")} onClick={onClose}>
          <X />
        </IconButton>
      </header>
      <div className="flex min-h-0 flex-1 flex-col">
        <ChatScope agentId={agent.id}>
          <ChatContainer
            agentFixed
            page={ROUTES.ARTIFACT_DETAIL(artifact.id)}
            emptyState={(onPick) => (
              <ChatWelcome
                compact
                mark={face("lg")}
                title={t("title")}
                lead={t("lead", { agent: agent.name })}
                suggestions={STARTERS.map(({ key, icon }) => ({
                  key,
                  icon,
                  title: t(`${key}.title`),
                  prompt: t(`${key}.prompt`, { app: artifact.title }),
                  description: "",
                }))}
                onPick={onPick}
              />
            )}
          />
        </ChatScope>
      </div>
    </aside>
  );
}

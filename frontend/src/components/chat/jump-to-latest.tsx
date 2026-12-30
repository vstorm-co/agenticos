"use client";

import { ArrowDown } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ROUND_CHROME } from "@/components/ui/control-styles";
import { cn } from "@/lib/utils";
import type { ChatMessage } from "@/types/chat";

/**
 * Back to the newest message, floating over the transcript above the composer.
 *
 * Mounted while the reader is scrolled up. When an agent answers in the
 * meantime, the arrow becomes a pill with its face: something is waiting below.
 */
export function JumpToLatest({
  latest,
  agent,
  onJump,
}: {
  latest: ChatMessage | undefined;
  /** Who writes it, when the reader can see them. */
  agent: { slug: string; hasAvatar?: boolean } | undefined;
  onJump: () => void;
}) {
  const t = useTranslations("chat");
  // The newest message the reader had already been down to when they scrolled up.
  const [seen] = useState(() => (latest?.isStreaming ? null : (latest?.id ?? null)));
  const answer = latest?.role === "assistant" && latest.id !== seen ? latest : null;
  const label = answer ? t(answer.isStreaming ? "answerComing" : "newAnswer") : t("jumpToLatest");
  return (
    <button
      type="button"
      onClick={onJump}
      aria-label={label}
      title={t("jumpToLatest")}
      data-chat-jump-latest
      className={cn(
        ROUND_CHROME,
        "absolute bottom-full left-1/2 mb-2 -translate-x-1/2 [&_svg]:size-4",
        answer ? "h-9 w-auto gap-2 ps-1.5 pe-3 text-sm font-medium" : "size-9",
      )}
    >
      {answer && (
        <>
          <AgentAvatar
            agentId={answer.agentId ?? answer.id}
            slug={agent?.slug ?? ""}
            hasAvatar={agent?.hasAvatar ?? false}
            size="sm"
            className="size-6"
            mood={answer.isStreaming ? "writing" : "done"}
          />
          <span>{label}</span>
        </>
      )}
      <ArrowDown aria-hidden />
    </button>
  );
}

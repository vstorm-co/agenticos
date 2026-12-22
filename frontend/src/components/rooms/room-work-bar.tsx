"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { ArrowRight, MessageSquarePlus, Square } from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { Button, Input } from "@/components/ui";
import type { Agent } from "@/types/agents";

/**
 * Who in the room has the work now and who takes over after them.
 *
 * Its steps are read in the transcript as they happen; this is what anybody in the
 * room can do about them: stop the agent, or tell it something it reads next.
 */
export function RoomWorkBar({
  holder,
  next,
  onStop,
  stopping,
  onAdd,
}: {
  holder: Agent;
  /** Agents asked in the same message that have not answered yet, in order. */
  next: Agent[];
  onStop?: () => void;
  stopping: boolean;
  onAdd?: (text: string) => void;
}) {
  const t = useTranslations("rooms.work");
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState("");
  function add(event: FormEvent) {
    event.preventDefault();
    event.stopPropagation();
    if (!text.trim()) return;
    onAdd?.(text.trim());
    setText("");
    setAdding(false);
  }
  return (
    <section
      aria-label={t("heading")}
      className="bg-card border-border mb-2 space-y-2 rounded-[1.25rem] border px-3 py-2"
    >
      <div className="flex min-h-8 items-center gap-2 text-sm">
        <Face agent={holder} />
        <span className="min-w-0 truncate">{t("works", { name: holder.name })}</span>
        {next.length > 0 && (
          <span className="text-muted-foreground flex min-w-0 items-center gap-1.5 text-xs">
            <ArrowRight className="size-3.5 shrink-0" aria-hidden />
            <span className="sr-only">{t("then")}</span>
            {next.map((agent) => (
              <Face key={agent.id} agent={agent} />
            ))}
            <span className="truncate">{next.map((agent) => agent.name).join(", ")}</span>
          </span>
        )}
        <span className="ms-auto flex shrink-0 items-center gap-1">
          {onAdd && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              aria-expanded={adding}
              onClick={() => setAdding(!adding)}
              className="touch:min-h-11"
            >
              <MessageSquarePlus aria-hidden />
              {/* On a phone the agent's name needs the width. */}
              <span className="max-sm:sr-only">{t("add")}</span>
            </Button>
          )}
          {onStop && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={stopping}
              onClick={onStop}
              className="touch:min-h-11"
            >
              <Square aria-hidden />
              <span className="max-sm:sr-only">{t("stop")}</span>
            </Button>
          )}
        </span>
      </div>
      {adding && (
        <form onSubmit={add} className="flex gap-2">
          <Input
            ref={focusOnce}
            value={text}
            maxLength={4000}
            aria-label={t("addHint", { name: holder.name })}
            placeholder={t("addHint", { name: holder.name })}
            onChange={(event) => setText(event.target.value)}
          />
          <Button type="submit" size="sm" disabled={!text.trim()} className="touch:min-h-11 h-10">
            {t("send")}
          </Button>
        </form>
      )}
    </section>
  );
}

/** Pressing Add is asking to write, so the box that opens is ready for it. */
const focusOnce = (box: HTMLInputElement | null) => box?.focus();

function Face({ agent }: { agent: Agent }) {
  return (
    <AgentAvatar
      agentId={agent.id}
      slug={agent.slug}
      hasAvatar={agent.has_avatar}
      colorSlot={agent.avatar_color}
      size="sm"
      className="size-5 shrink-0 border-0"
    />
  );
}

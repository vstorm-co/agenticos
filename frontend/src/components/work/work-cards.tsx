"use client";

import Link from "next/link";
import { FileText, Square } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { AgentFace } from "@/components/dashboard/agent-face";
import { Button, ResourceCard } from "@/components/ui";
import { PreviewBand } from "@/components/ui/preview-band";
import type { ConversationTask } from "@/hooks/use-conversation-tasks";
import { seedPastel } from "@/lib/avatar-blob";
import { ROUTES } from "@/lib/constants";
import { cn, timeAgo } from "@/lib/utils";

const chatOf = (task: ConversationTask) =>
  `${ROUTES.CHAT}?id=${encodeURIComponent(task.conversation_id)}`;

const COVER =
  "focus-visible:ring-ring absolute inset-0 rounded-[inherit] outline-none focus-visible:ring-2";

/** A task an agent is on now: who, what, and whether it moves or waits for somebody. */
export function WorkingCard({
  task,
  stopping,
  onStop,
}: {
  task: ConversationTask;
  stopping: boolean;
  onStop?: () => void;
}) {
  const t = useTranslations("chat.backgroundTasks");
  const tt = useTranslations("time");
  const locale = useLocale();
  const waits = task.status === "awaiting_approval" || task.status === "awaiting_answer";
  return (
    <article className="bg-card hover:border-foreground/25 relative flex min-w-0 items-start gap-3 rounded-2xl border p-4 transition-colors">
      <Link href={chatOf(task)} aria-label={task.title} className={COVER} />
      <AgentFace agentId={task.agent_id} className="size-9 shrink-0" />
      <div className="pointer-events-none min-w-0 flex-1 space-y-1">
        <h3 className="line-clamp-2 text-sm font-medium wrap-anywhere">{task.title}</h3>
        <p className="text-muted-foreground flex items-center gap-2 text-xs">
          <span
            aria-hidden
            className={cn(
              "size-2 shrink-0 rounded-full",
              waits ? "bg-warning" : "bg-success motion-safe:animate-pulse",
            )}
          />
          <span className="truncate">
            {t(`status.${task.status}`)} · {timeAgo(task.created_at, tt, locale)}
          </span>
        </p>
      </div>
      {onStop && (
        <Button
          variant="ghost"
          size="icon"
          className="relative -my-1 -me-1 size-9 shrink-0 max-md:size-11"
          aria-label={t("stop", { title: task.title })}
          title={t("stop", { title: task.title })}
          disabled={stopping}
          onClick={onStop}
        >
          <Square className="size-4" aria-hidden />
        </Button>
      )}
    </article>
  );
}

/** What an agent came back with, its first lines on a sheet of paper. */
export function FinishedCard({ task }: { task: ConversationTask }) {
  const t = useTranslations("chat.backgroundTasks");
  const tt = useTranslations("time");
  const locale = useLocale();
  return (
    <ResourceCard className="min-h-0">
      <Link href={chatOf(task)} aria-label={task.title} className={COVER} />
      <PreviewBand tint={seedPastel(task.agent_id)}>
        <Sheet text={task.outcome} />
      </PreviewBand>
      <h3 className="pointer-events-none line-clamp-2 text-sm font-semibold wrap-anywhere">
        {task.title}
      </h3>
      <p className="text-muted-foreground pointer-events-none mt-auto flex items-center gap-2 pt-4 text-xs">
        <AgentFace agentId={task.agent_id} className="size-5 shrink-0" />
        <span className="truncate">
          {task.status === "completed" ? "" : `${t(`status.${task.status}`)} · `}
          {timeAgo(task.created_at, tt, locale)}
        </span>
      </p>
    </ResourceCard>
  );
}

function Sheet({ text }: { text: string | null }) {
  return (
    <span className="bg-card ring-foreground/6 text-foreground absolute inset-x-8 top-5 bottom-0 overflow-hidden rounded-t-xl px-4 py-3 ring-1">
      {text ? (
        <span className="line-clamp-5 text-xs leading-relaxed wrap-anywhere">
          {plainText(text)}
        </span>
      ) : (
        <FileText className="text-muted-foreground mx-auto mt-3 size-7" />
      )}
    </span>
  );
}

/** Markdown's marks read as noise at this size; the words are what the sheet shows. */
export function plainText(markdown: string): string {
  return markdown
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/^\s*(?:#{1,6}|[-*+]|>)\s+/gm, "")
    .replace(/[*_`|]+/g, " ")
    .replace(/[ \t]+/g, " ")
    .trim();
}

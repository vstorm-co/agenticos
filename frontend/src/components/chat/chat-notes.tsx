"use client";

import { useMemo, type ReactNode } from "react";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { AppIcon } from "@/components/icons/product-icons";
import { extractSources, sourceDocuments, sourceKey, type SourceItem } from "@/lib/chat-sources";
import { useSourcesPanelStore } from "@/stores/sources-panel-store";
import type { Agent } from "@/types/agents";
import type { ChatMessage } from "@/types";
import { latestApps } from "./chat-apps";
import { useRequiredChatWorkspace } from "./chat-workspace-context";
import { SourceMark } from "./source-mark";

/** The most rows one list shows; the sources panel holds the rest. */
const ROWS = 6;

/** Finished answers never change, and reading their tool results again on every token is not free. */
const read = new WeakMap<ChatMessage, SourceItem[]>();

function sourcesOf(message: ChatMessage, t: ReturnType<typeof useTranslations<"chat">>) {
  const known = read.get(message);
  if (known) return known;
  const found = extractSources(message, t);
  if (!message.isStreaming) read.set(message, found);
  return found;
}

/**
 * What a conversation has to show for itself, beside it: who answers and what it
 * has cost, the files it read and what it made.
 *
 * Only where there is room to spare and something to list - it steps aside for
 * whatever panel the reader opens, and an empty one is never drawn.
 */
export function ChatNotes({
  messages,
  agent,
  cost,
}: {
  messages: readonly ChatMessage[];
  agent: Agent | undefined;
  /** What the conversation has used so far, already in words. */
  cost: ReactNode;
}) {
  const t = useTranslations("chat");
  const workspace = useRequiredChatWorkspace();
  const sourcesOpen = useSourcesPanelStore((state) => state.isOpen);
  const openSources = useSourcesPanelStore((state) => state.open);
  const sources = useMemo(
    () =>
      messages.flatMap((message) =>
        message.role === "assistant" && !message.isStreaming ? sourcesOf(message, t) : [],
      ),
    [messages, t],
  );
  const documents = sourceDocuments(sources);
  const made = latestApps(workspace.apps).filter((app) => app.published !== null);
  if (workspace.activePanel !== null || sourcesOpen) return null;
  if (documents.length + made.length === 0) return null;
  return (
    <aside
      aria-label={t("notes.label")}
      data-chat-notes
      className="hidden w-60 shrink-0 flex-col gap-6 self-stretch overflow-y-auto border-s px-4 py-5 text-sm xl:flex"
    >
      {agent && (
        <header className="flex items-center gap-3">
          <AgentAvatar
            agentId={agent.id}
            slug={agent.slug}
            hasAvatar={agent.has_avatar ?? false}
            colorSlot={agent.avatar_color}
            size="md"
          />
          <div className="min-w-0">
            <p className="truncate font-semibold">{agent.name}</p>
            <p className="text-muted-foreground truncate text-xs">{agent.published_model?.label}</p>
            <p className="text-muted-foreground truncate text-xs tabular-nums">{cost}</p>
          </div>
        </header>
      )}
      {documents.length > 0 && (
        <Rows title={t("notes.read")}>
          {documents.slice(0, ROWS).map((doc) => (
            <Row
              key={doc.key}
              name={doc.title}
              mark={<SourceMark type={doc.type} title={doc.title} url={doc.url} />}
              onOpen={() => openSources(sources.filter((source) => sourceKey(source) === doc.key))}
            />
          ))}
          {documents.length > ROWS && (
            <li>
              <button
                type="button"
                className="text-muted-foreground hover:text-foreground px-2 py-1 text-xs"
                onClick={() => openSources(sources)}
              >
                {t("notes.all", { count: documents.length })}
              </button>
            </li>
          )}
        </Rows>
      )}
      {made.length > 0 && (
        <Rows title={t("notes.made")}>
          {made.slice(0, ROWS).map((app) => (
            <Row
              key={app.id}
              name={app.published?.title ?? ""}
              mark={<AppIcon aria-hidden className="text-muted-foreground size-4 shrink-0" />}
              onOpen={(from) => workspace.showApp(app.id, from)}
            />
          ))}
        </Rows>
      )}
    </aside>
  );
}

function Rows({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h2 className="text-muted-foreground pb-1 text-xs font-medium">{title}</h2>
      <ul className="-mx-2">{children}</ul>
    </section>
  );
}

function Row({
  name,
  mark,
  onOpen,
}: {
  name: string;
  mark: ReactNode;
  onOpen: (from: HTMLElement) => void;
}) {
  return (
    <li>
      <button
        type="button"
        title={name}
        onClick={(event) => onOpen(event.currentTarget)}
        className="hover:bg-accent focus-visible:ring-ring flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-start outline-none focus-visible:ring-2"
      >
        {mark}
        <span className="min-w-0 flex-1 truncate">{name}</span>
      </button>
    </li>
  );
}

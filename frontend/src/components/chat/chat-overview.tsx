"use client";

import { useMemo, type ReactNode } from "react";
import { Globe, Monitor, Shapes } from "lucide-react";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ModelIcon } from "@/components/icons/model-icon";
import { extractSources, sourceDocuments, sourceKey, type SourceItem } from "@/lib/chat-sources";
import { hostOf } from "@/lib/link-brands";
import { useSourcesPanelStore } from "@/stores/sources-panel-store";
import type { Agent } from "@/types/agents";
import type { ChatMessage } from "@/types";
import { PanelRow, PanelRows, PanelSection } from "./chat-panel-parts";
import { useRequiredChatWorkspace } from "./chat-workspace-context";
import { SourceMark } from "./source-mark";

/** The most sources listed here; their own panel holds the rest. */
const ROWS = 4;

/** Finished answers never change, and reading their tool results again on every token is not free. */
const read = new WeakMap<ChatMessage, SourceItem[]>();

function sourcesOf(message: ChatMessage, t: ReturnType<typeof useTranslations<"chat">>) {
  const known = read.get(message);
  if (known) return known;
  const found = extractSources(message, t);
  read.set(message, found);
  return found;
}

/**
 * The top of the panel beside a chat: who answers and what it has cost, the browser
 * and computer it works in, and what it read. The files follow it.
 */
export function ChatOverview({
  messages,
  agents = [],
  agentId,
  cost,
  children,
}: {
  messages: readonly ChatMessage[];
  agents?: readonly Agent[];
  /** Who answers here, unless somebody asked about another agent of this chat. */
  agentId?: string | null;
  /** What the conversation has used so far, already in words. */
  cost?: ReactNode;
  /** What a room keeps, in place of one agent. */
  children?: ReactNode;
}) {
  const t = useTranslations("chat");
  const workspace = useRequiredChatWorkspace();
  const shown = workspace.shownAgent ?? agentId;
  const agent = agents.find((candidate) => candidate.id === shown);
  const openSources = useSourcesPanelStore((state) => state.open);
  const sources = useMemo(
    () =>
      messages.flatMap((message) =>
        message.role === "assistant" && !message.isStreaming ? sourcesOf(message, t) : [],
      ),
    [messages, t],
  );
  const documents = sourceDocuments(sources);
  const screens = [
    workspace.selection !== null && { panel: "visuals" as const, Icon: Shapes },
    (workspace.browserId !== null || workspace.environmentPanels.includes("browser")) && {
      panel: "browser" as const,
      Icon: Globe,
    },
    workspace.environmentPanels.includes("desktop") && {
      panel: "desktop" as const,
      Icon: Monitor,
    },
  ].filter((screen) => screen !== false);
  return (
    <>
      {agent && (
        <div className="flex flex-col items-center px-4 pb-2 text-center">
          <AgentAvatar
            agentId={agent.id}
            slug={agent.slug}
            hasAvatar={agent.has_avatar ?? false}
            colorSlot={agent.avatar_color}
            size="lg"
            className="size-24"
          />
          <h2 className="mt-3 max-w-full truncate text-lg font-semibold">{agent.name}</h2>
          {agent.published_model && (
            <p className="mt-1 flex max-w-full items-center gap-1.5 text-sm">
              <ModelIcon
                model={agent.published_model.model}
                provider={agent.published_model.provider}
                className="size-5"
              />
              <span className="truncate">{agent.published_model.label}</span>
            </p>
          )}
          <p className="text-muted-foreground mt-0.5 text-xs tabular-nums empty:hidden">{cost}</p>
        </div>
      )}
      {children}
      {screens.length > 0 && (
        <PanelRows>
          {screens.map(({ panel, Icon }) => (
            <PanelRow
              key={panel}
              mark={<Icon aria-hidden />}
              name={t(`workspace.${panel}`)}
              onOpen={() => workspace.openPanel(panel)}
            />
          ))}
        </PanelRows>
      )}
      {documents.length > 0 && (
        <PanelSection title={t("sourcesHeading")}>
          <PanelRows>
            {documents.slice(0, ROWS).map((doc) => (
              <PanelRow
                key={doc.key}
                name={doc.title}
                note={doc.url ? hostOf(doc.url) : undefined}
                mark={<SourceMark type={doc.type} title={doc.title} url={doc.url} />}
                onOpen={() =>
                  openSources(sources.filter((source) => sourceKey(source) === doc.key))
                }
              />
            ))}
            {documents.length > ROWS && (
              <li>
                <button
                  type="button"
                  className="text-muted-foreground hover:bg-foreground/5 hover:text-foreground focus-visible:ring-ring min-h-10 w-full rounded-xl px-3 text-start text-xs font-medium outline-none focus-visible:ring-2"
                  onClick={() => openSources(sources)}
                >
                  {t("notes.all", { count: documents.length })}
                </button>
              </li>
            )}
          </PanelRows>
        </PanelSection>
      )}
    </>
  );
}

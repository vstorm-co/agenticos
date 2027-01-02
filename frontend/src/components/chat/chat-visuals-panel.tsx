"use client";

import { Shapes } from "lucide-react";
import { useTranslations } from "next-intl";

import { ChatWorkspaceFrame } from "./chat-workspace-frame";
import { useRequiredChatWorkspace } from "./chat-workspace-context";
import type { ChatVisual } from "./chat-visuals";

/** Drawings as small pictures of themselves; pressing one opens it. */
export function VisualCards({ visuals }: { visuals: readonly ChatVisual[] }) {
  const { showVisual } = useRequiredChatWorkspace();
  return (
    <ul className="grid grid-cols-2 gap-2">
      {visuals.map((visual) => (
        <li key={visual.id} className="min-w-0">
          <button
            type="button"
            title={visual.title}
            onClick={() => showVisual(visual.id)}
            className="bg-muted/50 hover:bg-muted focus-visible:ring-ring w-full overflow-hidden rounded-2xl p-1 text-start transition-colors outline-none focus-visible:ring-2"
          >
            <span className="bg-background text-muted-foreground grid aspect-[4/3] w-full place-items-center overflow-hidden rounded-xl">
              {visual.kind === "svg" ? (
                // A data URI runs no script and has nothing for `next/image` to optimise.
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(visual.content)}`}
                  alt=""
                  className="size-full object-contain"
                />
              ) : (
                <Shapes className="size-6" aria-hidden />
              )}
            </span>
            <span className="block truncate px-2 py-1.5 text-sm font-medium">{visual.title}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Every drawing of the conversation, until one of them is opened in its place. */
export function ChatVisualsPanel({ contained }: { contained: boolean }) {
  const t = useTranslations("chat.workspace");
  const { activePanel, selection, visuals } = useRequiredChatWorkspace();
  if (activePanel !== "visuals" || selection !== null) return null;
  return (
    <ChatWorkspaceFrame panel="visuals" contained={contained} title={t("visuals")} narrow>
      <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto overscroll-contain px-4 pt-2 pb-6">
        <VisualCards visuals={visuals} />
      </div>
    </ChatWorkspaceFrame>
  );
}

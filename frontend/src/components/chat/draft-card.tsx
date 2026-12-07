"use client";

import { useEffect, useId, useState, type KeyboardEvent } from "react";
import { useTranslations } from "next-intl";
import { ArrowUpRight, FilePenLine, PanelRightOpen } from "lucide-react";

import { useChatVariant } from "@/hooks/use-chat-variant";
import { cn } from "@/lib/utils";
import { BESIDE_THE_CHAT, useDocumentPanelStore } from "@/stores/document-panel-store";
import { draftsOf, type DraftCard } from "@/lib/drafts";
import type { ToolCall } from "@/types";
import { DraftSegment } from "./draft-segment";

/**
 * A draft the agent wrote: parts to copy, versions as tabs. Text is shown as
 * typed; a markdown part can be previewed, raw HTML is never interpreted.
 */
export function DraftCardView({ card, onOpen }: { card: DraftCard; onOpen?: () => void }) {
  const t = useTranslations("chat.drafts");
  const [open, setOpen] = useState(0);
  const id = useId();
  const selected = Math.min(open, card.versions.length - 1);
  const version = card.versions[selected]!;
  const tabbed = card.versions.length > 1;
  // Arrow keys move between the tabs, wrapping, and select the one they reach.
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (step === 0) return;
    event.preventDefault();
    const next = (selected + step + card.versions.length) % card.versions.length;
    setOpen(next);
    document.getElementById(`${id}-tab-${next}`)?.focus();
  };
  return (
    <div className="bg-card border-border my-3 w-full min-w-0 overflow-hidden rounded-2xl border">
      <div className="bg-muted/25 flex items-center gap-3 px-4 py-3">
        <span className="bg-muted text-muted-foreground grid size-9 shrink-0 place-items-center rounded-lg">
          <FilePenLine className="size-4" aria-hidden />
        </span>
        <span className="min-w-0 flex-1 text-sm leading-5 font-medium wrap-anywhere">
          {card.title}
        </span>
        <span
          title={card.kind}
          className="text-muted-foreground bg-muted max-w-[35%] min-w-0 truncate rounded-md px-2 py-1 text-xs"
        >
          {card.kind}
        </span>
        {onOpen && (
          <button
            type="button"
            onClick={onOpen}
            aria-label={t("openBeside")}
            title={t("openBeside")}
            className="text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-ring flex size-8 shrink-0 items-center justify-center rounded-lg focus-visible:ring-2 focus-visible:outline-none"
          >
            <PanelRightOpen className="size-4" aria-hidden />
          </button>
        )}
      </div>
      {tabbed && (
        <div role="tablist" aria-label={t("versions")} className="flex flex-wrap gap-1 px-3.5 pb-2">
          {card.versions.map((one, index) => (
            <button
              key={index}
              type="button"
              role="tab"
              onKeyDown={onKeyDown}
              id={`${id}-tab-${index}`}
              aria-selected={index === selected}
              aria-controls={`${id}-panel`}
              tabIndex={index === selected ? 0 : -1}
              onClick={() => setOpen(index)}
              className={cn(
                "pressable-control focus-visible:ring-ring min-h-8 rounded-lg px-2.5 py-1 text-xs transition-colors focus-visible:ring-2 focus-visible:outline-none",
                index === selected
                  ? "bg-muted text-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {one.label ?? index + 1}
            </button>
          ))}
        </div>
      )}
      <div
        key={selected}
        className={tabbed ? "tab-panel" : undefined}
        data-state={tabbed ? "active" : undefined}
        id={`${id}-panel`}
        role={tabbed ? "tabpanel" : undefined}
        aria-labelledby={tabbed ? `${id}-tab-${selected}` : undefined}
      >
        {version.fields.map((field, index) => (
          <DraftSegment
            key={`${selected}:${index}`}
            field={field}
            named={version.fields.length > 1}
          />
        ))}
      </div>
    </div>
  );
}

/**
 * The drafts the turn's calls wrote, one each, drawn the way the layout being
 * tried draws a document: a card that opens beside the chat, a peek of its
 * first lines, or a chip for a draft already open beside the chat.
 */
export function TurnDrafts({ calls }: { calls: ToolCall[] }) {
  const variant = useChatVariant();
  const open = useDocumentPanelStore((state) => state.open);
  const cards = draftsOf(calls);
  if (cards.length === 0) return null;
  return (
    <>
      {cards.map((card) =>
        variant === "cards" ? (
          <DraftPeek key={card.id} card={card} onOpen={() => open({ kind: "draft", card })} />
        ) : variant === "document" ? (
          <DraftChip key={card.id} card={card} />
        ) : (
          <DraftCardView
            key={card.id}
            card={card}
            onOpen={variant === "inline" ? () => open({ kind: "draft", card }) : undefined}
          />
        ),
      )}
    </>
  );
}

function firstLines(card: DraftCard): string {
  // The longest field is the body - not the address or the subject above it.
  const body = card.versions[0]!.fields.reduce((longest, field) =>
    field.text.length > longest.text.length ? field : longest,
  );
  const text =
    body.format === "markdown"
      ? body.text
          .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
          .replace(/^\s{0,3}(#{1,6}|[-*+]|\d+\.|>)\s+/gm, "")
          .replace(/(\*\*|__|`)/g, "")
      : body.text;
  return text.replace(/\s+/g, " ").trim().slice(0, 260);
}

/** A draft as a stack of pages with its first lines showing, to open beside the chat. */
function DraftPeek({ card, onOpen }: { card: DraftCard; onOpen: () => void }) {
  const t = useTranslations("chat.drafts");
  return (
    <div className="relative my-4 h-[9.5rem] max-w-md">
      <span
        aria-hidden
        className="bg-card border-border absolute inset-x-4 top-0 -right-2 h-32 rotate-[1.4deg] rounded-xl border"
      />
      <span
        aria-hidden
        className="bg-card border-border absolute inset-x-2 top-1 right-0 h-32 -rotate-1 rounded-xl border"
      />
      <button
        type="button"
        onClick={onOpen}
        className="bg-card border-border hover:border-foreground/30 shadow-card absolute inset-x-0 top-2.5 right-2 flex h-[8.5rem] flex-col gap-1.5 rounded-xl border p-3.5 text-left transition-colors"
      >
        <span className="flex w-full items-center gap-2">
          <FilePenLine className="text-muted-foreground size-4 shrink-0" aria-hidden />
          <span className="min-w-0 flex-1 truncate text-sm font-semibold">{card.title}</span>
          <span className="text-muted-foreground shrink-0 text-xs">
            {t("versionCount", { count: card.versions.length })}
          </span>
        </span>
        <span className="text-foreground/80 line-clamp-4 text-[13px] leading-5">
          {firstLines(card)}
        </span>
      </button>
    </div>
  );
}

/** A draft that opened beside the chat, named in the conversation. */
function DraftChip({ card }: { card: DraftCard }) {
  const t = useTranslations("chat.drafts");
  const open = useDocumentPanelStore((state) => state.open);
  const keep = useDocumentPanelStore((state) => state.keep);
  const showing = useDocumentPanelStore(
    (state) => state.doc?.kind === "draft" && state.doc.card.id === card.id,
  );
  useEffect(() => {
    if (!window.matchMedia(BESIDE_THE_CHAT).matches) return;
    keep({ kind: "draft", card });
    // Once, as the turn draws: the panel gathers the conversation's documents as
    // tabs, and the answer the reader is on stays in front.
  }, []);
  return (
    <button
      type="button"
      onClick={() => open({ kind: "draft", card })}
      className={cn(
        "bg-card hover:border-foreground/30 my-3 flex w-full max-w-md items-center gap-3 rounded-xl border p-3 text-left transition-colors",
        showing ? "border-foreground/40" : "border-border",
      )}
    >
      <span className="bg-muted border-border grid h-10 w-8 shrink-0 place-items-center rounded border">
        <FilePenLine className="text-muted-foreground size-4" aria-hidden />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium">{card.title}</span>
        <span className="text-muted-foreground block text-xs">
          {card.kind} · {t("versionCount", { count: card.versions.length })}
        </span>
      </span>
      <ArrowUpRight className="text-muted-foreground size-4 shrink-0" aria-hidden />
    </button>
  );
}

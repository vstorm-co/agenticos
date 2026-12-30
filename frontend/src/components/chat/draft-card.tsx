"use client";

import { useId, useState, type KeyboardEvent } from "react";
import { correctionKey, useDraftCorrectionsStore } from "@/stores/draft-corrections-store";
import { useTranslations } from "next-intl";
import { Check, Copy, FilePenLine, Languages, ListOrdered, Mail } from "lucide-react";

import { CopyButton } from "@/components/chat/copy-button";
import { Button } from "@/components/ui";
import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";
import { cn } from "@/lib/utils";
import { correctDraft } from "@/lib/draft-corrections-api";
import { draftsOf, versionAsText, type DraftCard, type DraftField } from "@/lib/drafts";
import type { ToolCall } from "@/types";
import { DraftSegment } from "./draft-segment";

type Shape = "mail" | "translation" | "options" | "text";

/** Short single-line parts a message is addressed and titled by. */
const HEADER = /^(to|cc|bcc|from|subject|do|od|temat|dw|до|от|тема|копие|скрито копие)$/i;

function isHeader(field: DraftField): boolean {
  return (
    field.format === "text" &&
    field.name !== null &&
    HEADER.test(field.name.trim()) &&
    !field.text.includes("\n")
  );
}

/** What a draft is, from what it holds: a message with its header, a text beside
 * its translation, several options to choose from, or one text. */
function shapeOf(card: DraftCard): Shape {
  const kind = card.kind.toLowerCase();
  const first = card.versions[0]!;
  if (/mail|wiadomo|мейл|писмо/.test(kind) || first.fields.some(isHeader)) return "mail";
  if (/translat|tłumacz|übersetz|traduc|превод/.test(kind) && first.fields.length === 2)
    return "translation";
  if (card.versions.length > 1) return "options";
  return "text";
}

const SHAPE_ICON = {
  mail: Mail,
  translation: Languages,
  options: ListOrdered,
  text: FilePenLine,
} as const;

/**
 * A draft the agent wrote, as a sheet: what it is and its title over the draft
 * itself, versions as tabs, and Copy all at its foot. A message shows who it goes
 * to and its subject as a header, and a translation sits beside its original.
 * Text is shown as typed, a markdown part as it will read (its source a click
 * away), and raw HTML is never interpreted.
 */
export function DraftCardView({
  card,
  conversationId,
}: {
  card: DraftCard;
  /** The person's own conversation, where they may rewrite a part; absent where they may not. */
  conversationId?: string;
}) {
  const t = useTranslations("chat.drafts");
  const [open, setOpen] = useState(0);
  // The person's own versions, by version and part, shown and copied in place of the agent's.
  const edited = useDraftCorrectionsStore((state) => state.texts);
  const correct = useDraftCorrectionsStore((state) => state.correct);
  const { copy, copied } = useCopyToClipboard();
  const id = useId();
  const shape = shapeOf(card);
  const Icon = SHAPE_ICON[shape];
  const selected = Math.min(open, card.versions.length - 1);
  const tabbed = card.versions.length > 1;
  const conversation = conversationId ?? "";
  // Arrow keys move between the tabs, wrapping, and select the one they reach.
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (step === 0) return;
    event.preventDefault();
    const next = (selected + step + card.versions.length) % card.versions.length;
    setOpen(next);
    document.getElementById(`${id}-tab-${next}`)?.focus();
  };
  const shown = card.versions[selected]!.fields.map((field, index) => {
    const mine = edited[correctionKey(conversation, card.id, selected, index)];
    return mine === undefined ? field : { ...field, text: mine };
  });
  const headers = shape === "mail" ? shown.filter(isHeader) : [];
  const parts = shown
    .map((field, index) => ({ field, index }))
    .filter(({ field }) => !headers.includes(field));
  const segment = (field: DraftField, index: number, named: boolean) => (
    <DraftSegment
      key={correctionKey(conversation, card.id, selected, index)}
      field={field}
      named={named}
      onCorrect={
        conversationId === undefined
          ? undefined
          : async (text) => {
              const { lesson_queued } = await correctDraft(conversationId, card.id, {
                version: selected,
                field: index,
                text,
              });
              correct(correctionKey(conversationId, card.id, selected, index), text);
              return lesson_queued;
            }
      }
    />
  );

  return (
    <div className="border-border/70 bg-card my-3 w-full min-w-0 overflow-hidden rounded-xl border shadow-xs">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 pt-3 pb-2">
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <span className="bg-muted text-muted-foreground grid size-6 shrink-0 place-items-center rounded-md">
            <Icon className="size-3.5" aria-hidden />
          </span>
          <span className="min-w-0 text-[15px] leading-6 font-semibold wrap-anywhere">
            {card.title}
          </span>
          <span
            title={card.kind}
            className="text-muted-foreground max-w-[40%] min-w-0 shrink-0 truncate text-xs"
          >
            {card.kind}
          </span>
        </div>
        {tabbed && (
          <div
            role="tablist"
            aria-label={t("versions")}
            className="flex max-w-full flex-wrap gap-1"
          >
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
                  "focus-visible:ring-ring touch:min-h-9 h-7 rounded-full border px-2.5 text-xs transition-colors focus-visible:ring-2 focus-visible:outline-none",
                  index === selected
                    ? "border-foreground bg-foreground text-background"
                    : "border-border text-muted-foreground hover:text-foreground",
                )}
              >
                {one.label ?? index + 1}
              </button>
            ))}
          </div>
        )}
      </div>
      <div
        key={selected}
        className={cn("text-[15px] [&_p]:leading-7", tabbed && "tab-panel")}
        data-state={tabbed ? "active" : undefined}
        id={`${id}-panel`}
        role={tabbed ? "tabpanel" : undefined}
        aria-labelledby={tabbed ? `${id}-tab-${selected}` : undefined}
      >
        {headers.length > 0 && (
          <dl className="border-border/60 mx-4 mb-2 divide-y border-y text-sm">
            {headers.map((field) => (
              <div key={field.name} className="flex items-center gap-3 py-1">
                <dt className="text-muted-foreground w-16 shrink-0">{field.name}</dt>
                <dd className="min-w-0 flex-1 truncate">{field.text}</dd>
                <CopyButton text={field.text} className="opacity-100" />
              </div>
            ))}
          </dl>
        )}
        {shape === "translation" ? (
          <div className="grid sm:grid-cols-2 sm:divide-x [&_[data-draft-segment]]:border-t-0">
            {parts.map(({ field, index }) => (
              <div key={index} className="min-w-0">
                {segment(field, index, true)}
              </div>
            ))}
          </div>
        ) : (
          parts.map(({ field, index }) => segment(field, index, parts.length > 1))
        )}
      </div>
      <div className="border-border/60 bg-muted/30 flex items-center justify-end gap-2 border-t px-3 py-1.5">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() =>
            void copy(versionAsText({ ...card.versions[selected]!, fields: shown }, false))
          }
        >
          {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
          {t("copyAll")}
        </Button>
      </div>
    </div>
  );
}

/** The drafts the turn's calls wrote, one card each. */
export function TurnDrafts({
  calls,
  conversationId,
}: {
  calls: ToolCall[];
  conversationId?: string;
}) {
  const cards = draftsOf(calls);
  if (cards.length === 0) return null;
  return (
    <>
      {cards.map((card) => (
        <DraftCardView key={card.id} card={card} conversationId={conversationId} />
      ))}
    </>
  );
}

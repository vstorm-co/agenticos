"use client";

import { useId, useState, type KeyboardEvent } from "react";
import { correctionKey, useDraftCorrectionsStore } from "@/stores/draft-corrections-store";
import { useTranslations } from "next-intl";
import { FilePenLine } from "lucide-react";

import { cn } from "@/lib/utils";
import { correctDraft } from "@/lib/draft-corrections-api";
import { draftsOf, type DraftCard } from "@/lib/drafts";
import type { ToolCall } from "@/types";
import { useReviewVariant } from "@/hooks/use-review-variant";
import { DraftLookView, draftLook } from "./draft-looks";
import { DraftSegment } from "./draft-segment";

/**
 * A draft the agent wrote: parts to copy, versions as tabs. Text is shown as
 * typed, a markdown part as it will read (its source a click away), and raw
 * HTML is never interpreted.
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
  const id = useId();
  // Design review only: `?variant=sheet|inline|stack` draws the card another way.
  const look = draftLook(useReviewVariant());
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
  const onCorrectAt =
    conversationId === undefined
      ? () => undefined
      : (at: number, index: number) => async (text: string) => {
          const { lesson_queued } = await correctDraft(conversationId, card.id, {
            version: at,
            field: index,
            text,
          });
          correct(correctionKey(conversationId ?? "", card.id, at, index), text);
          return lesson_queued;
        };
  if (look !== null)
    return (
      <DraftLookView
        card={card}
        look={look}
        segment={(at, field, index, named) => {
          const key = correctionKey(conversationId ?? "", card.id, at, index);
          const mine = edited[key];
          return (
            <DraftSegment
              key={key}
              field={mine === undefined ? field : { ...field, text: mine }}
              named={named}
              onCorrect={onCorrectAt(at, index)}
            />
          );
        }}
      />
    );
  return (
    <div className="border-border/70 my-3 w-full min-w-0 overflow-hidden rounded-xl border">
      {/* One quiet line for what it is, so the draft itself is what the eye lands on. */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-4 pt-3 pb-1">
        <div className="flex min-w-0 flex-1 items-baseline gap-2">
          <FilePenLine
            className="text-muted-foreground size-3.5 shrink-0 translate-y-0.5"
            aria-hidden
          />
          <span className="min-w-0 text-[13px] leading-5 font-medium wrap-anywhere">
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
            className="bg-muted/60 flex max-w-full flex-wrap gap-0.5 rounded-lg p-0.5"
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
                  "focus-visible:ring-ring touch:min-h-9 min-h-6 rounded-md px-2 text-xs transition-colors focus-visible:ring-2 focus-visible:outline-none",
                  index === selected
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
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
        className={tabbed ? "tab-panel" : undefined}
        data-state={tabbed ? "active" : undefined}
        id={`${id}-panel`}
        role={tabbed ? "tabpanel" : undefined}
        aria-labelledby={tabbed ? `${id}-tab-${selected}` : undefined}
      >
        {version.fields.map((field, index) => {
          const key = correctionKey(conversationId ?? "", card.id, selected, index);
          const mine = edited[key];
          return (
            <DraftSegment
              key={key}
              field={mine === undefined ? field : { ...field, text: mine }}
              named={version.fields.length > 1}
              onCorrect={
                conversationId === undefined
                  ? undefined
                  : async (text) => {
                      const { lesson_queued } = await correctDraft(conversationId, card.id, {
                        version: selected,
                        field: index,
                        text,
                      });
                      correct(key, text);
                      return lesson_queued;
                    }
              }
            />
          );
        })}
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

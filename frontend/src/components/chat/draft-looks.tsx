"use client";

import type { ReactNode } from "react";
import { useState } from "react";
import { useTranslations } from "next-intl";
import {
  Check,
  Copy,
  FilePenLine,
  Languages,
  ListOrdered,
  Mail,
  MessageSquareText,
} from "lucide-react";

import { Button } from "@/components/ui";
import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";
import { cn } from "@/lib/utils";
import { versionAsText, type DraftCard, type DraftField } from "@/lib/drafts";

/** The design looks under review for a draft (`?variant=`); `current` is today's card. */
export type DraftLook = "sheet" | "inline" | "stack";

export function draftLook(variant: string | null): DraftLook | null {
  return variant === "sheet" || variant === "inline" || variant === "stack" ? variant : null;
}

type Shape = "mail" | "translation" | "options" | "text";

/** What a draft is, from what it holds: a message with its header, a text beside
 * its translation, several options to choose from, or one text. */
function shapeOf(card: DraftCard): Shape {
  const kind = card.kind.toLowerCase();
  const first = card.versions[0]!;
  if (/mail|e-mail|wiadomo/.test(kind) || first.fields.some((field) => isHeader(field)))
    return "mail";
  if (/translat|tłumacz|übersetz|traduc/.test(kind) && first.fields.length === 2)
    return "translation";
  if (card.versions.length > 1) return "options";
  return "text";
}

const HEADER = /^(to|cc|bcc|from|subject|do|od|temat|dw)$/i;

function isHeader(field: DraftField): boolean {
  return field.name !== null && HEADER.test(field.name.trim()) && !field.text.includes("\n");
}

const SHAPE_ICON = {
  mail: Mail,
  translation: Languages,
  options: ListOrdered,
  text: MessageSquareText,
} as const;

/**
 * A draft in one of the looks under review. `segment` renders one part the way
 * the card always does - copy, edit and the markdown switch included - so a look
 * changes the frame and the order, never what a part can do.
 */
export function DraftLookView({
  card,
  look,
  segment,
}: {
  card: DraftCard;
  look: DraftLook;
  segment: (version: number, field: DraftField, index: number, named: boolean) => ReactNode;
}) {
  const t = useTranslations("chat.drafts");
  const shape = shapeOf(card);
  const Icon = SHAPE_ICON[shape] ?? FilePenLine;
  const [open, setOpen] = useState(0);
  const selected = Math.min(open, card.versions.length - 1);
  const version = card.versions[selected]!;
  const stacked = look === "stack" && shape === "options";
  const { copy, copied } = useCopyToClipboard();

  const body = (index: number) => {
    const shown = card.versions[index]!;
    const headers = shape === "mail" ? shown.fields.filter(isHeader) : [];
    const rest = shown.fields
      .map((field, at) => ({ field, at }))
      .filter(({ field }) => !headers.includes(field));
    return (
      <>
        {headers.length > 0 && (
          <dl className="border-border/60 mx-4 mb-2 divide-y border-y text-sm">
            {headers.map((field) => (
              <div key={field.name} className="flex gap-3 py-1.5">
                <dt className="text-muted-foreground w-16 shrink-0">{field.name}</dt>
                <dd className="min-w-0 flex-1 truncate">{field.text}</dd>
              </div>
            ))}
          </dl>
        )}
        {shape === "translation" ? (
          <div className="grid gap-0 sm:grid-cols-2 sm:divide-x [&_[data-draft-segment]]:border-t-0">
            {rest.map(({ field, at }) => (
              <div key={at} className="min-w-0">
                {segment(index, field, at, true)}
              </div>
            ))}
          </div>
        ) : (
          rest.map(({ field, at }) => (
            <div key={at}>{segment(index, field, at, rest.length > 1)}</div>
          ))
        )}
      </>
    );
  };

  const header = (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 pt-3 pb-2">
      <span
        className={cn(
          "flex min-w-0 flex-1 items-center gap-2",
          look === "sheet" ? "text-[15px] font-semibold" : "text-[13px] font-medium",
        )}
      >
        <span className="bg-muted text-muted-foreground grid size-6 shrink-0 place-items-center rounded-md">
          <Icon className="size-3.5" aria-hidden />
        </span>
        <span className="min-w-0 truncate">{card.title}</span>
        <span className="text-muted-foreground shrink-0 text-xs font-normal">{card.kind}</span>
      </span>
      {card.versions.length > 1 && !stacked && (
        <div role="tablist" aria-label={t("versions")} className="flex gap-1">
          {card.versions.map((one, index) => (
            <button
              key={index}
              type="button"
              role="tab"
              aria-selected={index === selected}
              onClick={() => setOpen(index)}
              className={cn(
                "h-7 rounded-full border px-2.5 text-xs transition-colors",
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
  );

  const content = stacked ? (
    <ol className="divide-border/60 divide-y">
      {card.versions.map((one, index) => (
        <li key={index} className="pt-2">
          <p className="text-muted-foreground px-4 text-xs font-medium">{one.label ?? index + 1}</p>
          {body(index)}
        </li>
      ))}
    </ol>
  ) : (
    body(selected)
  );

  const allText = stacked
    ? card.versions.map((one) => versionAsText(one, true)).join("\n\n")
    : versionAsText(version, false);
  const copyAll = (
    <Button type="button" variant="ghost" size="sm" onClick={() => void copy(allText)}>
      {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
      {t("copyAll")}
    </Button>
  );

  if (look === "inline")
    return (
      <div data-draft-look="inline" className="border-border my-3 min-w-0 border-l-2 py-1">
        {header}
        {content}
      </div>
    );
  return (
    <div
      data-draft-look={look}
      className={cn(
        "border-border/70 bg-card my-3 w-full min-w-0 overflow-hidden rounded-xl border",
        look === "sheet" && "shadow-xs",
      )}
    >
      {header}
      <div className={look === "sheet" ? "text-[15px] [&_p]:leading-7" : undefined}>{content}</div>
      {look === "sheet" && (
        <div className="border-border/60 bg-muted/30 flex items-center justify-end gap-2 border-t px-3 py-1.5">
          {copyAll}
        </div>
      )}
    </div>
  );
}

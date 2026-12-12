"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Code2, Eye } from "lucide-react";

import { cn } from "@/lib/utils";
import { copyableText, placeholderParts, type DraftField } from "@/lib/drafts";
import { Button } from "@/components/ui/button";
import { CopyButton } from "./copy-button";
import { MarkdownContent } from "./markdown-content";

type View = "rendered" | "source";

/**
 * One part of a draft: its text, a copy icon, and - for markdown - a switch to
 * the source. A markdown part reads as it will be sent; images stay inert and
 * copy always gives the source.
 */
export function DraftSegment({ field, named }: { field: DraftField; named: boolean }) {
  const t = useTranslations("ui");
  const [view, setView] = useState<View>("rendered");
  const prose = field.format === "text" || field.format === "markdown";
  const markdown = field.format === "markdown";
  const rendered = markdown && view === "rendered";
  const showName = named && field.name !== null;
  // Prose needs no format hint; code says what language it is.
  const label = showName || !prose;
  const next: View = view === "rendered" ? "source" : "rendered";
  const switchLabel = t(next === "source" ? "source" : "preview");
  return (
    <div
      data-draft-segment
      className="border-border/60 relative min-w-0 px-4 pb-3 [&+&]:border-t [&+&]:pt-2"
    >
      <div
        className={cn(
          "flex items-center gap-1",
          label ? "mb-1 min-h-7" : "absolute top-0 right-3 [[data-draft-segment]+&]:top-2",
        )}
      >
        {label && (
          <div className="mr-auto flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
            {showName && (
              <p className="text-muted-foreground min-w-0 text-xs wrap-anywhere">{field.name}</p>
            )}
            {!prose && (
              <span className="text-muted-foreground font-mono text-[10px]">{field.format}</span>
            )}
          </div>
        )}
        {markdown && (
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label={switchLabel}
            title={switchLabel}
            onClick={() => setView(next)}
            className="text-muted-foreground hover:text-foreground"
          >
            {next === "source" ? <Code2 aria-hidden /> : <Eye aria-hidden />}
          </Button>
        )}
        <CopyButton text={copyableText(field.text)} className="opacity-100" />
      </div>
      {rendered ? (
        <div className={cn("min-w-0 text-sm break-words", !label && "pr-16")}>
          <MarkdownContent content={field.text} inertImages bareCode />
        </div>
      ) : (
        <p
          className={cn(
            "text-sm leading-relaxed break-words whitespace-pre-wrap",
            !prose && "font-mono text-xs",
            !label && "pr-16",
          )}
        >
          {placeholderParts(field.text, field.format).map((part, index) =>
            part.placeholder ? (
              <mark
                key={index}
                className="bg-transparent font-medium text-[var(--draft-placeholder-ink)] underline decoration-dotted underline-offset-2"
              >
                {part.text}
              </mark>
            ) : (
              part.text
            ),
          )}
        </p>
      )}
    </div>
  );
}

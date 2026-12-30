"use client";

import { useState, type MouseEvent } from "react";
import { useTranslations } from "next-intl";
import { Code2, Eye, PencilLine } from "lucide-react";
import { toast } from "sonner";

import { cn } from "@/lib/utils";
import { copyableText, placeholderParts, type DraftField } from "@/lib/drafts";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { getErrorMessage } from "@/lib/api-error";
import { CopyButton } from "./copy-button";
import { MarkdownContent } from "./markdown-content";

type View = "rendered" | "source";

const EDITABLE =
  "hover:bg-foreground/[0.04] -mx-2 -my-1 cursor-text rounded-lg px-2 py-1 transition-colors";

/**
 * One part of a draft: its text, a copy icon, and - for markdown - a switch to
 * the source. A markdown part reads as it will be sent; images stay inert and
 * copy always gives the source. Given `onCorrect`, a prose part can be rewritten
 * in place; the call resolves to whether the agent will learn from the edit.
 */
export function DraftSegment({
  field,
  named,
  onCorrect,
}: {
  field: DraftField;
  named: boolean;
  onCorrect?: (text: string) => Promise<boolean>;
}) {
  const t = useTranslations("ui");
  const tDrafts = useTranslations("chat.drafts");
  const tErrors = useTranslations("errors");
  const [view, setView] = useState<View>("rendered");
  const [editing, setEditing] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const prose = field.format === "text" || field.format === "markdown";
  const save = async (text: string, correct: (text: string) => Promise<boolean>) => {
    setSaving(true);
    try {
      const learns = await correct(text);
      toast.success(tDrafts(learns ? "savedAndLearning" : "saved"));
      setEditing(null);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    } finally {
      setSaving(false);
    }
  };
  // The editor opens only from Edit, which is offered only with `onCorrect`.
  if (editing !== null && onCorrect) {
    return (
      <div
        data-draft-segment
        className="border-border/60 min-w-0 space-y-2 px-4 pb-3 [&+&]:border-t [&+&]:pt-2"
      >
        <Textarea
          aria-label={tDrafts("editLabel")}
          value={editing}
          onChange={(event) => setEditing(event.target.value)}
          rows={Math.min(14, Math.max(4, editing.split("\n").length + 1))}
          // Held while the save is in flight: what is saved is what was here at
          // Save, and words typed meanwhile would vanish when the editor closes.
          readOnly={saving}
          aria-busy={saving}
          autoFocus
        />
        <div className="flex justify-end gap-2">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={saving}
            onClick={() => setEditing(null)}
          >
            {tDrafts("cancel")}
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={saving || editing.trim() === ""}
            onClick={() => void save(editing, onCorrect)}
          >
            {tDrafts("save")}
          </Button>
        </div>
      </div>
    );
  }
  const markdown = field.format === "markdown";
  const rendered = markdown && view === "rendered";
  const showName = named && field.name !== null;
  // Prose needs no format hint; code says what language it is.
  const label = showName || !prose;
  const next: View = view === "rendered" ? "source" : "rendered";
  const switchLabel = t(next === "source" ? "source" : "preview");
  // A click corrects the words where they stand; a drag over them only selects,
  // and a link in them still opens. The keyboard has Edit.
  const editHere =
    onCorrect && prose
      ? (event: MouseEvent<HTMLElement>) => {
          const link = event.target instanceof Element && event.target.closest("a, button");
          if (!link && window.getSelection()?.isCollapsed !== false) setEditing(field.text);
        }
      : undefined;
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
              <span className="text-muted-foreground font-mono text-xs">{field.format}</span>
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
        {onCorrect && prose && (
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label={tDrafts("edit")}
            title={tDrafts("edit")}
            onClick={() => setEditing(field.text)}
            className="text-muted-foreground hover:text-foreground"
          >
            <PencilLine aria-hidden />
          </Button>
        )}
        <CopyButton text={copyableText(field.text)} className="opacity-100" />
      </div>
      {rendered ? (
        <div
          onClick={editHere}
          className={cn("min-w-0 text-sm break-words", !label && "pr-16", editHere && EDITABLE)}
        >
          <MarkdownContent content={field.text} inertImages bareCode />
        </div>
      ) : (
        <p
          onClick={editHere}
          className={cn(
            "text-sm leading-relaxed break-words whitespace-pre-wrap",
            editHere && EDITABLE,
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

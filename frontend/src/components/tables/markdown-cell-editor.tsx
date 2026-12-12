"use client";

import { useContext, useState, type FocusEvent } from "react";
import { Bold, Italic, Link2, ImagePlus, Video, Eye, Code2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { MarkdownContent } from "@/components/chat/markdown-content";
import { Button, ConfirmDialog } from "@/components/ui";
import { DocumentProperties, type DocumentMetadata } from "./document-properties";
import { withDocumentBody } from "@/lib/document-properties";
import { DocumentTemplates } from "./document-templates";
import { MarkdownInput } from "./markdown-input";
import { RecordDraftTarget } from "./directives/agent-draft";
import { markdownDocument } from "@/lib/markdown-document";

/** Metadata and Markdown share one buffered cell; body edits preserve the header. */
export function MarkdownCellEditor({
  tableId,
  columnId,
  onCommitValue,
  showMetadata = true,
  metadata,
  template,
  id,
  label,
  value,
  onChange,
  onCommit,
  disabled,
  invalid,
  describedBy,
}: {
  tableId?: string;
  columnId?: string;
  onCommitValue?: (value: string) => void;
  metadata?: DocumentMetadata;
  template?: string;
  id: string;
  showMetadata?: boolean;
  label: string;
  value: string;
  onChange: (value: string) => void;
  onCommit: () => void;
  disabled?: boolean;
  invalid?: boolean;
  describedBy?: string;
}) {
  const t = useTranslations("tables.markdown");
  const [preview, setPreview] = useState(
    Boolean(disabled) || Boolean(metadata?.created_at && markdownDocument(value).body.trim()),
  );
  const [replacement, setReplacement] = useState<string | null>(null);
  const parts = markdownDocument(value);
  const draftTarget = useContext(RecordDraftTarget);
  const draft =
    draftTarget && columnId && !disabled
      ? {
          tableId: draftTarget.tableId,
          recordId: draftTarget.recordId,
          onAccept: (body: string, runId: string) =>
            draftTarget.accept(columnId, withDocumentBody(value, body), runId),
        }
      : undefined;

  const commitOnLeave = (event: FocusEvent<HTMLDivElement>) => {
    const next = event.relatedTarget;
    if (
      next instanceof Node &&
      (event.currentTarget.contains(next) ||
        (next instanceof Element &&
          (next.closest("[data-document-templates]")?.getAttribute("data-document-templates") ===
            columnId ||
            // A picker or a draft opened from the text keeps the edit open.
            next.closest("[data-editor-for]")?.getAttribute("data-editor-for") === id)))
    )
      return;
    onCommit();
  };

  const insert = (before: string, after: string) => {
    const textarea = document.getElementById(id);
    if (!(textarea instanceof HTMLTextAreaElement)) {
      setPreview(false);
      return;
    }
    const start = textarea.selectionStart,
      end = textarea.selectionEnd;
    const selection = parts.body.slice(start, end);
    onChange(
      withDocumentBody(
        value,
        parts.body.slice(0, start) + before + selection + after + parts.body.slice(end),
      ),
    );
    requestAnimationFrame(() => {
      textarea.focus();
      textarea.setSelectionRange(start + before.length, end + before.length);
    });
  };
  return (
    // The group observes focus leaving child controls; it does not take keyboard input.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <div role="group" aria-label={label} onBlur={commitOnLeave} className="min-w-0 space-y-2">
      <ConfirmDialog
        open={replacement !== null}
        onOpenChange={(open) => {
          if (!open) setReplacement(null);
        }}
        title={t("replaceTitle")}
        description={t("replaceDescription")}
        confirmLabel={t("useTemplate")}
        onConfirm={() => {
          onChange(withDocumentBody(value, replacement ?? ""));
          setReplacement(null);
          requestAnimationFrame(() => document.getElementById(id)?.focus());
        }}
      />
      <div className="flex min-w-0 flex-col overflow-hidden">
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 px-2 py-2">
          <Button type="button" variant="outline" size="sm" onClick={() => setPreview(!preview)}>
            {preview ? <Code2 aria-hidden /> : <Eye aria-hidden />}
            {t(preview ? "write" : "preview")}
          </Button>
          {!disabled && !preview && (
            <div className="flex items-center gap-0.5">
              {[
                { key: "bold", icon: Bold, before: "**", after: "**" },
                { key: "italic", icon: Italic, before: "_", after: "_" },
                { key: "link", icon: Link2, before: "[", after: "](https://)" },
                { key: "image", icon: ImagePlus, before: "![", after: "](https://)" },
                {
                  key: "video",
                  icon: Video,
                  before: "[",
                  after: "](https://example.com/video.mp4)",
                },
              ].map(({ key, icon: Icon, before, after }) => (
                <Button
                  key={key}
                  type="button"
                  size="icon"
                  variant="ghost"
                  className="size-8"
                  aria-label={t(key)}
                  title={t(key)}
                  onClick={() => insert(before, after)}
                >
                  <Icon className="size-4" aria-hidden />
                </Button>
              ))}
            </div>
          )}
          <div className="ml-auto flex items-center gap-1">
            {!disabled && tableId && columnId && (
              <DocumentTemplates
                tableId={tableId}
                columnId={columnId}
                body={parts.body}
                onApply={(body) => {
                  if (parts.body.trim()) setReplacement(body);
                  else onChange(withDocumentBody(value, body));
                }}
              />
            )}
            {!disabled && !(tableId && columnId) && template !== undefined && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => {
                  if (parts.body.trim()) setReplacement(template ?? "");
                  else onChange(withDocumentBody(value, template));
                }}
              >
                {t("applyTemplate")}
              </Button>
            )}
          </div>
        </div>
        {showMetadata && <DocumentProperties metadata={metadata} />}
        {preview ? (
          <div className="min-h-72 min-w-0 flex-1 space-y-4 overflow-auto px-4 py-6 sm:px-6">
            {parts.body.trim() ? (
              <MarkdownContent content={parts.body} documentMedia />
            ) : (
              <p className="text-muted-foreground text-sm">{t("empty")}</p>
            )}
          </div>
        ) : (
          <MarkdownInput
            tableId={tableId}
            draft={draft}
            id={id}
            aria-label={label}
            aria-invalid={invalid}
            aria-describedby={describedBy}
            value={parts.body}
            onValueChange={(body) => onChange(withDocumentBody(value, body))}
            onImageInserted={(body) => onCommitValue?.(withDocumentBody(value, body))}
            disabled={disabled}
            readOnly={disabled}
            maxLength={100000}
            spellCheck
            className="min-h-72 flex-1 resize-y rounded-none border-0 bg-transparent px-4 py-6 text-base leading-7 shadow-none focus-visible:ring-0 sm:px-6"
          />
        )}
      </div>
      {!preview && <p className="text-muted-foreground text-xs">{t("hint")}</p>}
    </div>
  );
}

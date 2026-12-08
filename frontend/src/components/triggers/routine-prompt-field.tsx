"use client";

import { useId, useLayoutEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";

import { Label, MarkdownEditor, MarkdownModeToggle, type MarkdownMode } from "@/components/ui";
import { EventPromptFields } from "./event-prompt-fields";

interface EventPromptOptions {
  agentId: string | null;
  sourceId?: string | null;
  sampleKey: string;
  enabled: boolean;
  onEnabledChange: (enabled: boolean) => void;
}

export function RoutinePromptField({
  value,
  onChange,
  rows = 6,
  disabled = false,
  event,
}: {
  value: string;
  onChange: (value: string) => void;
  rows?: number;
  disabled?: boolean;
  event?: EventPromptOptions;
}) {
  const t = useTranslations("triggers");
  const id = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  const selection = useRef<{ value: string; start: number; end: number }>(null);
  const pendingCaret = useRef<number>(null);
  const [mode, setMode] = useState<MarkdownMode>("source");

  useLayoutEffect(() => {
    const caret = pendingCaret.current;
    if (caret === null || field.current === null) return;
    pendingCaret.current = null;
    field.current.focus();
    field.current.setSelectionRange(caret, caret);
  }, [value, mode]);

  function insert(reference: string) {
    const editor = field.current;
    const saved = selection.current?.value === value ? selection.current : null;
    const active = editor && document.activeElement === editor;
    const start = active ? editor.selectionStart : (saved?.start ?? value.length);
    const end = active ? editor.selectionEnd : (saved?.end ?? start);
    const token = `{{ ${reference} }}`;
    const next = value.slice(0, start) + token + value.slice(end);
    const caret = start + token.length;
    setMode("source");
    event?.onEnabledChange(true);
    if (next === value && field.current) {
      field.current.focus();
      field.current.setSelectionRange(caret, caret);
    } else {
      pendingCaret.current = caret;
      onChange(next);
    }
  }

  return (
    <div className="space-y-1.5">
      <div
        onBlurCapture={(blur) => {
          if (blur.target instanceof HTMLTextAreaElement) {
            const { selectionStart: start, selectionEnd: end } = blur.target;
            selection.current = { value, start, end };
          }
        }}
      >
        <MarkdownEditor
          id={id}
          textareaRef={field}
          toolbar={
            <>
              <Label htmlFor={id} className="flex-1">
                {t("prompt")}
              </Label>
              <MarkdownModeToggle mode={mode} onChange={setMode} />
            </>
          }
          label={t("prompt")}
          value={value}
          onChange={onChange}
          placeholder={t("promptPlaceholder")}
          rows={rows}
          disabled={disabled}
          describedBy={`${id}-desc`}
          mode={mode}
        />
      </div>
      <p id={`${id}-desc`} className="text-muted-foreground text-xs leading-relaxed">
        {t("promptHelp")}
      </p>
      {event && (
        <EventPromptFields
          key={event.sampleKey}
          agentId={event.agentId}
          sourceId={event.sourceId}
          enabled={event.enabled}
          onEnabledChange={event.onEnabledChange}
          prompt={value}
          onInsert={insert}
          disabled={disabled}
        />
      )}
    </div>
  );
}

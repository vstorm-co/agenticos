"use client";

import { common, createLowlight } from "lowlight";
import { Maximize2 } from "lucide-react";
import { useMemo, useRef } from "react";
import { useTranslations } from "next-intl";

import { toReact } from "@/components/files/code-highlight";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { DIALOG_CANVAS, DIALOG_FILL } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";

import { CodeEditorField, type CodeEditorProps } from "./code-editor-field";

// The set the chat's fenced blocks use, so the colours are the same `hljs-*`
// classes; Python and JavaScript, the two a code step has, are in it.
const lowlight = createLowlight(common);

/** The highlight mirrors the textarea, so a text range can locate its caret on both axes. */
function revealSelection(area: HTMLTextAreaElement, highlight: HTMLPreElement) {
  if (area.clientHeight === 0) return;
  let offset = area.selectionDirection === "backward" ? area.selectionStart : area.selectionEnd;
  const text = document.createTreeWalker(highlight, NodeFilter.SHOW_TEXT);
  for (let node = text.nextNode(); node !== null; node = text.nextNode()) {
    const length = (node as Text).length;
    if (offset >= length) {
      offset -= length;
      continue;
    }
    const range = document.createRange();
    range.setStart(node, offset);
    range.collapse(true);
    const caret = range.getBoundingClientRect();
    const view = highlight.getBoundingClientRect();
    const top = caret.top - view.top + highlight.scrollTop;
    const left = caret.left - view.left + highlight.scrollLeft;
    if (top < area.scrollTop || top + caret.height > area.scrollTop + area.clientHeight) {
      area.scrollTop = top - area.clientHeight / 2;
    }
    if (left < area.scrollLeft || left >= area.scrollLeft + area.clientWidth) {
      area.scrollLeft = left - area.clientWidth / 2;
    }
    return;
  }
}

export function CodeEditor(props: CodeEditorProps) {
  const t = useTranslations("workflows");
  const inline = useRef<HTMLTextAreaElement>(null);
  const inlineHighlight = useRef<HTMLPreElement>(null);
  const expanded = useRef<HTMLTextAreaElement>(null);
  const expandedHighlight = useRef<HTMLPreElement>(null);
  const { language } = props;
  // Textarea selection offsets count each line break as a single character.
  const value = props.value.replace(/\r\n?/g, "\n");
  const highlighted = useMemo(
    () => toReact(lowlight.highlight(language, `${value}\n`).children),
    [language, value],
  );

  return (
    <div className="space-y-1.5">
      {props.compact && (
        <Dialog
          onOpenChange={(open) => {
            if (!open && inline.current && expanded.current) {
              inline.current.setSelectionRange(
                expanded.current.selectionStart,
                expanded.current.selectionEnd,
                expanded.current.selectionDirection,
              );
            }
          }}
        >
          <div className="flex justify-end">
            <DialogTrigger asChild>
              <Button
                type="button"
                size="sm"
                variant="outline"
                data-tour="workflow-python-full-view"
              >
                <Maximize2 aria-hidden />
                {t("codeFullView")}
              </Button>
            </DialogTrigger>
          </div>
          <DialogContent
            aria-describedby={undefined}
            className={cn(DIALOG_CANVAS, DIALOG_FILL)}
            onOpenAutoFocus={(event) => {
              const source = inline.current;
              const target = expanded.current;
              const highlight = expandedHighlight.current;
              if (source && target && highlight) {
                event.preventDefault();
                target.focus({ preventScroll: true });
                target.setSelectionRange(
                  source.selectionStart,
                  source.selectionEnd,
                  source.selectionDirection,
                );
                revealSelection(target, highlight);
              }
            }}
            onEscapeKeyDown={(event) => {
              // While editing, Escape releases Tab so it can reach the dialog controls.
              if (event.target === expanded.current && !props.disabled) event.preventDefault();
            }}
          >
            <DialogHeader>
              <DialogTitle>{props.label}</DialogTitle>
            </DialogHeader>
            <CodeEditorField
              {...props}
              id={`${props.id}-full`}
              value={value}
              area={expanded}
              underlay={expandedHighlight}
              highlighted={highlighted}
              expanded
            />
            <DialogClose asChild>
              <Button type="button" className="self-end">
                {t("nodeEditorDone")}
              </Button>
            </DialogClose>
          </DialogContent>
        </Dialog>
      )}
      <CodeEditorField
        {...props}
        value={value}
        area={inline}
        underlay={inlineHighlight}
        highlighted={highlighted}
      />
    </div>
  );
}

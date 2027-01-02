"use client";

import { type DragEvent, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useTranslations } from "next-intl";

import { Label } from "@/components/ui";
import { cn } from "@/lib/utils";
import { carriesField, droppedField } from "@/lib/workflows/field-drag";
import {
  parseTemplate,
  placeholderText,
  previewTemplate,
  templateText,
} from "@/lib/workflows/template-text";
import {
  outputRefs,
  type Binding,
  type NodeCatalog,
  type NodeOutputRef,
  type Uuid,
  type WorkflowGraph,
} from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { referenceCandidate, sourceCandidates, type SourceCandidate } from "./bindings";
import { DataSourceMenu } from "./data-source";
import { nodeNames } from "./problems";
import { TemplateBox, templateOffsetAt } from "./template-box";
import { templateSuggestions } from "./template-suggest";

/** How many lines a preview shows before the rest is offered. Keep in step with `line-clamp-4`. */
const PREVIEW_LINES = 4;

/** What the text will read as, with its line breaks, folded when it runs long. */
function ValuePreview({ text, label }: { text: string; label: string }) {
  const t = useTranslations("workflows");
  const body = useRef<HTMLParagraphElement>(null);
  const [open, setOpen] = useState(false);
  const [overflows, setOverflows] = useState(false);
  // Lines are counted, which is also what a layout-less test can see; a long line that
  // wraps past the clamp is caught by measuring.
  const long = overflows || text.split("\n").length > PREVIEW_LINES;
  useLayoutEffect(() => {
    // The paragraph renders with the preview, so it is there once layout runs.
    const element = body.current as HTMLParagraphElement;
    const measure = () => setOverflows(!open && element.scrollHeight > element.clientHeight + 1);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [text, open]);
  return (
    <div className="text-muted-foreground space-y-0.5 text-xs">
      <p className="text-foreground/70 text-xs font-semibold tracking-wide uppercase">{label}</p>
      <p ref={body} className={cn("break-words whitespace-pre-wrap", !open && "line-clamp-4")}>
        {text}
      </p>
      {(long || open) && (
        <button
          type="button"
          onClick={() => setOpen((shown) => !shown)}
          aria-expanded={open}
          className="text-brand hover:underline"
        >
          {open ? t("templatePreviewLess") : t("templatePreviewMore")}
        </button>
      )}
    </div>
  );
}

/** A placeholder may name any value in reach: whatever it holds becomes text. */
const ANY_VALUE = {};

/** The reference a picked source is, with any path typed past a free-form value. */
function refOf(candidate: SourceCandidate, extraPath: readonly string[] = []): NodeOutputRef {
  return {
    kind: "node_output",
    node_id: candidate.nodeId,
    port: candidate.port,
    field_path: [...candidate.fieldPath, ...extraPath],
  };
}

/** The step and output a reference reads from, as the picker names them. */
function sourceOf(ref: NodeOutputRef): { nodeId: Uuid; port: string } {
  return { nodeId: ref.node_id, port: ref.port };
}

/** What the field holds as text: a literal string, or a template written out. */
function textOf(binding: Binding | undefined, names: ReadonlyMap<Uuid, string>): string {
  if (binding?.source.kind === "template") return templateText(binding.source, names);
  if (binding?.source.kind === "literal" && typeof binding.source.value === "string") {
    return binding.source.value;
  }
  return "";
}

export interface TextValueFieldProps {
  expressionAction?: React.ReactNode;
  targetNodeId: Uuid;
  targetField: string;
  label: string;
  required: boolean;
  /** The field's description, under it. */
  hint?: string;
  placeholder?: string;
  /** A box several lines tall, for a message or a prompt. */
  multiline: boolean;
  /** The field's binding now: a literal string, a template, or none. */
  binding: Binding | undefined;
  graph: WorkflowGraph;
  catalog: NodeCatalog;
  idPrefix: string;
  error?: string;
  disabled?: boolean;
  onUpsert: (binding: Binding) => void;
  onRemove: (targetNodeId: Uuid, targetField: string) => void;
}

/**
 * A text parameter that takes typed text and values from earlier steps in one
 * box, the way n8n's does: `New lead: {{Form.payload.name}}`. There is no mode
 * to choose - **Data** inserts a value at the cursor, and so does a field dragged
 * from the Input pane.
 *
 * Text with no placeholder is stored as it is; with one, as a template the run
 * renders. It is written as it is typed, so nothing is lost when the dialog
 * closes; a placeholder naming nothing in reach is not written, and is said once
 * the box is left. A placeholder names a step by its id underneath, so renaming
 * the step renames it here. With a test run's data, the result is previewed.
 */
export function TextValueField({
  expressionAction,
  targetNodeId,
  targetField,
  label,
  required,
  hint,
  placeholder,
  multiline,
  binding,
  graph,
  catalog,
  idPrefix,
  error,
  disabled,
  onUpsert,
  onRemove,
}: TextValueFieldProps) {
  const t = useTranslations("workflows");
  const stepData = useWorkflowEditorStore((state) => state.stepData);
  const box = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  const names = useMemo(() => nodeNames(graph, catalog), [graph, catalog]);
  const stepNames = useMemo(() => [...names.values()], [names]);
  const candidates = useMemo(
    () => sourceCandidates(graph, catalog, targetNodeId, ANY_VALUE, undefined, stepData),
    [graph, catalog, targetNodeId, stepData],
  );
  const suggestions = useMemo(
    () => templateSuggestions(candidates, stepData, names),
    [candidates, stepData, names],
  );
  const saved = textOf(binding, names);
  const [text, setText] = useState(saved);
  const [seen, setSeen] = useState(saved);
  const [unknown, setUnknown] = useState<string | null>(null);
  // Written elsewhere - a drop, a rename, an undo - the box shows what was saved.
  if (saved !== seen) {
    setSeen(saved);
    if (saved !== text) setText(saved);
  }

  const resolve = (nodeId: Uuid, path: string[]): NodeOutputRef | null => {
    const found = referenceCandidate(
      candidates,
      graph,
      catalog,
      targetNodeId,
      ANY_VALUE,
      nodeId,
      path,
    );
    return found === undefined ? null : refOf(found.candidate, found.extraPath);
  };

  /** Write `next`; `left`, the box was left, so a placeholder naming nothing is said. */
  const write = (next: string, left: boolean) => {
    if (next === "") {
      setUnknown(null);
      if (binding !== undefined) onRemove(targetNodeId, targetField);
      return;
    }
    const parsed = parseTemplate(next, names, resolve);
    if ("unknown" in parsed) {
      if (left) setUnknown(parsed.unknown);
      return;
    }
    setUnknown(null);
    const placeholders = parsed.parts.some((part) => typeof part !== "string");
    onUpsert({
      target_node_id: targetNodeId,
      target_field: targetField,
      source: placeholders
        ? { kind: "template", parts: parsed.parts }
        : { kind: "literal", value: next },
    });
  };

  const change = (next: string) => {
    setText(next);
    write(next, false);
  };

  const lastCaret = useRef<number | null>(null);
  const pendingCaret = useRef<number | null>(null);
  useLayoutEffect(() => {
    const at = pendingCaret.current;
    if (at === null) return;
    pendingCaret.current = null;
    box.current?.setSelectionRange(at, at);
  }, [text]);

  const insert = (ref: NodeOutputRef, point?: number) => {
    const element = box.current;
    const cursor =
      element && document.activeElement === element ? element.selectionStart : lastCaret.current;
    const at = Math.min(point ?? cursor ?? text.length, text.length);
    const placeholder = placeholderText(ref.node_id, ref.field_path, names);
    lastCaret.current = pendingCaret.current = at + placeholder.length;
    change(text.slice(0, at) + placeholder + text.slice(at));
  };

  const dragOver = (event: DragEvent) => {
    const element = box.current;
    if (disabled || !element || event.target !== element || !carriesField(event)) return;
    event.preventDefault();
    const at = templateOffsetAt(element, event.clientX, event.clientY);
    if (at === undefined) return;
    element.focus({ preventScroll: true });
    element.setSelectionRange(at, at);
  };

  const drop = (event: DragEvent) => {
    const field = droppedField(event);
    if (field === null) return;
    event.preventDefault();
    if (disabled) return;
    const ref = resolve(field.nodeId, field.path);
    if (ref === null) setUnknown(placeholderText(field.nodeId, field.path, names));
    else {
      const element = box.current;
      insert(
        ref,
        element && event.target === element
          ? templateOffsetAt(element, event.clientX, event.clientY)
          : undefined,
      );
    }
  };

  const template = binding?.source.kind === "template" ? binding.source : undefined;
  const preview = template === undefined ? null : previewTemplate(template, stepData, names);
  // Shown once a run has something for at least one placeholder.
  const previewed =
    template !== undefined &&
    preview !== null &&
    preview.missing.length < outputRefs(template).length;
  const id = `${idPrefix}-text`;

  return (
    // A dropped field becomes a placeholder; the Data menu is the keyboard's way.
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions
    <div className="space-y-2" onDrop={drop} onDragOver={dragOver}>
      <div className="flex min-h-6 items-center justify-between gap-2">
        <Label htmlFor={id}>
          {label}
          {required && <span className="text-muted-foreground"> *</span>}
        </Label>
        {!disabled && (
          <div className="flex items-center">
            <DataSourceMenu
              candidates={candidates}
              names={names}
              label={t("dataSourceInsert", { field: label })}
              referenced={template === undefined ? [] : outputRefs(template).map(sourceOf)}
              onPick={(candidate) => insert(refOf(candidate))}
            />
            {expressionAction}
          </div>
        )}
      </div>
      <TemplateBox
        ref={box}
        id={id}
        multiline={multiline}
        value={text}
        unknown={unknown}
        stepNames={stepNames}
        suggestions={suggestions}
        disabled={disabled}
        placeholder={placeholder}
        invalid={error !== undefined || unknown !== null}
        onChange={change}
        onBlur={() => {
          lastCaret.current = box.current?.selectionStart ?? null;
          write(text, true);
        }}
      />
      {hint !== undefined && <p className="text-muted-foreground text-xs">{hint}</p>}
      {unknown !== null && (
        <p className="text-destructive-ink text-xs">
          {t("templateUnknown", { placeholder: unknown })}
        </p>
      )}
      {previewed && <ValuePreview text={preview.text} label={t("templatePreview")} />}
      {error !== undefined && <p className="text-destructive-ink text-xs">{error}</p>}
    </div>
  );
}

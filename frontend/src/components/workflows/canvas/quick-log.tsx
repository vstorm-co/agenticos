"use client";

import { Braces, Plus, ScrollText } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";

import { Button, Checkbox, Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { cn } from "@/lib/utils";
import { ERROR_PORT } from "@/lib/workflows/ports";
import { firstUnknownReference } from "@/lib/workflows/quick-log";
import {
  canQuickLog,
  QUICK_LOG_DEFAULT_MESSAGE,
  QUICK_LOG_MESSAGE_MAX,
  type NodeDefinition,
  type NodeInstance,
  type Port,
} from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";
import { Label } from "@/components/ui/label";
import { plainType } from "@/lib/workflows/plain-types";
import {
  inputFieldDescription,
  inputFieldNames,
  inputFieldType,
  outputFieldDescription,
  resolveFieldType,
  schemaTypeToken,
} from "@/components/workflows/validation/schema";
import { outputFieldPaths } from "@/components/workflows/property-panel/bindings";
import { TemplateBox } from "@/components/workflows/property-panel/template-box";
import {
  SuggestionLabel,
  type Suggestion,
} from "@/components/workflows/property-panel/template-suggest";

interface QuickLogProps {
  instance: NodeInstance;
  /** The step's output ports as the card draws them, `error` included when it routes errors. */
  outputs: Port[];
  /** The step's name, for the labels. */
  name: string;
  /** The step as the catalog and its config define it; null when the catalog lacks it. */
  definition: NodeDefinition | null;
  readOnly: boolean;
}

/**
 * The quick log's place on a card: "+ Log" on hover while the step has none, outside
 * the card's top right, and once it has one a LOG strip docked to the card's right
 * side, outside it and the card's full height, like an extension of the card. The
 * card moves its output handles to the strip's outer edge and marks each logged
 * output's row in it. Either opens the same popover. The card renders this before
 * its resize controls, so they stay on top.
 */
export function QuickLogControl({ instance, outputs, name, definition, readOnly }: QuickLogProps) {
  const t = useTranslations("workflows");
  const [open, setOpen] = useState(false);
  const quickLog = instance.quick_log ?? null;
  if (quickLog === null && (readOnly || !canQuickLog(instance.definition_id))) return null;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        {quickLog === null ? (
          <button
            type="button"
            aria-label={t("quickLogAdd", { name })}
            title={t("quickLogAdd", { name })}
            // A button on the card, not a click on the node: xyflow would select it.
            onClick={(event) => event.stopPropagation()}
            className={cn(
              "nodrag nopan bg-background text-muted-foreground hover:text-foreground hover:border-foreground/40 focus-visible:ring-ring absolute top-2 left-full flex h-5 items-center justify-center gap-px rounded-full border px-1 shadow-sm transition-opacity outline-none focus-visible:ring-2",
              open ? "opacity-100" : "opacity-0 group-hover:opacity-100 focus-visible:opacity-100",
            )}
          >
            <Plus aria-hidden="true" className="size-2.5" />
            <ScrollText aria-hidden="true" className="size-3" />
          </button>
        ) : (
          <button
            type="button"
            aria-label={t("quickLogTab", { name })}
            onClick={(event) => event.stopPropagation()}
            // Over the card's border at top and bottom, so its edge runs on into the strip.
            // Only the word is turned: vertical writing on the strip itself would make its
            // logical insets horizontal and fold the strip into the card's corner.
            className="nodrag nopan bg-muted text-primary focus-visible:ring-ring group/log absolute -top-px -bottom-px left-full flex w-5 items-start justify-center overflow-hidden rounded-r-2xl border border-l-0 pt-2 text-[10px] leading-none font-semibold tracking-wider uppercase outline-none focus-visible:ring-2 focus-visible:ring-inset"
          >
            <span
              aria-hidden="true"
              className="bg-primary/10 group-hover/log:bg-primary/20 absolute inset-0"
            />
            <span className="relative [writing-mode:vertical-rl]">{t("quickLogTabText")}</span>
          </button>
        )}
      </PopoverTrigger>
      <PopoverContent
        // Visible, so the suggestion list under the message is not cut off by the popover.
        className="w-80 overflow-visible"
        align="start"
        side="right"
        onClick={(event) => event.stopPropagation()}
        // A double-click selects a word here; on the card it would open the step.
        onDoubleClick={(event) => event.stopPropagation()}
        // Typing and Tab belong to the form: the canvas shortcuts (the picker, undo, copy) stay out.
        onKeyDown={(event) => event.stopPropagation()}
        onCloseAutoFocus={(event) => event.preventDefault()}
      >
        <QuickLogForm
          instance={instance}
          outputs={outputs}
          definition={definition}
          readOnly={readOnly}
          onDone={() => setOpen(false)}
        />
      </PopoverContent>
    </Popover>
  );
}

/** How deep into a nested input the list goes. */
const INPUT_DEPTH = 3;

function inputPaths(definition: NodeDefinition, prefix: string[] = []): string[][] {
  if (prefix.length >= INPUT_DEPTH) return [];
  return inputFieldNames(definition, prefix).flatMap((name) => {
    const path = [...prefix, name];
    return [path, ...inputPaths(definition, path)];
  });
}

/**
 * The values a message can read on this step: the five every step has, then - once
 * something is typed after `{{` - the rooted output and input fields, each with what the
 * step says it holds, or its type.
 */
function quickLogSuggestions(
  definition: NodeDefinition | null,
  output: Record<string, unknown> | null,
  label: (key: "step" | "outcome" | "output" | "input" | "error") => string,
  fieldHint: (typeToken: string | null, input: boolean) => string,
): { suggestions: Suggestion[]; fields: string[] | null; inputFields: string[] | null } {
  const row = (root: string, path: string[], type: string, typedOnly = false): Suggestion => ({
    text: `{{${[root, ...path].join(".")}}}`,
    step: root,
    path: path.map((part) => `.${part}`).join(""),
    type,
    typedOnly,
  });
  const declared = new Set<string>();
  // What each declared field says it holds: its description, or else its type.
  const hints = new Map<string, string>();
  for (const port of definition?.ports ?? []) {
    if (port.kind !== "output" || port.id === ERROR_PORT) continue;
    for (const path of outputFieldPaths(definition as NodeDefinition, port.id)) {
      const key = path.join(".");
      declared.add(key);
      const typeToken = schemaTypeToken(
        resolveFieldType(definition as NodeDefinition, port.id, path),
      );
      hints.set(
        key,
        outputFieldDescription(definition as NodeDefinition, port.id, path) ??
          fieldHint(typeToken, false),
      );
    }
  }
  const seen = Object.keys(output ?? {});
  const fields = [...new Set([...declared, ...seen])];
  const inputs = definition === null ? [] : inputPaths(definition);
  return {
    suggestions: [
      row("step", [], label("step")),
      row("outcome", [], label("outcome")),
      row("output", [], label("output")),
      row("input", [], label("input")),
      row("error", [], label("error")),
      ...fields.map((field) =>
        row("output", field.split("."), hints.get(field) ?? fieldHint(null, false), true),
      ),
      ...inputs.map((path) =>
        row(
          "input",
          path,
          inputFieldDescription(definition as NodeDefinition, path) ??
            fieldHint(schemaTypeToken(inputFieldType(definition as NodeDefinition, path)), true),
          true,
        ),
      ),
    ],
    // A step whose output has no declared fields takes any reference.
    fields: declared.size === 0 ? null : fields,
    // So does one whose input is not declared.
    inputFields: inputs.length === 0 ? null : inputs.map((path) => path.join(".")),
  };
}

/** The "{ }" beside the message: the same values as the list under it, picked from a button. */
function InsertValue({
  suggestions,
  onPick,
}: {
  suggestions: readonly Suggestion[];
  onPick: (suggestion: Suggestion) => void;
}) {
  const t = useTranslations("workflows");
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        aria-label={t("quickLogInsert")}
        title={t("quickLogInsert")}
        className="text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-ring flex h-6 items-center gap-1 rounded-md px-1.5 text-[11px] font-medium outline-none focus-visible:ring-2"
      >
        <Braces aria-hidden="true" className="size-3.5" />
        {t("dataSourceButton")}
      </PopoverTrigger>
      <PopoverContent align="end" className="max-h-56 w-64 p-1">
        <div role="group" aria-label={t("quickLogSuggestions")}>
          {suggestions.map((suggestion) => (
            <button
              key={suggestion.text}
              type="button"
              onClick={() => {
                setOpen(false);
                onPick(suggestion);
              }}
              className="hover:bg-accent focus-visible:bg-accent flex w-full cursor-pointer items-baseline justify-between gap-3 rounded-sm px-2 py-1 text-left text-sm outline-none"
            >
              <SuggestionLabel suggestion={suggestion} />
            </button>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  );
}

function QuickLogForm({
  instance,
  outputs,
  definition,
  readOnly,
  onDone,
}: Omit<QuickLogProps, "name"> & { onDone: () => void }) {
  const t = useTranslations("workflows");
  const updateNodeDetails = useWorkflowEditorStore((state) => state.updateNodeDetails);
  const quickLog = instance.quick_log ?? null;
  const id = useId();
  const [message, setMessage] = useState(quickLog?.message ?? QUICK_LOG_DEFAULT_MESSAGE);
  const data = useWorkflowEditorStore((state) => state.stepData[instance.id]);
  const box = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  // Where the caret was when the box was left, and where it goes after an insert.
  const lastCaret = useRef<number | null>(null);
  const placeCaret = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (placeCaret.current === null) return;
    box.current?.focus();
    box.current?.setSelectionRange(placeCaret.current, placeCaret.current);
    placeCaret.current = null;
  }, [message]);
  const { suggestions, fields, inputFields } = useMemo(
    () =>
      quickLogSuggestions(
        definition,
        data?.output ?? null,
        (key) =>
          t(
            (
              {
                step: "quickLogStep",
                outcome: "quickLogOutcome",
                output: "quickLogOutput",
                input: "quickLogInput",
                error: "quickLogError",
              } as const
            )[key],
          ),
        (token, input) => {
          // Only an output field seen in the step's data, not declared, has no type.
          if (token === null) return t("quickLogFieldUntyped");
          const type = t(`dataType.${plainType(token)}`);
          return input ? t("quickLogInputField", { type }) : t("quickLogField", { type });
        },
      ),
    [definition, data, t],
  );
  const unknown = firstUnknownReference(message, fields, inputFields);
  const insert = (suggestion: Suggestion) => {
    const at = lastCaret.current ?? message.length;
    const next = `${message.slice(0, at)}${suggestion.text}${message.slice(at)}`;
    if (next.length > QUICK_LOG_MESSAGE_MAX) return;
    placeCaret.current = at + suggestion.text.length;
    setMessage(next);
  };
  const [ticked, setTicked] = useState(
    () => new Set(quickLog?.outputs ?? outputs.map((port) => port.id)),
  );
  const chosen = outputs.filter((port) => ticked.has(port.id)).map((port) => port.id);
  // A step with no outputs (a raise, a final output) logs only when it fails.
  const valid = message.trim() !== "" && (outputs.length === 0 || chosen.length > 0);

  const save = () => {
    // Every box ticked is "every output", which also follows an output added later.
    const all = chosen.length === outputs.length;
    updateNodeDetails(instance.id, {
      quick_log: { message, outputs: all ? null : chosen },
    });
    onDone();
  };

  return (
    <div className="space-y-3">
      <p className="text-sm font-medium">{t("quickLogTitle")}</p>
      <div className="space-y-1">
        <div className="flex min-h-6 items-center justify-between gap-2">
          <Label htmlFor={`${id}-message`} className="text-muted-foreground text-xs">
            {t("quickLogMessage")}
          </Label>
          {!readOnly && (
            <InsertValue
              suggestions={suggestions.filter((suggestion) => !suggestion.typedOnly)}
              onPick={insert}
            />
          )}
        </div>
        <TemplateBox
          ref={box}
          id={`${id}-message`}
          multiline
          value={message}
          unknown={unknown}
          stepNames={[]}
          suggestions={suggestions}
          suggestionsLabel={t("quickLogSuggestions")}
          maxLength={QUICK_LOG_MESSAGE_MAX}
          disabled={readOnly}
          invalid={unknown !== null}
          onChange={setMessage}
          onBlur={(event) => {
            lastCaret.current = (event.target as HTMLTextAreaElement).selectionStart;
          }}
        />
      </div>
      {outputs.length === 0 ? (
        <p className="text-muted-foreground text-xs">{t("quickLogNoPorts")}</p>
      ) : (
        <fieldset className="space-y-1.5">
          <legend className="text-muted-foreground mb-1 text-xs">{t("quickLogOutputs")}</legend>
          {outputs.map((port) => (
            <label key={port.id} className="flex items-center gap-2 text-sm">
              <Checkbox
                checked={ticked.has(port.id)}
                disabled={readOnly}
                onCheckedChange={(on) =>
                  setTicked((previous) => {
                    const next = new Set(previous);
                    if (on === true) next.add(port.id);
                    else next.delete(port.id);
                    return next;
                  })
                }
              />
              {port.label}
            </label>
          ))}
          {chosen.length === 0 && !readOnly && (
            <p role="alert" className="text-destructive text-xs">
              {t("quickLogNoOutputs")}
            </p>
          )}
        </fieldset>
      )}
      {!readOnly && (
        <div className="flex justify-end gap-2">
          {quickLog !== null && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                updateNodeDetails(instance.id, { quick_log: null });
                onDone();
              }}
            >
              {t("quickLogRemove")}
            </Button>
          )}
          <Button type="button" size="sm" disabled={!valid} onClick={save}>
            {t("quickLogSave")}
          </Button>
        </div>
      )}
    </div>
  );
}

"use client";

import { useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";

import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Label,
  MoreOptions,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { CodeArea } from "@/components/ui/code-area";
import { JsonView } from "@/components/ui/json-view";
import { JsonFormatButton, JsonProblemMessage } from "@/components/ui/json-problem-message";
import { fieldProblems } from "@/lib/api-error";
import { DIALOG_FORM, DIALOG_SCROLL } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import {
  type FormValue,
  type InputField,
  formValuesFrom,
  isFileField,
  runInputFrom,
} from "@/lib/workflows/input-fields";
import { MAX_PINNED_BYTES, jsonBytes } from "@/lib/workflows/step-data";
import { triggerPin } from "@/lib/workflows/test-input";
import { BY_HAND_TRIGGERS } from "@/lib/workflows/triggers";
import type { JsonSchema } from "@/lib/workflows/types";

import { RunField } from "./run-field";

export interface RunEntry {
  id: string;
  name: string;
  fields: readonly InputField[];
  inputSchema?: JsonSchema | null;
  sample: Record<string, unknown>;
  /** The definition of the entry's trigger. */
  triggerId?: string;
  /** What the entry's trigger handed on in the last test run, when that is known. */
  lastInput?: Record<string, unknown> | null;
  /**
   * Whether the entry's test input is kept for the next test runs; absent when
   * the entry's trigger cannot keep one, which hides the box for it.
   */
  kept?: boolean;
}

interface StartRunDialogProps {
  entries?: readonly RunEntry[];
  liveEntries?: readonly RunEntry[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Whether a published version exists to run for real. */
  canRunLive: boolean;
  /** Whether this caller may test the draft (`workflows:edit`). */
  canTest: boolean;
  /** Published-contract loading or failure does not block independent draft tests. */
  liveNotice?: ReactNode;
  busy?: boolean;
  /** Structured admission refusals stay beside the input until it is edited. */
  error?: unknown;
  onInputChange?: () => void;
  /** What the input starts as - the draft's trigger's shape, for a test run. */
  sampleInput?: Record<string, unknown>;
  /**
   * What the trigger handed on in the last test run. A test run starts from it in
   * place of `sampleInput`; a published run never does. A dialog with `entries`
   * takes each entry's own.
   */
  lastInput?: Record<string, unknown> | null;
  /** The draft trigger's definition, when the dialog has no `entries` to name it. */
  testTriggerId?: string;
  /** The fields the draft's "Manual or API" trigger declares, asked for by name in a test run. */
  testFields?: readonly InputField[];
  /** The fields the published version's trigger declares, asked for in a real run. */
  liveFields?: readonly InputField[];
  testInputSchema?: JsonSchema | null;
  liveInputSchema?: JsonSchema | null;
  /** Whether file fields take files uploaded with the run (#3712), rather than none. */
  uploads?: boolean;
  /** The entry a dialog with `entries` opens on, the first when absent. */
  initialEntryId?: string;
  /**
   * Offer to keep the input of a test run, for the next ones to start with. A
   * dialog with `entries` takes each entry's own `kept`.
   */
  offerKeep?: boolean;
  /** Whether the input is already kept, so the box starts ticked. */
  keepChecked?: boolean;
  /** The draft is saving what the start needs: starting waits for it. */
  waiting?: boolean;
  onStart: (start: {
    mode: "real" | "test";
    input: Record<string, unknown>;
    entry_node_id?: string;
    /** Whether the box to keep the input is ticked; only present where it is offered. */
    keep?: boolean;
    /** The files chosen for file fields, by field name, when the dialog uploads them. */
    files?: Record<string, File[]>;
  }) => void;
}

/** Parse the input box: a JSON object, or the message saying what is wrong. */
export function parseRunInput(text: string): Record<string, unknown> | string {
  if (text.trim() === "") return {};
  try {
    const value: unknown = JSON.parse(text);
    if (typeof value !== "object" || value === null || Array.isArray(value)) return "notObject";
    return value as Record<string, unknown>;
  } catch {
    return "notJson";
  }
}

/**
 * Start a run by hand - of the draft, to try it, or of the published version.
 *
 * The input is what the trigger hands the graph. When the trigger declares
 * fields, each is asked for by name and typed as declared - the version being
 * run decides which; otherwise it is a JSON object, typed the way an API caller
 * would send it, and prefilled in the draft trigger's shape.
 */
export function StartRunDialog({
  open,
  entries: testEntries = [],
  liveEntries = [],
  onOpenChange,
  canRunLive,
  canTest,
  liveNotice,
  busy,
  error,
  onInputChange,
  sampleInput = {},
  lastInput = null,
  testTriggerId,
  testFields = [],
  liveFields = [],
  testInputSchema = null,
  liveInputSchema = null,
  uploads = false,
  initialEntryId,
  offerKeep = false,
  keepChecked = false,
  waiting = false,
  onStart,
}: StartRunDialogProps) {
  const t = useTranslations("pages.workflows");
  const [mode, setMode] = useState<"real" | "test">(canTest ? "test" : "real");
  /** What a mode and entry open with: the last test's input where there is one, else the sample. */
  const seed = (forMode: "real" | "test", first: RunEntry | undefined) => {
    const last =
      forMode === "test" ? (first === undefined ? lastInput : (first.lastInput ?? null)) : null;
    const sample = first?.sample ?? (forMode === "test" ? sampleInput : {});
    const own = first?.fields ?? (forMode === "test" ? testFields : liveFields);
    return {
      text: JSON.stringify(last ?? sample, null, 2),
      values: last === null ? {} : formValuesFrom(own, last),
      keep: first?.kept ?? keepChecked,
    };
  };
  const firstEntry =
    (canTest ? testEntries : liveEntries).find((candidate) => candidate.id === initialEntryId) ??
    (canTest ? testEntries : liveEntries)[0];
  const [initial] = useState(() => seed(mode, firstEntry));
  const [text, setText] = useState(initial.text);
  const [keep, setKeep] = useState(initial.keep);
  // The input to keep is too large to pin; said until the box or the input changes.
  const [oversize, setOversize] = useState(false);
  const tw = useTranslations("workflows");
  const [values, setValues] = useState<Record<string, FormValue>>(initial.values);
  const [files, setFiles] = useState<Record<string, File[]>>({});
  const [tried, setTried] = useState(false);
  const entries = mode === "test" ? testEntries : liveEntries;
  const [entryId, setEntryId] = useState(firstEntry?.id);
  const entry = entries.find((candidate) => candidate.id === entryId) ?? entries[0];
  const fields = entry?.fields ?? (mode === "test" ? testFields : liveFields);
  const inputSchema =
    entry === undefined
      ? mode === "test"
        ? testInputSchema
        : liveInputSchema
      : (entry.inputSchema ?? null);
  const typed = fields.length > 0;
  const parsed = parseRunInput(text);
  const triggerId = entry === undefined ? testTriggerId : entry.triggerId;
  const holdsFiles = fields.some(
    (candidate) => isFileField(candidate) && (files[candidate.name]?.length ?? 0) > 0,
  );
  const offersKeep =
    mode === "test" && (entry === undefined ? offerKeep : entry.kept !== undefined);
  const invalid = !typed && typeof parsed === "string";
  const fromForm = runInputFrom(fields, values, uploads ? files : undefined);
  const problems = tried && "problems" in fromForm ? fromForm.problems : {};
  const refused = fieldProblems(error).filter(
    ({ field }) => field === "input" || field.startsWith("input."),
  );
  const changeOpen = (next: boolean) => {
    if (busy) return;
    if (!next) onInputChange?.();
    onOpenChange(next);
  };

  const submit = () => {
    const keeping = offersKeep ? { keep: keep && !holdsFiles } : {};
    const candidate = typed ? ("input" in fromForm ? fromForm.input : null) : parsed;
    if (
      keeping.keep === true &&
      candidate !== null &&
      typeof candidate !== "string" &&
      jsonBytes(triggerPin(candidate)) > MAX_PINNED_BYTES
    ) {
      setOversize(true);
      return;
    }
    if (typed) {
      setTried(true);
      if ("input" in fromForm)
        onStart({
          mode,
          input: fromForm.input,
          ...(entry ? { entry_node_id: entry.id } : {}),
          ...(uploads ? { files } : {}),
          ...keeping,
        });
    } else if (typeof parsed !== "string") {
      onStart({ mode, input: parsed, ...(entry ? { entry_node_id: entry.id } : {}), ...keeping });
    }
  };

  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogContent data-workflow-fields className={cn(DIALOG_FORM, DIALOG_SCROLL)}>
        <DialogHeader>
          <DialogTitle>{t("startRunTitle")}</DialogTitle>
          <DialogDescription>{t("startRunDescription")}</DialogDescription>
        </DialogHeader>
        {liveNotice}
        <fieldset className="space-y-4" disabled={busy}>
          <div className="space-y-2">
            <Label htmlFor="run-mode">{t("startRunMode")}</Label>
            <Select
              value={mode}
              onValueChange={(value) => {
                onInputChange?.();
                setOversize(false);
                const nextMode = value === "real" ? "real" : "test";
                const first = (nextMode === "test" ? testEntries : liveEntries)[0];
                const next = seed(nextMode, first);
                setMode(nextMode);
                setEntryId(first?.id);
                setValues(next.values);
                setKeep(next.keep);
                setFiles({});
                setTried(false);
                setText(next.text);
              }}
            >
              <SelectTrigger id="run-mode">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {canTest && <SelectItem value="test">{t("modeTest")}</SelectItem>}
                {(canRunLive || mode === "real") && (
                  <SelectItem value="real" disabled={!canRunLive}>
                    {t("modeReal")}
                  </SelectItem>
                )}
              </SelectContent>
            </Select>
          </div>
          {entries.length > 1 && (
            <div className="space-y-2">
              <Label htmlFor="run-entry">{t("startRunEntry")}</Label>
              <Select
                value={entry?.id}
                onValueChange={(id) => {
                  onInputChange?.();
                  setOversize(false);
                  const next = seed(
                    mode,
                    entries.find((candidate) => candidate.id === id),
                  );
                  setEntryId(id);
                  setKeep(next.keep);
                  setValues(next.values);
                  setFiles({});
                  setTried(false);
                  setText(next.text);
                }}
              >
                <SelectTrigger id="run-entry">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {entries.map((candidate) => (
                    <SelectItem key={candidate.id} value={candidate.id}>
                      {candidate.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
          {typed ? (
            <div className="space-y-3">
              {fields.map((field) => (
                <RunField
                  key={`${mode}:${entry?.id ?? ""}:${field.name}`}
                  field={field}
                  showType
                  value={values[field.name]}
                  problem={problems[field.name]}
                  onChange={(value) => {
                    onInputChange?.();
                    setOversize(false);
                    setValues({ ...values, [field.name]: value });
                  }}
                  onFiles={
                    uploads
                      ? (chosen) => {
                          onInputChange?.();
                          setOversize(false);
                          setFiles({ ...files, [field.name]: chosen });
                        }
                      : undefined
                  }
                />
              ))}
            </div>
          ) : (
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-3">
                <Label>{t("startRunInput")}</Label>
                <JsonFormatButton text={text} onFormat={setText} />
              </div>
              {mode === "test" && triggerId !== undefined && BY_HAND_TRIGGERS.has(triggerId) && (
                <p className="text-muted-foreground text-xs">{t("startRunJsonHint")}</p>
              )}
              {inputSchema !== null && (
                <MoreOptions label={t("startRunSchema")}>
                  <JsonView value={inputSchema} />
                </MoreOptions>
              )}
              <CodeArea
                name="input.json"
                aria-label={t("startRunInput")}
                value={text}
                onChange={(next) => {
                  onInputChange?.();
                  setOversize(false);
                  setText(next);
                }}
                invalid={invalid || refused.length > 0}
                describedBy={refused.length > 0 ? "run-input-errors" : undefined}
                className="min-h-40"
              />
              {parsed === "notJson" && <JsonProblemMessage text={text} />}
              {parsed === "notObject" && (
                <p className="text-destructive-ink text-xs">
                  {t("startRunInputInvalid.notObject")}
                </p>
              )}
            </div>
          )}
          {refused.length > 0 && (
            <ul
              id="run-input-errors"
              role="alert"
              className="text-destructive-ink space-y-1 text-xs"
            >
              {refused.map((problem, index) => (
                <li key={index} className="break-words">
                  <code>{problem.field}</code>
                  {": "}
                  {problem.message}
                </li>
              ))}
            </ul>
          )}
          {offersKeep && (
            <div className="flex items-start gap-2">
              <Checkbox
                id="run-keep-input"
                checked={keep && !holdsFiles}
                disabled={holdsFiles}
                onCheckedChange={(next) => {
                  setOversize(false);
                  setKeep(next === true);
                }}
                aria-describedby="run-keep-input-hint"
              />
              <div className="space-y-0.5">
                <Label htmlFor="run-keep-input">{t("startRunKeepInput")}</Label>
                <p id="run-keep-input-hint" className="text-muted-foreground text-xs">
                  {holdsFiles ? t("startRunKeepInputFiles") : t("startRunKeepInputHint")}
                </p>
                {oversize && keep && (
                  <p role="alert" className="text-destructive-ink text-xs">
                    {tw("stepPinTooLarge", { limit: MAX_PINNED_BYTES })}
                  </p>
                )}
              </div>
            </div>
          )}
          {waiting && (
            <p role="status" className="text-muted-foreground text-xs">
              {t("startRunSaving")}
            </p>
          )}
        </fieldset>
        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={() => changeOpen(false)}>
            {t("cancel")}
          </Button>
          <Button
            disabled={invalid || busy || waiting || (mode === "real" && !canRunLive)}
            onClick={submit}
          >
            {t("startRun")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

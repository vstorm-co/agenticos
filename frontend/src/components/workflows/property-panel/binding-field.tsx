"use client";

import { type DragEvent, type ReactNode, useMemo, useState } from "react";
import { Braces, File, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";

import { Input, Label, Textarea } from "@/components/ui";
import { JsonProblemMessage } from "@/components/ui/json-problem-message";
import { SchemaForm } from "@/components/agents/schema-form";
import { availableSourceNodes, isDynamic } from "@/components/workflows/validation";
import { carriesField, droppedField, observedFits } from "@/lib/workflows/field-drag";
import { fieldPathText, parseFieldPath, parseTemplate } from "@/lib/workflows/template-text";
import { plainType } from "@/lib/workflows/plain-types";
import type { Binding, NodeCatalog, Uuid, WorkflowGraph } from "@/lib/workflows/types";

import {
  bindingFor,
  candidateForBinding,
  referenceCandidate,
  isNodeOutput,
  literalBinding,
  literalValueOf,
  nodeOutputBinding,
  sourceCandidates,
} from "./bindings";
import type { SourceCandidate } from "./bindings";
import { DataSourceMenu, sourceText } from "./data-source";
import { nodeNames } from "./problems";
import {
  isRecord,
  labelOf,
  singleFieldSchema,
  takesJson,
  takesText,
  unwrapOptional,
  type Schema,
} from "./schema-model";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";
import { ExpressionInput, expressionPath } from "./expression-input";
import { MessageButtons, editableButtons } from "./message-buttons";
import { TextValueField } from "./text-value-field";

export interface BindingFieldProps {
  /** The node this field belongs to. */
  targetNodeId: Uuid;
  /** The field's `Binding.target_field` — a name, or a JSON-Pointer path for a nested leaf. */
  targetField: string;
  /** The field's name, for its label and its wrapped scalar control. */
  name: string;
  /** The field's leaf schema — its literal control, and the type its sources must match. */
  schema: Schema;
  required: boolean;
  /** The graph's flat binding list. */
  bindings: readonly Binding[];
  /** The whole graph and catalog, for computing reachable, type-compatible sources. */
  graph: WorkflowGraph;
  catalog: NodeCatalog;
  /** A field-scoped validation message, shown in the wrapped control's error slot. */
  error?: string;
  disabled?: boolean;
  onUpsert: (binding: Binding) => void;
  onRemove: (targetNodeId: Uuid, targetField: string) => void;
  /**
   * What the node's configuration holds for a bindable configuration field.
   * A run uses it whenever nothing is bound, so the field shows it as the
   * typed value; editing writes a binding, which takes its place.
   */
  configValue?: unknown;
  /** A typed configuration control, e.g. a table column's option picker. */
  literalControl?: React.ReactNode;
}

/**
 * One binding-aware parameter: a value typed in place, or one an earlier step
 * hands on - with no mode to choose between them, the way n8n's parameters work.
 *
 * Free text (`takesText`) is one box that takes typed text and values from
 * earlier steps together (`TextValueField`). Any other field is its own control
 * - a number, a choice, a switch, JSON - with **Data** beside it, which reads the
 * value from an earlier step instead; the field then shows which step and field
 * it reads, with an x to type a value again. A field dragged from the step
 * dialog's Input pane does the same, and is refused with the reason when it is
 * none of the values the menu would offer.
 *
 * It writes only the flat `bindings` list, never `config`, and reads `config`
 * only as `configValue`, the value a run falls back on. The values
 * offered are every reachable, type-compatible upstream output (rule 4 ∩ rule 3).
 */
export function BindingField({
  targetNodeId,
  targetField,
  name,
  schema,
  required,
  bindings,
  graph,
  catalog,
  error,
  disabled,
  onUpsert,
  onRemove,
  configValue,
  literalControl,
}: BindingFieldProps) {
  const t = useTranslations("workflows");
  // A template or an imported graph may set the value in `config`; blank here,
  // the field hid the URL a request was about to call.
  const binding = useMemo(
    () =>
      bindingFor(bindings, targetNodeId, targetField) ??
      (configValue === undefined
        ? undefined
        : literalBinding(targetNodeId, targetField, configValue)),
    [bindings, targetNodeId, targetField, configValue],
  );
  const label = labelOf(schema, name);
  const own = unwrapOptional(schema);
  const names = useMemo(() => nodeNames(graph, catalog), [graph, catalog]);
  const stepData = useWorkflowEditorStore((s) => s.stepData);
  const candidates = useMemo(
    () =>
      sourceCandidates(
        graph,
        catalog,
        targetNodeId,
        schema,
        binding?.source.kind === "node_output"
          ? { nodeId: binding.source.node_id, path: binding.source.field_path }
          : undefined,
        stepData,
      ),
    [graph, catalog, targetNodeId, schema, binding, stepData],
  );
  const idPrefix = `bind-${targetField.replace(/[^a-zA-Z0-9]+/g, "-")}`;

  const literalValue = literalValueOf(binding);
  const current = candidateForBinding(candidates, binding);
  const bindTo = (candidate: SourceCandidate, extraPath: readonly string[]) =>
    onUpsert(
      nodeOutputBinding(targetNodeId, targetField, candidate.nodeId, candidate.port, [
        ...candidate.fieldPath,
        ...extraPath,
      ]),
    );

  const [dropping, setDropping] = useState(false);
  const [dropProblem, setDropProblem] = useState<string | null>(null);
  const reads = isNodeOutput(binding);
  const fileLiteral = literalValueOf(binding);
  const textual =
    !reads &&
    ((literalControl === undefined && takesText(schema)) || binding?.source.kind === "template");
  const resolve = (nodeId: Uuid, path: string[]) =>
    referenceCandidate(candidates, graph, catalog, targetNodeId, schema, nodeId, path);
  // A typed field consumes the whole value. Text templates keep their own
  // cursor-aware editing, including mixed text and several placeholders.
  const acceptReference = (text: string): boolean => {
    if (disabled || textual || !/^\s*\{\{[^{}]*\}\}\s*$/.test(text)) return false;
    const parsed = parseTemplate(text.trim(), names, (nodeId, path) => {
      const match = resolve(nodeId, path);
      return match
        ? { kind: "node_output", node_id: nodeId, port: match.candidate.port, field_path: path }
        : null;
    });
    if ("unknown" in parsed) {
      setDropProblem(t("templateUnknown", { placeholder: parsed.unknown }));
      return true;
    }
    const source = parsed.parts[0];
    if (source && typeof source !== "string") {
      setDropProblem(null);
      onUpsert({ target_node_id: targetNodeId, target_field: targetField, source });
    }
    return true;
  };
  const drop = (event: DragEvent) => {
    event.preventDefault();
    setDropping(false);
    // Text takes a dropped field as a placeholder instead (`TextValueField`).
    if (disabled || textual) return;
    const field = droppedField(event);
    if (field === null) return;
    const found = resolve(field.nodeId, field.path);
    // A field inside a free-form value has no declared type: the run it came from
    // says what it holds.
    const fits =
      found !== undefined &&
      (found.extraPath.length === 0 || observedFits(own["type"], field.type));
    if (found !== undefined && fits) {
      setDropProblem(null);
      bindTo(found.candidate, found.extraPath);
      return;
    }
    const reachable =
      found !== undefined || availableSourceNodes(graph, catalog, targetNodeId).has(field.nodeId);
    setDropProblem(
      reachable
        ? t("bindingDropIncompatible", { field: field.path.join("."), target: label })
        : t("bindingDropUnreachable"),
    );
  };
  const over = (event: DragEvent) => {
    if (disabled || !carriesField(event)) return;
    event.preventDefault();
    setDropping(true);
  };

  const computed =
    binding?.source.kind === "node_output" && binding.source.expression != null
      ? binding.source
      : undefined;
  const expressionCandidates = useMemo(
    () => (disabled ? [] : sourceCandidates(graph, catalog, targetNodeId, {}, undefined, stepData)),
    [graph, catalog, targetNodeId, stepData, disabled],
  );
  const expressionAction = !disabled && (
    <DataSourceMenu
      expression
      label={t("exprAction", { field: label })}
      names={names}
      candidates={expressionCandidates}
      pressed={computed !== undefined}
      onPick={(candidate) =>
        onUpsert({
          target_node_id: targetNodeId,
          target_field: targetField,
          source: {
            kind: "node_output",
            node_id: candidate.nodeId,
            port: candidate.port,
            field_path: [],
            expression: expressionPath(candidate.fieldPath) || "@",
          },
        })
      }
    />
  );
  const menu = (
    <div className="flex shrink-0 items-center">
      <DataSourceMenu
        candidates={candidates}
        names={names}
        label={t("dataSourceRead", { field: label })}
        pressed={reads}
        current={
          current?.candidate ??
          (binding?.source.kind === "node_output"
            ? {
                nodeId: binding.source.node_id,
                port: binding.source.port,
                fieldPath: binding.source.field_path,
              }
            : undefined)
        }
        onPick={(candidate) => bindTo(candidate, [])}
      />
      {expressionAction}
    </div>
  );
  const description = typeof own["description"] === "string" ? own["description"] : undefined;

  let control: React.ReactNode;
  if (reads) {
    control = (
      <div className="space-y-2">
        <div className="flex min-h-6 items-center justify-between gap-2">
          <Label>
            {label}
            {required && <span className="text-muted-foreground"> *</span>}
          </Label>
          {!disabled && (
            <div className="flex items-center gap-0.5">
              {menu}
              <button
                type="button"
                aria-label={t("dataSourceClear", { field: label })}
                title={t("dataSourceClear", { field: label })}
                onClick={() => onRemove(targetNodeId, targetField)}
                className="text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-ring flex size-6 items-center justify-center rounded-md outline-none focus-visible:ring-2"
              >
                <X aria-hidden="true" className="size-3.5" />
              </button>
            </div>
          )}
        </div>
        {computed && binding ? (
          <ExpressionInput
            label={t("exprFrom", { step: names.get(computed.node_id) ?? computed.node_id })}
            refSource={computed}
            context={{ graph, catalog, bindings, nodeId: targetNodeId }}
            value={computed.expression ?? ""}
            disabled={disabled}
            onChange={(expression) => onUpsert({ ...binding, source: { ...computed, expression } })}
          />
        ) : (
          <>
            <div className="border-border bg-muted/40 flex min-h-9 items-center gap-2 rounded-md border px-3 py-1.5 text-sm">
              <Braces aria-hidden="true" className="text-muted-foreground size-3.5 shrink-0" />
              <span className="truncate">
                {current === undefined
                  ? t("dataSourceGone")
                  : sourceText(current.candidate, names, candidates)}
                {current !== undefined && current.extraPath.length > 0 && (
                  <span className="text-muted-foreground"> › {current.extraPath.join(".")}</span>
                )}
              </span>
              {/* Past a free-form value the type is whatever the run holds there,
              not the value's own, so `body › title` is not called an object. */}
              {current !== undefined && current.extraPath.length === 0 && (
                <span className="text-muted-foreground ml-auto shrink-0 text-xs">
                  {t(`dataType.${plainType(current.candidate.typeToken)}`)}
                </span>
              )}
            </div>
            {current?.candidate.dynamic && (
              <div className="space-y-1">
                <Label htmlFor={`${idPrefix}-path`} className="text-muted-foreground text-xs">
                  {t("bindingPathLabel")}
                </Label>
                <Input
                  // Uncontrolled, so a half-typed path is not written on every key;
                  // keyed so another node's or another source's path starts fresh.
                  key={`${targetNodeId}:${current.candidate.key}`}
                  id={`${idPrefix}-path`}
                  className="font-mono text-base md:text-xs"
                  placeholder={t("bindingPathPlaceholder")}
                  disabled={disabled}
                  defaultValue={fieldPathText(current.extraPath)}
                  onBlur={(event) =>
                    bindTo(
                      current.candidate,
                      parseFieldPath(event.target.value)
                        .map((part) => part.trim())
                        .filter(Boolean),
                    )
                  }
                />
              </div>
            )}
          </>
        )}
        {error !== undefined && <p className="text-destructive-ink text-xs">{error}</p>}
      </div>
    );
  } else if (literalControl !== undefined && !textual) {
    control = (
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">{literalControl}</div>
        {!disabled && menu}
      </div>
    );
  } else if (own["x-workflow-file"] === true) {
    control = (
      <div className="space-y-2">
        <div className="flex items-center justify-between gap-3">
          <Label>
            {label}
            {required && " *"}
          </Label>
          {!disabled && menu}
        </div>
        <div className="bg-muted/20 flex items-start gap-3 rounded-xl border border-dashed p-4">
          <File className="text-muted-foreground mt-0.5 size-5 shrink-0" aria-hidden />
          <p className="text-muted-foreground text-sm">
            {isRecord(fileLiteral) && typeof fileLiteral.file_id === "string"
              ? String(fileLiteral.content_type ?? fileLiteral.file_id)
              : t("fileBindingHint")}
          </p>
        </div>
        {error && (
          <p role="alert" className="text-destructive-ink text-xs">
            {error}
          </p>
        )}
      </div>
    );
  } else if (own["x-widget"] === "message-buttons" && editableButtons(literalValue)) {
    control = (
      <MessageButtons
        items={literalValue}
        disabled={disabled}
        actions={disabled ? undefined : menu}
        error={error}
        onChange={(items) =>
          items.length
            ? onUpsert(literalBinding(targetNodeId, targetField, items))
            : onRemove(targetNodeId, targetField)
        }
      />
    );
  } else if (textual) {
    control = (
      <TextValueField
        expressionAction={expressionAction}
        targetNodeId={targetNodeId}
        targetField={targetField}
        label={label}
        required={required}
        hint={description}
        placeholder={typeof own["x-placeholder"] === "string" ? own["x-placeholder"] : undefined}
        multiline={
          own["x-multiline"] === true ||
          own["x-textarea"] === true ||
          ["prompt", "message", "instructions", "system_prompt", "body"].includes(name)
        }
        binding={binding}
        graph={graph}
        catalog={catalog}
        idPrefix={idPrefix}
        error={error}
        disabled={disabled}
        onUpsert={onUpsert}
        onRemove={onRemove}
      />
    );
  } else {
    control =
      isDynamic(own) || takesJson(schema) ? (
        <JsonLiteral
          key={`${targetNodeId}:${targetField}`}
          id={`${idPrefix}-json`}
          label={label}
          required={required}
          list={own["type"] === "array"}
          value={literalValue}
          error={error}
          disabled={disabled}
          actions={disabled ? undefined : menu}
          onChange={(value) =>
            value === undefined
              ? onRemove(targetNodeId, targetField)
              : onUpsert(literalBinding(targetNodeId, targetField, value))
          }
        />
      ) : (
        <div className={own["type"] === "boolean" ? "flex items-start gap-3" : "relative"}>
          <div className={cn("min-w-0", own["type"] === "boolean" ? "flex-1" : "[&_label]:pr-24")}>
            <SchemaForm
              schema={singleFieldSchema(name, schema, required)}
              value={literalValue === undefined ? {} : { [name]: literalValue }}
              idPrefix={idPrefix}
              disabled={disabled}
              errors={error === undefined ? undefined : { [name]: error }}
              onChange={(next) => {
                const value = next[name];
                if (value === undefined) onRemove(targetNodeId, targetField);
                else onUpsert(literalBinding(targetNodeId, targetField, value));
              }}
            />
          </div>
          {!disabled &&
            (own["type"] === "boolean" ? (
              menu
            ) : (
              <div className="absolute top-0 right-0">{menu}</div>
            ))}
        </div>
      );
  }

  return (
    // Dropping a dragged field is the pointer's shortcut; **Data** is the way a
    // keyboard gets there.
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions
    <div
      className={cn(
        "relative space-y-2 rounded-md",
        dropping && "ring-ring ring-offset-background ring-2 ring-offset-4",
      )}
      data-binding-field={targetField}
      onDragOver={over}
      onDragLeave={() => setDropping(false)}
      onDrop={drop}
      onPaste={(event) => {
        if (!computed && acceptReference(event.clipboardData.getData("text/plain")))
          event.preventDefault();
      }}
      onChangeCapture={(event) => {
        if (
          literalControl !== undefined &&
          event.target instanceof HTMLInputElement &&
          acceptReference(event.target.value)
        )
          event.stopPropagation();
      }}
    >
      {control}
      {dropProblem !== null && <p className="text-destructive-ink text-xs">{dropProblem}</p>}
    </div>
  );
}

/**
 * A value typed as JSON - a free-form one, a record's `values` or an error's
 * `details`, or a list of records - which no generated control can edit. Parsed
 * when the box loses focus; a value that does not parse is reported and not
 * written.
 */
function JsonLiteral({
  id,
  label,
  required,
  list,
  value,
  error,
  disabled,
  onChange,
  actions,
}: {
  actions?: ReactNode;
  id: string;
  label: string;
  required: boolean;
  /** A list is asked for, so the example is one. */
  list: boolean;
  value: unknown;
  error?: string;
  disabled?: boolean;
  onChange: (value: unknown) => void;
}) {
  const t = useTranslations("workflows");
  // The text that did not parse: it is what the message points into.
  const [invalid, setInvalid] = useState<string | null>(null);
  return (
    <div className="space-y-2">
      <div className="flex min-h-6 items-center justify-between gap-2">
        <Label htmlFor={id}>
          {label}
          {required && <span className="text-muted-foreground"> *</span>}
        </Label>
        {actions}
      </div>
      <Textarea
        id={id}
        className="font-mono text-base md:text-xs"
        rows={4}
        disabled={disabled}
        // i18n-exempt: JSON syntax shown as an example, and braces are ICU syntax in the catalog.
        placeholder={list ? '[{"name": "Ada", "score": 90}]' : '{"Score": 100}'}
        defaultValue={value === undefined ? "" : JSON.stringify(value, null, 2)}
        onBlur={(event) => {
          const text = event.target.value.trim();
          if (text === "") {
            setInvalid(null);
            onChange(undefined);
            return;
          }
          try {
            onChange(JSON.parse(text));
            setInvalid(null);
          } catch {
            setInvalid(text);
          }
        }}
      />
      {invalid !== null && (
        <>
          <JsonProblemMessage text={invalid} />
          <p className="text-muted-foreground text-xs">{t("bindingJsonInvalid")}</p>
        </>
      )}
      {error !== undefined && <p className="text-destructive-ink text-xs">{error}</p>}
    </div>
  );
}

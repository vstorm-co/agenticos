"use client";

import { useId, useRef, useState, type ReactNode, type Ref } from "react";
import { useTranslations } from "next-intl";
import { ArrowDownRight, Braces, Code2, Plus, Trash2 } from "lucide-react";

import { Button, Input, Label, NativeSelect } from "@/components/ui";
import { JsonView } from "@/components/ui/json-view";
import { NativeDisclosure } from "@/components/ui/native-disclosure";
import { HIDDEN_CATEGORIES } from "@/components/workflows/node-visuals";
import { useMcpToolSchema } from "@/components/workflows/pickers/mcp-tool-picker";
import { nodeCopyKey } from "@/lib/workflows/node-copy";
import type { NodeCatalog, NodeDefinition } from "@/lib/workflows/types";
import { NodeTile } from "@/components/workflows/node-tile";

import { isPythonConfigInput, isRecord } from "./schema-model";

type Config = Record<string, unknown>;

function properties(schema: NodeDefinition["input_schema"]) {
  return Object.keys(isRecord(schema?.properties) ? schema.properties : {});
}

/** Only published, eligible versions produce callable snippets; obsolete bindings stay visible. */
function boundPythonActions(catalog: NodeCatalog, value: Config) {
  return Object.entries(value).map(([name, raw]) => {
    const binding = isRecord(raw) ? raw : {};
    const action = catalog.items.find(
      (def) =>
        def.python_callable && def.id === binding.type && def.version === (binding.version ?? 1),
    );
    const inputs = properties(action?.input_schema ?? null);
    const configFields = action?.config_schema?.properties;
    const overrides = Object.entries(isRecord(configFields) ? configFields : {})
      .filter(
        ([key, field]) =>
          isRecord(field) && isPythonConfigInput(field, key, action?.input_schema ?? null),
      )
      .map(([key]) => key);
    const parameters = [...inputs, ...overrides].map((field) => `${field}=...`);
    const required = action?.config_schema?.required;
    const defaults = isRecord(binding.config) ? binding.config : {};
    const requiredArgs = overrides.filter(
      (key) => Array.isArray(required) && required.includes(key) && !Object.hasOwn(defaults, key),
    );
    return {
      name,
      binding,
      action,
      overrides: overrides.filter((key) => !requiredArgs.includes(key)),
      requiredArgs,
      signature: `${name}(${parameters.join(", ")})`,
    };
  });
}

type BoundFunction = ReturnType<typeof boundPythonActions>[number];

/** A recorded tool's inner arguments, unlike the workflow action's generic arguments object. */
function McpArguments({ bound, option = false }: { bound: BoundFunction; option?: boolean }) {
  const t = useTranslations("workflows");
  const config = isRecord(bound.binding.config) ? bound.binding.config : {};
  const schema = useMcpToolSchema(
    typeof config.connection_id === "string" ? config.connection_id : null,
    typeof config.tool === "string" ? config.tool : null,
  );
  const fields = properties(schema);
  const requiredNames = schema?.required;
  const required = Array.isArray(requiredNames)
    ? fields.filter((key) => requiredNames.includes(key))
    : [];
  const keys = required.length ? required : fields;
  if (option) {
    const signature =
      keys.length && keys.length <= 8
        ? `${bound.name}(arguments={${keys.map((key) => `${JSON.stringify(key)}: ...`).join(", ")}})`
        : bound.signature;
    return <option value={signature}>{signature}</option>;
  }
  return (
    schema && (
      <NativeDisclosure>
        <summary className="cursor-pointer text-xs">{t("pythonToolArguments")}</summary>
        <JsonView value={schema} />
      </NativeDisclosure>
    )
  );
}

export function pythonCallOptions(catalog: NodeCatalog, value: Config) {
  const manual = boundPythonActions(catalog, value)
    .filter((bound) => bound.action)
    .map((bound) =>
      bound.action?.id === "mcp.call" ? (
        <McpArguments key={bound.name} bound={bound} option />
      ) : (
        <option key={bound.name} value={bound.signature}>
          {bound.signature}
        </option>
      ),
    );
  const direct = catalog.items.flatMap((action) => {
    const name = action.python_name;
    if (!name || Object.hasOwn(value, name) || HIDDEN_CATEGORIES.has(action.category)) return [];
    const input = properties(action.input_schema);
    const config = action.config_schema;
    const fields = isRecord(config?.properties) ? config.properties : {};
    const settings = Object.entries(fields)
      .filter(
        ([key, field]) =>
          isRecord(field) &&
          field["x-internal"] !== true &&
          ((Array.isArray(config?.required) && config.required.includes(key)) ||
            field["x-resource"] !== undefined ||
            isPythonConfigInput(field, key, action.input_schema)),
      )
      .map(([key]) => key);
    const args = [...new Set([...settings, ...input])].map((key) => `${key}=...`);
    const call = `${name}(${args.join(", ")})`;
    return [
      <option key={name} value={call}>
        {call}
      </option>,
    ];
  });
  return [...manual, ...direct];
}

export type ActionEditorSelection = readonly [string | null, (alias: string | null) => void];

/** Explain the actual values and bindings beside the script, without running it. */
export function PythonActionsGuide({
  catalog,
  value,
  argKeys,
}: {
  catalog: NodeCatalog;
  value: Config;
  argKeys: readonly string[];
}) {
  const t = useTranslations("workflows");
  const functions = boundPythonActions(catalog, value).filter((bound) => bound.action);
  const firstFunction = functions[0];
  return (
    <div className="bg-muted/30 space-y-2 rounded-md border p-3 text-xs">
      <div className="flex items-start gap-2">
        <Braces className="text-muted-foreground mt-0.5 size-3.5 shrink-0" aria-hidden />
        <p className="min-w-0 break-words">
          {t("pythonInputGuide", {
            keys: argKeys.length ? argKeys.join(", ") : t("pythonInputUnbound"),
          })}
        </p>
      </div>
      <div className="flex items-start gap-2">
        <Code2 className="text-muted-foreground mt-0.5 size-3.5 shrink-0" aria-hidden />
        <p className="min-w-0 break-words">
          {functions.length
            ? t("pythonFunctionsGuide", { names: functions.map((bound) => bound.name).join(", ") })
            : t("pythonWorkflowToolsHint")}
        </p>
      </div>
      <div className="flex items-start gap-2">
        <ArrowDownRight className="text-muted-foreground mt-0.5 size-3.5 shrink-0" aria-hidden />
        <p>{t("pythonOutputGuide")}</p>
      </div>
      <NativeDisclosure className="border-foreground/8 border-t pt-2">
        <summary className="text-muted-foreground touch:min-h-10 min-h-6 cursor-pointer">
          {t("pythonExampleGuide")}
        </summary>
        <div className="space-y-2 pt-2">
          <p className="text-muted-foreground">{t("pythonCallGuide")}</p>
          <pre className="rounded border p-2 font-mono text-[11px] break-all whitespace-pre-wrap">
            <code>
              {firstFunction
                ? `result = ${firstFunction.signature}\nresult`
                : "result = args\nresult"}
            </code>
          </pre>
          <p className="text-muted-foreground">{t("pythonExamplePlaceholders")}</p>
        </div>
      </NativeDisclosure>
    </div>
  );
}

function NewFunctionBinding({
  actions,
  schema,
  bindings,
  onBind,
}: {
  actions: readonly NodeDefinition[];
  schema: Config;
  bindings: Config;
  onBind: (name: string, action: NodeDefinition) => void;
}) {
  const t = useTranslations("workflows");
  const actionId = useId();
  const nameId = useId();
  const nameErrorId = useId();
  const [selection, setSelection] = useState("");
  const [name, setName] = useState("");
  const actionKey = (action: NodeDefinition) => `${action.id}@${action.version}`;
  const selected = actions.find((action) => actionKey(action) === selection);
  const propertyNames = schema.propertyNames;
  const forbidden =
    isRecord(propertyNames) && isRecord(propertyNames.not) ? propertyNames.not.enum : undefined;
  const reservedNames = Array.isArray(forbidden) ? forbidden : [];
  const valid = (alias: string) =>
    /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(alias) &&
    // Generated calls must keep their names when a new binding is added.
    !/^(workflow|step|mcp)__/.test(alias) &&
    !reservedNames.includes(alias) &&
    !Object.hasOwn(bindings, alias);

  function select(key: string) {
    setSelection(key);
    const action = actions.find((candidate) => actionKey(candidate) === key);
    if (!action) return;
    const stem = nodeCopyKey(action.id).slice(0, 60);
    const base = /^[a-z]/.test(stem) ? stem : "action";
    let candidate = base;
    for (let suffix = 2; !valid(candidate); suffix += 1) candidate = `${base}_${suffix}`;
    setName(candidate);
  }

  const validName = valid(name);
  const showNameError = name !== "" && !validName;
  return (
    <div className="space-y-2 rounded-md border p-3">
      <Label htmlFor={actionId}>{t("pythonActionToBind")}</Label>
      <NativeSelect
        id={actionId}
        value={selection}
        onChange={(event) => select(event.target.value)}
      >
        <option value="">{t("pythonSelectAction")}</option>
        {actions.map((action) => (
          <option key={actionKey(action)} value={actionKey(action)}>
            {action.name} · {actionKey(action)}
          </option>
        ))}
      </NativeSelect>
      {selected && (
        <>
          <Label htmlFor={nameId}>{t("pythonFunctionName")}</Label>
          <Input
            id={nameId}
            value={name}
            maxLength={64}
            autoComplete="off"
            spellCheck={false}
            aria-invalid={!validName}
            aria-describedby={showNameError ? nameErrorId : undefined}
            onChange={(event) => setName(event.target.value)}
          />
          {showNameError && (
            <p id={nameErrorId} className="text-destructive text-xs">
              {t("pythonInvalidName")}
            </p>
          )}
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!validName}
            onClick={() => onBind(name, selected)}
          >
            {t("pythonAddBinding")}
          </Button>
        </>
      )}
    </div>
  );
}

function BoundActionRow({
  bound,
  expanded,
  disabled,
  headerRef,
  onToggle,
  onRemove,
  renderConfig,
}: {
  bound: BoundFunction;
  expanded: boolean;
  disabled?: boolean;
  headerRef: Ref<HTMLButtonElement>;
  onToggle: () => void;
  onRemove: () => void;
  renderConfig: (action: NodeDefinition, config: Config) => ReactNode;
}) {
  const t = useTranslations("workflows");
  const { name, binding, action, signature } = bound;
  const outputKeys = properties(action?.output_schema ?? null);
  return (
    <div className="space-y-2 rounded-md border p-3">
      <div className="flex items-center gap-2">
        {action && (
          <NodeTile
            definitionId={action.id}
            category={action.category}
            className="size-8 rounded-md"
            iconClassName="size-4"
          />
        )}
        <button
          type="button"
          data-action-header={name}
          ref={headerRef}
          aria-expanded={expanded}
          onClick={onToggle}
          className="min-w-0 flex-1 text-left"
        >
          <code className="break-all">{signature}</code>
          <span className="text-muted-foreground block text-xs">
            {action?.name ?? t("pythonActionUnavailable")}
          </span>
        </button>
        <Button
          type="button"
          aria-label={t("pythonRemoveAction", { name })}
          variant="ghost"
          size="icon-sm"
          disabled={disabled}
          onClick={onRemove}
        >
          <Trash2 />
        </Button>
      </div>
      {expanded && action && (
        <>
          <p className="text-muted-foreground text-xs leading-relaxed">{action.description}</p>
          {bound.requiredArgs.length > 0 && (
            <p className="text-muted-foreground text-xs">
              {t("pythonRequiredConfigArgs", { fields: bound.requiredArgs.join(", ") })}
            </p>
          )}
          {bound.overrides.length > 0 && (
            <p className="text-muted-foreground text-xs">
              {t("pythonOverrideFields", { fields: bound.overrides.join(", ") })}
            </p>
          )}
          {outputKeys.length > 0 && (
            <p className="text-muted-foreground text-xs">
              {t("pythonResultFields", { fields: outputKeys.join(", ") })}
            </p>
          )}
          {action.id === "mcp.call" && <McpArguments bound={bound} />}
          {action.config_schema &&
            renderConfig(action, isRecord(binding.config) ? binding.config : {})}
        </>
      )}
    </div>
  );
}

/** Create and edit the fixed action settings used by this step's Python functions. */
export function PythonActions({
  catalog,
  schema,
  value,
  disabled,
  onChange,
  renderConfig,
  editingAction,
}: {
  catalog: NodeCatalog;
  schema: Config;
  editingAction?: ActionEditorSelection;
  value: Config;
  disabled?: boolean;
  onChange: (value: Config) => void;
  renderConfig: (
    alias: string,
    definition: NodeDefinition,
    config: Config,
    change: (config: Config) => void,
  ) => ReactNode;
}) {
  const t = useTranslations("workflows");
  const [adding, setAdding] = useState(false);
  const pendingFocus = useRef<string | null>(null);
  const ownSelection = useState<string | null>(null);
  const [editing, setEditing] = editingAction ?? ownSelection;
  const available = catalog.items.filter(
    (action) => action.python_callable && !HIDDEN_CATEGORIES.has(action.category),
  );
  const count = Object.keys(value).length;
  const canAdd = !disabled && available.length > 0;
  const atLimit = typeof schema.maxProperties === "number" && count >= schema.maxProperties;
  if (!canAdd && count === 0) return null;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-medium">{t("pythonActions")}</p>
        {canAdd && (
          <Button
            type="button"
            size="sm"
            variant="outline"
            data-tour={atLimit ? undefined : "workflow-python-bind-function"}
            aria-expanded={adding && !atLimit}
            disabled={atLimit}
            onClick={() => setAdding(!adding)}
          >
            <Plus aria-hidden />
            {t("pythonBindFunction")}
          </Button>
        )}
      </div>
      {canAdd && adding && !atLimit && (
        <NewFunctionBinding
          actions={available}
          schema={schema}
          bindings={value}
          onBind={(name, action) => {
            pendingFocus.current = name;
            onChange({
              [name]: { type: action.id, version: action.version, config: {} },
              ...value,
            });
            setEditing(name);
            setAdding(false);
          }}
        />
      )}
      {boundPythonActions(catalog, value).map((bound) => {
        const { name, binding } = bound;
        const expanded = editing === name;
        return (
          <BoundActionRow
            key={name}
            bound={bound}
            expanded={expanded}
            disabled={disabled}
            headerRef={(button) => {
              if (button !== null && pendingFocus.current === name) {
                pendingFocus.current = null;
                button.focus();
              }
            }}
            onToggle={() => setEditing(expanded ? null : name)}
            onRemove={() => {
              const next = { ...value };
              delete next[name];
              onChange(next);
            }}
            renderConfig={(action, config) =>
              renderConfig(name, action, config, (next) =>
                onChange({ ...value, [name]: { ...binding, config: next } }),
              )
            }
          />
        );
      })}
    </div>
  );
}

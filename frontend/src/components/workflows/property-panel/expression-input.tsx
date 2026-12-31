"use client";

import { useEffect, useId, useRef, useState, type FocusEvent } from "react";
import { useTranslations } from "next-intl";
import { Input, Label } from "@/components/ui";
import { checkExpression } from "@/lib/workflows/workflows-api";
import type {
  Binding,
  NodeCatalog,
  NodeOutputRef,
  Uuid,
  WorkflowGraph,
} from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";
import { outputFieldPaths } from "./bindings";
import { seenPaths } from "./output-sample";

type Root = "source" | "item" | "value";

export function expressionPath(path: readonly string[]): string {
  return path.reduce((text, key) => {
    if (/^(0|[1-9]\d*)$/.test(key)) return text + "[" + key + "]";
    const field = /^[a-zA-Z_]\w*$/.test(key) ? key : JSON.stringify(key);
    return text ? text + "." + field : field;
  }, "");
}

function lookup(value: unknown, path: readonly string[]) {
  let current = value;
  for (const key of path) {
    if (typeof current !== "object" || current === null || !Object.hasOwn(current, key))
      return undefined;
    current = Reflect.get(current, key);
  }
  return current;
}

export function expressionFields(
  graph: WorkflowGraph,
  catalog: NodeCatalog,
  ref: NodeOutputRef,
  output: unknown,
  root?: Root,
) {
  const instance = graph.nodes.find((node) => node.id === ref.node_id);
  const def = catalog.items.find(
    (entry) =>
      entry.id === instance?.definition_id && entry.version === instance.definition_version,
  );
  const prefix = [...ref.field_path, ...(root === "item" ? ["0"] : [])];
  const sample = lookup(instance?.pinned_output ?? output, prefix);
  const result = new Map<string, string | undefined>();
  if (root) result.set(root, undefined);
  if (root === "item") result.set("index", undefined);
  const full = (path: string[]) => expressionPath(root ? [root, ...path] : path);
  if (def) {
    for (const path of outputFieldPaths(def, ref.port)) {
      if (path.length > prefix.length && prefix.every((key, index) => key === path[index]))
        result.set(full(path.slice(prefix.length)), undefined);
    }
  }
  for (const { path, type } of seenPaths(sample)) {
    const value = lookup(sample, path);
    result.set(
      full(path),
      value !== null && typeof value === "object" ? type : String(value).slice(0, 160),
    );
  }
  return result;
}

export function ExpressionInput({
  root,
  context,
  refSource,
  id,
  label,
  value,
  disabled,
  onChange,
}: {
  root?: Root;
  context: {
    graph: WorkflowGraph;
    catalog: NodeCatalog;
    bindings: readonly Binding[];
    nodeId: Uuid;
  };
  refSource?: NodeOutputRef;
  id?: string;
  label?: string;
  value: string;
  disabled?: boolean;
  onChange: (value: string) => void;
}) {
  const t = useTranslations("workflows");
  const fieldId = useId();
  const { nodeId, bindings, graph, catalog } = context;
  const bound =
    refSource ??
    bindings.find(
      (b) => b.target_node_id === nodeId && b.target_field === (root === "item" ? "items" : root),
    )?.source;
  const ref = bound?.kind === "node_output" ? bound : undefined;
  const sample = useWorkflowEditorStore((s) => (ref ? s.stepData[ref.node_id]?.output : undefined));
  const fields = ref
    ? expressionFields(graph, catalog, ref, sample, root)
    : new Map<string, string | undefined>();
  if (root && !fields.has(root)) fields.set(root, undefined);
  if (root === "item") fields.set("index", undefined);
  const [focused, setFocused] = useState(false);
  const group = useRef<HTMLDivElement>(null);
  function blur(event: FocusEvent<HTMLElement>) {
    if (!group.current?.contains(event.relatedTarget)) setFocused(false);
  }
  const [result, setResult] = useState<{ input: string; error: string | null }>();
  const unavailable = t("exprUnavailable");
  useEffect(() => {
    if (!value.trim() || disabled) return;
    let current = true;
    const timer = setTimeout(() => {
      void checkExpression(value).then(
        ({ error }) => {
          if (current) setResult({ input: value, error });
        },
        () => {
          if (current) setResult({ input: value, error: unavailable });
        },
      );
    }, 350);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [value, disabled, unavailable]);
  const error = result?.input === value ? result.error : null;
  const last = value.match(/[A-Za-z_]\w*(?:\[\d+\]|\.\w*)*$/)?.[0] ?? "";
  const matches =
    focused && last
      ? Array.from(fields.keys())
          .filter((key) => key !== last && key.startsWith(last))
          .slice(0, 8)
      : [];
  const tokens = Array.from(
    new Set(
      Array.from(value.matchAll(/\b[A-Za-z_]\w*(?:\[\d+\]|\.\w+)*/g), (match) => match[0]).filter(
        (token) => fields.has(token) || token.includes(".") || token.includes("["),
      ),
    ),
  );
  return (
    <div role="group" className="space-y-2" ref={group}>
      {label && <Label htmlFor={id ?? fieldId}>{label}</Label>}
      <Input
        id={id ?? fieldId}
        className="font-mono text-base md:text-xs"
        aria-describedby={fieldId + "-help"}
        aria-invalid={Boolean(error)}
        value={value}
        disabled={disabled}
        onFocus={() => setFocused(true)}
        onBlur={blur}
        onChange={(event) => onChange(event.target.value)}
      />
      <div id={fieldId + "-help"} className="text-muted-foreground text-xs">
        {root
          ? t("exprRoot", { first: "[0]", root: root === "item" ? "item, index" : root })
          : t("exprOutput")}
        {root && /(^|[\s(,])@(?=$|[\s).,[])/.test(value) && (
          <p className="text-foreground">{t("exprWrapper", { root })}</p>
        )}
      </div>
      {matches.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {matches.map((path) => (
            <button
              type="button"
              className="bg-muted hover:bg-accent max-w-full truncate rounded px-1.5 py-1 font-mono text-xs"
              key={path}
              title={fields.get(path)}
              onBlur={blur}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => onChange(value.slice(0, -last.length) + path)}
            >
              {path}
            </button>
          ))}
        </div>
      )}
      {tokens.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {tokens.map((token) => (
            <code
              key={token}
              title={fields.get(token) ?? (fields.has(token) ? undefined : t("exprUnknown"))}
              className={
                fields.has(token)
                  ? "text-foreground text-xs break-all"
                  : "text-muted-foreground text-xs break-all underline decoration-dotted"
              }
            >
              {token}
            </code>
          ))}
        </div>
      )}
      {error && (
        <p role="alert" className="text-destructive-ink text-xs">
          {error}
        </p>
      )}
    </div>
  );
}

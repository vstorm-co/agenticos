import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Binding, NodeDefinition } from "@/lib/workflows/types";
import {
  DEBUG_ECHO,
  echo,
  edge,
  graph,
  makeCatalog,
  makeDefinition,
  port,
  node,
} from "@/components/workflows/validation/fixtures";

import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";
import { DataView } from "../node-editor/data-view";
import { NodeForm } from "./node-form";
import type { Schema } from "./schema-model";

// The resource pickers are covered in their own suite; here they stand in as
// simple controls so the form's wiring — which picker, and what it writes — is
// what is under test.
vi.mock("@/components/workflows/agent-step/agent-source-field", () => ({
  AgentSourceField: ({
    config,
    error,
    onChange,
  }: {
    config: Record<string, unknown>;
    error?: string;
    onChange: (next: Record<string, unknown>) => void;
  }) => (
    <div>
      <span>{`agent-source:${JSON.stringify(config)}:${error ?? ""}`}</span>
      <button
        type="button"
        aria-label="go-catalog"
        onClick={() => onChange({ agent: { agent_id: "a", version_id: "v" } })}
      />
    </div>
  ),
}));

vi.mock("@/components/orgs/group-picker", () => ({
  GroupPicker: ({
    selected,
    onChange,
  }: {
    selected: string[];
    onChange: (ids: string[]) => void;
  }) => (
    <div>
      <span>{`approval-groups:${selected.join(",")}`}</span>
      <button
        type="button"
        aria-label="pick-approval-group"
        onClick={() => onChange(["engineering"])}
      />
    </div>
  ),
}));

const mcpTool = vi.hoisted(() => ({ schema: null as Record<string, unknown> | null }));

vi.mock("@/components/workflows/pickers/mcp-tool-picker", () => ({
  useMcpToolSchema: () => mcpTool.schema,
  McpToolField: ({
    connectionId,
    tool,
    toolError,
    onChange,
  }: {
    connectionId: string | null;
    tool: string | null;
    toolError?: string;
    onChange: (next: { connectionId: string | null; tool: string | null }) => void;
  }) => (
    <div>
      <span>{`mcp-tool:${connectionId}:${tool}:${toolError ?? ""}`}</span>
      <button
        type="button"
        aria-label="pick-tool"
        onClick={() => onChange({ connectionId: "c1", tool: "find" })}
      />
      <button
        type="button"
        aria-label="clear-server"
        onClick={() => onChange({ connectionId: null, tool: null })}
      />
    </div>
  ),
  McpConnectionPicker: ({ onChange }: { onChange: (next: string | null) => void }) => (
    <div>
      <button type="button" aria-label="pick-server" onClick={() => onChange("c2")} />
      <button type="button" aria-label="unpick-server" onClick={() => onChange(null)} />
    </div>
  ),
}));

vi.mock("@/components/workflows/pickers", () => ({
  ChannelBotPicker: ({
    value,
    onChange,
  }: {
    value: string | null;
    onChange: (v: unknown) => void;
  }) => (
    <div>
      <button type="button" aria-label="set-bot" onClick={() => onChange("bot-1")} />
      <button type="button" aria-label="clear-bot" onClick={() => onChange(null)} />
      <span>{value ?? "bot-none"}</span>
    </div>
  ),
  WorkflowPicker: ({
    value,
    onChange,
  }: {
    value: string | null;
    onChange: (v: unknown) => void;
  }) => (
    <div>
      <button type="button" aria-label="set-workflow" onClick={() => onChange("wf-1")} />
      <button type="button" aria-label="clear-workflow" onClick={() => onChange(null)} />
      <span>{value ?? "workflow-none"}</span>
    </div>
  ),
  SandboxConnectionPicker: ({
    value,
    onChange,
  }: {
    value: string | null;
    onChange: (v: unknown) => void;
  }) => (
    <div>
      <button type="button" aria-label="set-host" onClick={() => onChange("host-1")} />
      <button type="button" aria-label="default-host" onClick={() => onChange(null)} />
      <span>{value ?? "host-default"}</span>
    </div>
  ),
  AgentVersionPicker: ({
    value,
    onChange,
    error,
  }: {
    value: { agent_id: string | null };
    onChange: (v: unknown) => void;
    error?: string;
  }) => (
    <div>
      <button
        type="button"
        aria-label="set-agent"
        onClick={() => onChange({ agent_id: "ag", version_id: "v" })}
      />
      <span>{value.agent_id ?? "agent-none"}</span>
      <span data-testid="agent-pin">{JSON.stringify(value)}</span>
      {error !== undefined && <span>{error}</span>}
    </div>
  ),
  TableColumnPicker: ({
    value,
    onChange,
    pinsColumns,
    requiresReview,
  }: {
    value: unknown;
    onChange: (v: unknown) => void;
    pinsColumns: boolean;
    requiresReview?: boolean;
  }) => (
    <div>
      {pinsColumns && <span>pins-columns</span>}
      <button
        type="button"
        aria-label="set-table"
        data-requires-review={requiresReview}
        onClick={() =>
          onChange({ kind: "table", table_id: "t", column_ids: null, schema_version: 1 })
        }
      />
      <button type="button" aria-label="clear-table" onClick={() => onChange(null)} />
      <span>{value === null ? "table-none" : "table-set"}</span>
      {(value as { column_ids?: unknown } | null)?.column_ids === null && <span>columns-all</span>}
    </div>
  ),
  SecretPicker: ({
    value,
    onChange,
    kind,
    label,
  }: {
    value: string | null;
    onChange: (v: unknown) => void;
    kind?: string;
    label?: string;
  }) => (
    <div>
      <span>{`picker-label:${label ?? "own"}`}</span>
      <button type="button" aria-label="set-secret" onClick={() => onChange("sec")} />
      <button type="button" aria-label="clear-secret" onClick={() => onChange(null)} />
      <span>{value ?? "secret-none"}</span>
      <span>{`secret-kind:${kind ?? "any"}`}</span>
    </div>
  ),
  CollectionPicker: ({
    collections,
    selectedIds,
    onToggle,
    excludeAppScoped,
  }: {
    collections: { id: string }[];
    selectedIds: string[];
    onToggle: (id: string) => void;
    excludeAppScoped?: boolean;
  }) => (
    <div>
      <button type="button" aria-label="toggle-kb-a" onClick={() => onToggle("kb-a")} />
      <span>{`collections:${selectedIds.join(",") || "none"}`}</span>
      <span>{`offered:${collections.map((kb) => kb.id).join(",") || "none"}`}</span>
      <span>{`app-scoped:${excludeAppScoped ? "left out" : "offered"}`}</span>
    </div>
  ),
}));

vi.mock("@/components/workflows/property-panel/curl-import", () => ({
  CurlImport: () => <button type="button">Import cURL</button>,
}));
vi.mock("@/components/orgs/member-picker", () => ({
  MemberPicker: ({
    selected,
    onToggle,
    label,
  }: {
    selected: string[];
    onToggle: (id: string) => void;
    label: (count: number) => string;
  }) => (
    <div>
      <button type="button" aria-label="toggle-member-u1" onClick={() => onToggle("u1")} />
      <span>{label(selected.length)}</span>
    </div>
  ),
}));

const permission = vi.hoisted(() => ({ canManage: true }));
const tableColumns = vi.hoisted(() => ({
  columns: [
    {
      id: "name-col",
      label: "Full name",
      type: "text",
      archived: false,
      nullable: true,
      default: null,
    },
    { id: "computed", label: "Computed", type: "formula", archived: false },
  ] as Record<string, unknown>[],
}));
const initialColumns = tableColumns.columns;
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: () => permission.canManage }),
  useWorkflowTable: () => ({ table: { columns: tableColumns.columns } }),
  useKnowledgeBases: () => ({
    kbs: [
      { id: "kb-a", archived_at: null },
      { id: "kb-b", archived_at: "2026-11-30T00:00:00Z" },
      { id: "kb-old", archived_at: "2026-11-30T00:00:00Z" },
    ],
  }),
  useMembers: () => ({ members: [] }),
  useModelProviders: () => ({ profiles: [], profilesStatus: "loaded" }),
}));
vi.mock("@/components/agents/model-profile-picker", () => ({
  ModelProfilePicker: ({
    value,
    onChange,
    allowAdd,
  }: {
    value: string | null;
    onChange: (id: string | null) => void;
    allowAdd: boolean;
  }) => (
    <div data-testid="model-picker" data-allow-add={allowAdd}>
      <span>{`model:${value}`}</span>
      <button type="button" onClick={() => onChange("m1")}>
        pick-model
      </button>
      <button type="button" onClick={() => onChange(null)}>
        clear-model
      </button>
    </div>
  ),
}));

const CONFIG_SCHEMA: Schema = {
  type: "object",
  properties: {
    message: { type: "string", title: "Message" },
    agent: { "x-resource": "agent", title: "Agent" },
    secret: { "x-resource": "secret", title: "Secret" },
    table: { "x-resource": "table", title: "Table" },
    credential: { "x-resource": "secret", "x-secret-kind": "http_credential", title: "Credential" },
    collections: { "x-resource": "collection", title: "Collections" },
    recipients: { "x-resource": "member", title: "Recipients" },
    dynamic: { type: "string", "x-bindable": true, title: "Dynamic" },
    nested: {
      type: "object",
      title: "Nested",
      properties: { inner: { type: "string", title: "Inner" } },
    },
    mappings: {
      type: "array",
      title: "Mappings",
      items: {
        type: "object",
        title: "Row",
        properties: {
          column: { type: "string", title: "Column" },
          value: { type: "string", "x-bindable": true, title: "Value" },
        },
      },
    },
    result: {
      title: "Result",
      oneOf: [
        {
          type: "object",
          title: "Text",
          properties: { kind: { const: "text" }, text: { type: "string", title: "Text field" } },
        },
        {
          type: "object",
          title: "Number",
          properties: { kind: { const: "number" }, num: { type: "integer", title: "Num" } },
        },
      ],
    },
  },
};

const INPUT_SCHEMA: Schema = {
  type: "object",
  properties: {
    in_scalar: { type: "string", title: "In scalar" },
    in_group: {
      type: "object",
      title: "Group",
      properties: { g: { type: "string", title: "G" } },
    },
  },
};

const definition = makeDefinition({
  id: "test.node",
  name: "Test",
  config_schema: CONFIG_SCHEMA,
  input_schema: INPUT_SCHEMA,
});

function renderForm(
  options: {
    config?: Record<string, unknown>;
    bindings?: Binding[];
    errors?: Map<string, string>;
    definition?: NodeDefinition;
    catalogEntries?: NodeDefinition[];
    disabled?: boolean;
    /** Leave the optional settings folded, as a step first opens. */
    folded?: boolean;
  } = {},
) {
  const def = options.definition ?? definition;
  const instance = node("N", def.id, options.config ?? {});
  const bindings = options.bindings ?? [];
  const workflow = graph({ entry: "N", nodes: [instance], bindings });
  const updateNodeConfig = vi.fn();
  const upsertBinding = vi.fn();
  const removeBinding = vi.fn();
  render(
    <NodeForm
      definition={def}
      node={instance}
      graph={workflow}
      catalog={makeCatalog([def, ...(options.catalogEntries ?? [])])}
      bindings={bindings}
      errors={options.errors ?? new Map()}
      disabled={options.disabled}
      updateNodeConfig={updateNodeConfig}
      upsertBinding={upsertBinding}
      removeBinding={removeBinding}
    />,
  );
  // Every field these tests read: the optional ones wait under "More options".
  const more = screen.queryByRole("button", { name: /more option/ });
  if (!options.folded && more !== null) fireEvent.click(more);
  return { updateNodeConfig, upsertBinding, removeBinding };
}

describe("NodeForm sections", () => {
  it("binds a file as one object rather than asking for its metadata", () => {
    renderForm({
      definition: makeDefinition({
        id: "convert.json_to_csv",
        input_schema: {
          type: "object",
          properties: { file: { $ref: "#/$defs/FileRef" } },
          required: ["file"],
          $defs: {
            FileRef: {
              type: "object",
              properties: {
                file_id: { type: "string" },
                content_type: { type: "string" },
                byte_size: { type: "integer" },
              },
              required: ["file_id", "content_type", "byte_size"],
            },
          },
        },
      }),
    });
    expect(screen.getByText(/type and size are included automatically/)).toBeVisible();
    expect(screen.queryByLabelText(/File ID/)).toBeNull();
    expect(screen.queryByLabelText(/Byte size/)).toBeNull();
  });

  it("lists the list a step works on first, then its settings, then what else it reads", () => {
    const filter = makeDefinition({
      id: "data.filter",
      config_schema: {
        type: "object",
        properties: { match_mode: { type: "string", title: "Match Mode" } },
        required: ["match_mode"],
      } as Schema,
      input_schema: {
        type: "object",
        properties: { label: { type: "string" }, items: { type: "array", items: {} } },
        required: ["label", "items"],
      } as Schema,
    });
    renderForm({ definition: filter });

    const labels = Array.from(document.querySelectorAll("label")).map((label) =>
      label.textContent?.replaceAll("*", "").trim(),
    );
    expect(labels.filter((text) => ["Items", "Match mode", "Label"].includes(text ?? ""))).toEqual([
      "Items",
      "Match mode",
      "Label",
    ]);
    expect(screen.queryByText("Settings")).toBeNull();
  });

  it("builds a condition from rows where the step evaluates one", async () => {
    const filter = makeDefinition({
      id: "data.filter",
      config_schema: {
        type: "object",
        properties: {
          condition: { type: "string", title: "Condition", "x-condition": "item" },
        },
        required: ["condition"],
      } as Schema,
    });
    const { updateNodeConfig } = renderForm({ definition: filter });
    expect(screen.getByRole("button", { name: "Add a condition" })).toBeTruthy();
    await userEvent.type(screen.getByLabelText("Field of condition 1"), "ok");
    await userEvent.click(screen.getByRole("combobox", { name: "Check of condition 1" }));
    await userEvent.click(screen.getByRole("option", { name: "is not empty" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { condition: "item.ok" });
  });

  it("writes a custom condition with the value root", () => {
    const { updateNodeConfig } = renderForm({
      definition: makeDefinition({
        id: "logic.if",
        config_schema: {
          type: "object",
          properties: { condition: { title: "Condition", type: "string", "x-condition": "value" } },
          required: ["condition"],
        },
      }),
      config: { condition: "length(value) + 1" },
    });
    fireEvent.change(screen.getByRole("textbox", { name: /^Condition/ }), {
      target: { value: "length(value) + 2" },
    });
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { condition: "length(value) + 2" });
  });
  it("draws a merge's own panel in place of its raw config", () => {
    renderForm({
      definition: makeDefinition({ id: "logic.merge", kind: "control" }),
    });
    expect(screen.getByLabelText("The branch that ran")).toBeChecked();
  });

  it("says a Data step's value is set once, and takes it as JSON", () => {
    const { upsertBinding } = renderForm({
      definition: makeDefinition({
        id: "data.value",
        input_schema: {
          type: "object",
          properties: { value: { title: "Value" } },
          required: ["value"],
        } as Schema,
      }),
      folded: true,
    });
    expect(screen.getByText(/Set once per run and never overwritten/)).toBeVisible();
    const field = screen.getByRole("textbox", { name: /^Value/ });
    fireEvent.change(field, { target: { value: '{"limit": 10, "tags": ["a"]}' } });
    fireEvent.blur(field);
    expect(upsertBinding).toHaveBeenLastCalledWith(
      expect.objectContaining({
        target_node_id: "N",
        target_field: "value",
        source: { kind: "literal", value: { limit: 10, tags: ["a"] } },
      }),
    );
  });

  it("shows an empty message when a node has no fields", () => {
    renderForm({ definition: makeDefinition({ id: "bare" }) });
    expect(screen.getByText("This node has no configurable fields.")).toBeVisible();
  });

  it("says how a trigger with nothing to set starts a run, in place of the empty message", () => {
    renderForm({ definition: makeDefinition({ id: "trigger.manual", category: "triggers" }) });
    expect(screen.getByText(/Start it with Run/)).toBeVisible();
  });

  it("edits an agent step's answer shape as the Builder edits an agent's own", async () => {
    const agentRun = makeDefinition({
      id: "agent.run",
      config_schema: {
        type: "object",
        properties: { structured_output_schema: { type: "object" } },
      } as Schema,
    });
    const shaped = { type: "object", properties: { score: { type: "integer" } }, required: [] };
    const { updateNodeConfig } = renderForm({
      definition: agentRun,
      config: { structured_output_schema: shaped },
    });
    expect(screen.getByDisplayValue("score")).toBeVisible();

    await userEvent.click(screen.getByRole("combobox", { name: "It answers" }));
    await userEvent.click(screen.getByRole("option", { name: "As the agent answers" }));
    // Back to the agent's own: the override leaves the config altogether.
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
  });

  it("draws an agent step's agent as one field, whichever half is set", async () => {
    const agentRun = makeDefinition({
      id: "agent.run",
      name: "Agent",
      config_schema: {
        type: "object",
        properties: {
          agent: { "x-resource": "agent" },
          inline: { "x-agent-spec": true },
          max_cost_usd: { type: "number" },
        },
      } as Schema,
    });
    const { updateNodeConfig } = renderForm({
      definition: agentRun,
      config: { inline: { name: "Scorer" } },
      errors: new Map([["inline", "No model selected"]]),
      folded: true,
    });

    expect(
      screen.getByText('agent-source:{"inline":{"name":"Scorer"}}:No model selected'),
    ).toBeVisible();
    // `inline` is the same field, never a second control or a folded option.
    expect(screen.getByRole("button", { name: "1 more option" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "go-catalog" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
      agent: { agent_id: "a", version_id: "v" },
    });
  });

  it("draws an MCP step's server and tool as one field, writing both", async () => {
    const mcpCall = makeDefinition({
      id: "mcp.call",
      config_schema: {
        type: "object",
        properties: {
          connection_id: { "x-resource": "mcp_connection" },
          tool: { type: "string" },
          timeout_seconds: { type: "integer", default: 60 },
        },
        required: ["connection_id", "tool"],
      } as Schema,
    });
    const { updateNodeConfig } = renderForm({
      definition: mcpCall,
      config: { connection_id: "c0", tool: "old", timeout_seconds: 5 },
      errors: new Map([["tool", "Not offered"]]),
    });

    expect(screen.getByText("mcp-tool:c0:old:Not offered")).toBeVisible();
    // The tool is the server field's, never a text box of its own.
    expect(screen.queryByRole("textbox", { name: /tool/i })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "pick-tool" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
      connection_id: "c1",
      tool: "find",
      timeout_seconds: 5,
    });
    await userEvent.click(screen.getByRole("button", { name: "clear-server" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { timeout_seconds: 5 });
  });

  it("edits an MCP tool's arguments as one field each, bound by key", async () => {
    const mcpCall = makeDefinition({
      id: "mcp.call",
      config_schema: {
        type: "object",
        properties: { connection_id: { "x-resource": "mcp_connection" }, tool: { type: "string" } },
      } as Schema,
      input_schema: {
        type: "object",
        properties: { arguments: { anyOf: [{ type: "object" }, { type: "null" }] } },
      } as Schema,
    });
    mcpTool.schema = {
      type: "object",
      properties: {
        email: { type: "string", description: "Whose lead" },
        limit: { type: "integer" },
      },
      required: ["email"],
    };
    const { upsertBinding } = renderForm({
      definition: mcpCall,
      config: { connection_id: "c1", tool: "find_lead" },
      folded: true,
    });

    // Shown at once, not folded: they are what the tool is called with.
    const email = screen.getByRole("textbox", { name: /email/i });
    await userEvent.type(email, "a");
    expect(upsertBinding).toHaveBeenLastCalledWith(
      expect.objectContaining({ target_field: "arguments/email" }),
    );
    expect(screen.getByText("Whose lead")).toBeInTheDocument();
    mcpTool.schema = null;
  });

  it("keeps the arguments one object while the tool's schema is unknown", () => {
    const mcpCall = makeDefinition({
      id: "mcp.call",
      config_schema: {
        type: "object",
        properties: { connection_id: { "x-resource": "mcp_connection" }, tool: { type: "string" } },
      } as Schema,
      input_schema: {
        type: "object",
        properties: { arguments: { anyOf: [{ type: "object" }, { type: "null" }] } },
      } as Schema,
    });
    mcpTool.schema = { type: "object" };
    renderForm({
      definition: mcpCall,
      config: { connection_id: "c1", tool: "find_lead" },
      folded: true,
    });

    expect(screen.queryByRole("textbox", { name: /email/i })).toBeNull();
    expect(screen.getByRole("button", { name: "1 more option" })).toBeVisible();
    mcpTool.schema = null;
  });

  it("pins an MCP server anywhere else through the server picker", async () => {
    const other = makeDefinition({
      id: "other.step",
      config_schema: {
        type: "object",
        properties: { server: { "x-resource": "mcp_connection", title: "Server" } },
        required: ["server"],
      } as Schema,
    });
    const { updateNodeConfig } = renderForm({ definition: other, config: { server: "c1" } });

    await userEvent.click(screen.getByRole("button", { name: "pick-server" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { server: "c2" });
    await userEvent.click(screen.getByRole("button", { name: "unpick-server" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
  });

  it("does not offer model creation without connection management", () => {
    permission.canManage = false;
    renderForm({
      definition: makeDefinition({
        id: "ai.prompt",
        config_schema: {
          type: "object",
          properties: { model_profile_id: { type: "string", "x-resource": "model_profile" } },
        },
      }),
    });
    expect(screen.getByTestId("model-picker")).toHaveAttribute("data-allow-add", "false");
    permission.canManage = true;
  });

  it("picks a model step's model from the organization's models", async () => {
    const prompt = makeDefinition({
      id: "ai.prompt",
      config_schema: {
        type: "object",
        properties: {
          model_profile_id: { "x-resource": "model_profile", title: "Model" },
        },
        required: ["model_profile_id"],
      } as Schema,
    });
    const { updateNodeConfig } = renderForm({
      definition: prompt,
      config: { model_profile_id: "m0" },
    });

    expect(screen.getByText("Model")).toBeVisible();
    expect(screen.getByText("model:m0")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "pick-model" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { model_profile_id: "m1" });
    await userEvent.click(screen.getByRole("button", { name: "clear-model" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
  });

  it("asks an extraction step for its fields, with no answer in prose to choose", () => {
    const extract = makeDefinition({
      id: "ai.extract",
      config_schema: {
        type: "object",
        properties: { output_schema: { type: "object", title: "Fields to extract" } },
        required: ["output_schema"],
      } as Schema,
    });
    renderForm({ definition: extract });

    expect(screen.queryByText("As the agent answers")).toBeNull();
    expect(screen.queryByRole("combobox", { name: "It answers" })).toBeNull();
  });

  it("offers a prompt step an answer in prose by default", () => {
    const prompt = makeDefinition({
      id: "ai.prompt",
      config_schema: {
        type: "object",
        properties: { structured_output_schema: { type: "object" } },
      } as Schema,
    });
    renderForm({ definition: prompt });

    expect(screen.queryByText("As the agent answers")).toBeNull();
    expect(screen.getByRole("combobox", { name: "It answers" })).toHaveTextContent("In text");
  });

  it("opens an agent step with no override on the agent's own format", () => {
    const agentRun = makeDefinition({
      id: "agent.run",
      config_schema: {
        type: "object",
        properties: { structured_output_schema: { type: "object" } },
      } as Schema,
    });
    renderForm({ definition: agentRun });
    expect(screen.getByText("As the agent answers")).toBeVisible();
  });

  it("names a picker by its field's own title, and never labels it twice", () => {
    renderForm({
      definition: makeDefinition({
        id: "decide.yes_no",
        config_schema: {
          type: "object",
          properties: {
            secret_id: { "x-resource": "secret", title: "TypeSafe key" },
            other_id: { "x-resource": "secret", title: "Other Id" },
          },
        } as Schema,
      }),
    });
    expect(screen.getByText("picker-label:TypeSafe key")).toBeVisible();
    // A title Pydantic made of the name says less than the picker's own label.
    expect(screen.getByText("picker-label:own")).toBeVisible();
    expect(screen.queryByText("TypeSafe key")).toBeNull();
    expect(screen.queryByText("Other Id")).toBeNull();
  });

  it("picks a script step's sandbox host, and goes back to the default", async () => {
    const scriptStep = makeDefinition({
      id: "code.javascript.sandbox",
      config_schema: {
        type: "object",
        properties: {
          connection_id: { "x-resource": "sandbox_connection", title: "Sandbox host" },
        },
      } as Schema,
    });
    const { updateNodeConfig } = renderForm({ definition: scriptStep });
    expect(screen.getByText("host-default")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "set-host" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { connection_id: "host-1" });
    await userEvent.click(screen.getByRole("button", { name: "default-host" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
  });

  it("binds a versioned MCP action, picks its approvers, and keeps direct calls available", async () => {
    const script = makeDefinition({
      id: "code.python.actions",
      config_schema: {
        type: "object",
        properties: {
          actions: { type: "object", propertyNames: { not: { enum: ["print"] } } },
          code: { type: "string", "x-code": "python" },
        },
        required: ["code"],
      },
    });
    const mcp = makeDefinition({
      id: "mcp.call",
      name: "Call a tool",
      version: 2,
      python_callable: true,
      python_name: "workflow__mcp_call",
      config_schema: {
        type: "object",
        properties: {
          connection_id: { type: "string" },
          tool: { type: "string" },
          approvers: { type: "array", items: { type: "string" }, "x-resource": "member" },
          approver_groups: { type: "array", items: { type: "string" }, "x-resource": "group" },
        },
        required: ["connection_id", "tool"],
      },
      input_schema: { type: "object", properties: { arguments: { type: "object" } } },
      output_schema: { type: "object", properties: { text: { type: "string" } } },
    });
    const catalog = makeCatalog([
      script,
      mcp,
      makeDefinition({ id: "trigger.manual" }),
      makeDefinition({ id: "debug.echo", name: "Echo", category: "debug", python_callable: true }),
    ]);
    const save = vi.fn();
    function Form() {
      const [config, setConfig] = useState<Record<string, unknown>>({
        code: "answer = None",
      });
      const instance = node("N", script.id, config);
      return (
        <NodeForm
          definition={script}
          node={instance}
          graph={graph({ entry: "N", nodes: [instance] })}
          catalog={catalog}
          bindings={[]}
          errors={new Map()}
          upsertBinding={vi.fn()}
          removeBinding={vi.fn()}
          updateNodeConfig={(_, next) => {
            save(next);
            setConfig(next);
          }}
        />
      );
    }
    render(<Form />);
    const bind = screen.getByRole("button", { name: "Bind function" });
    await userEvent.click(bind);
    expect(screen.queryByRole("option", { name: /trigger.manual|debug.echo/ })).toBeNull();
    const action = screen.getByLabelText("Action to bind");
    await userEvent.selectOptions(action, "mcp.call@2");
    await userEvent.selectOptions(action, "");
    expect(screen.queryByRole("textbox", { name: "Python function name" })).toBeNull();
    await userEvent.selectOptions(action, "mcp.call@2");
    const name = screen.getByRole("textbox", { name: "Python function name" });
    const add = screen.getByRole("button", { name: "Add binding" });
    expect(name).toHaveValue("mcp_call");
    for (const invalid of ["print", "workflow__mcp_call", "step__lookup", "mcp__search"]) {
      fireEvent.change(name, { target: { value: invalid } });
      expect(add).toBeDisabled();
      expect(name).toHaveAccessibleDescription(/names beginning with workflow__/i);
    }
    fireEvent.change(name, { target: { value: "mcp_call" } });
    expect(name).not.toHaveAccessibleDescription();
    name.focus();
    await userEvent.tab();
    expect(add).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(save).toHaveBeenLastCalledWith({
      code: "answer = None",
      actions: { mcp_call: { type: "mcp.call", version: 2, config: {} } },
    });
    const newBinding = screen.getByRole("button", { name: /mcp_call\(arguments/ });
    expect(newBinding).toHaveAttribute("aria-expanded", "true");
    expect(newBinding).toHaveFocus();
    expect(screen.getByRole("option", { name: /^workflow__mcp_call\(/ })).toBeVisible();
    const code = screen.getByRole("textbox", { name: "Code" }) as HTMLTextAreaElement;
    code.focus();
    code.setSelectionRange(9, 13);
    await userEvent.selectOptions(
      screen.getByLabelText("Insert function call at cursor"),
      "mcp_call(arguments=...)",
    );
    expect(code).toHaveValue("answer = mcp_call(arguments=...)");
    expect(code).toHaveFocus();
    expect(code.value.slice(code.selectionStart, code.selectionEnd)).toBe("...");
    await userEvent.keyboard("args");
    expect(screen.getByText("Result fields: text")).toBeVisible();
    expect(screen.queryByLabelText("Arguments")).toBeNull();
    mcpTool.schema = {
      type: "object",
      properties: { host: { type: "string" }, limit: { type: "integer" } },
      required: ["host"],
    };
    await userEvent.click(screen.getByRole("button", { name: "pick-tool" }));
    await userEvent.click(screen.getByRole("button", { name: "toggle-member-u1" }));
    await userEvent.click(screen.getByRole("button", { name: "pick-approval-group" }));
    expect(save).toHaveBeenLastCalledWith({
      code: "answer = mcp_call(arguments=args)",
      actions: {
        mcp_call: {
          type: "mcp.call",
          version: 2,
          config: {
            connection_id: "c1",
            tool: "find",
            approvers: ["u1"],
            approver_groups: ["engineering"],
          },
        },
      },
    });
    fireEvent.click(screen.getByText("Tool argument schema"));
    expect(screen.getByRole("option", { name: 'mcp_call(arguments={"host": ...})' })).toBeVisible();
    await userEvent.click(bind);
    await userEvent.selectOptions(screen.getByLabelText("Action to bind"), "mcp.call@2");
    const secondName = screen.getByRole("textbox", { name: "Python function name" });
    expect(secondName).toHaveValue("mcp_call_2");
    fireEvent.change(secondName, { target: { value: "mcp_call" } });
    expect(screen.getByRole("button", { name: "Add binding" })).toBeDisabled();
    await userEvent.click(bind);
    mcpTool.schema = null;
    await userEvent.click(screen.getByRole("button", { name: "Remove mcp_call" }));
    expect(save).toHaveBeenLastCalledWith({
      code: "answer = mcp_call(arguments=args)",
      actions: {},
    });
  });

  it("omits binding controls when the catalog has no bindable actions", () => {
    renderForm({
      definition: makeDefinition({
        id: "code.python.actions",
        config_schema: { type: "object", properties: { actions: { type: "object" } } },
      }),
    });
    expect(screen.queryByText("Saved function bindings")).toBeNull();
  });

  it("opens an imported function with default version and config, even at the binding limit", async () => {
    const { updateNodeConfig } = renderForm({
      definition: makeDefinition({
        id: "code.python.actions",
        config_schema: {
          type: "object",
          properties: { actions: { type: "object", maxProperties: 2 } },
        },
      }),
      config: { actions: { lookup: { type: "mcp.call" }, damaged: null } },
      catalogEntries: [
        makeDefinition({
          id: "mcp.call",
          python_callable: true,
          config_schema: {
            type: "object",
            properties: { connection_id: { type: "string" }, tool: { type: "string" } },
            required: ["connection_id", "tool"],
          },
        }),
      ],
      errors: new Map([["config.actions.lookup.config.tool", "Tool was removed"]]),
    });
    expect(screen.getByRole("button", { name: "Bind function" })).toBeDisabled();
    const settings = screen.getByRole("button", { name: /lookup\(/ });
    await userEvent.click(settings);
    expect(screen.getByText("mcp-tool:null:null:Tool was removed")).toBeVisible();
    expect(screen.queryByText(/Result fields:/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "pick-tool" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
      actions: {
        lookup: { type: "mcp.call", config: { connection_id: "c1", tool: "find" } },
        damaged: null,
      },
    });
    await userEvent.click(settings);
    expect(settings).toHaveAttribute("aria-expanded", "false");
  });

  it("offers plain calls and includes optional arguments for a known MCP tool with no required keys", () => {
    mcpTool.schema = { type: "object", properties: { query: { type: "string" } } };
    try {
      renderForm({
        definition: makeDefinition({
          id: "code.python.actions",
          config_schema: {
            type: "object",
            properties: {
              actions: { type: "object" },
              code: { type: "string", "x-code": "python" },
            },
            required: ["code"],
          },
        }),
        config: {
          actions: {
            poll: { type: "test.poll" },
            find: { type: "mcp.call", config: { connection_id: "c", tool: "search" } },
          },
          code: "1",
        },
        catalogEntries: [
          makeDefinition({
            id: "test.poll",
            python_callable: true,
            input_schema: { type: "object", properties: { query: { type: "string" } } },
            config_schema: {
              type: "object",
              properties: {
                query: { type: "string", "x-bindable": true },
                skip: { type: "integer", "x-bindable": true },
                pin: { type: "string", "x-resource": "secret", "x-bindable": true },
                limit: { type: "integer" },
              },
            },
          }),
          makeDefinition({ id: "mcp.call", python_callable: true }),
        ],
      });
      expect(screen.getByRole("option", { name: "poll(query=..., skip=...)" })).toBeVisible();
      fireEvent.click(screen.getByRole("button", { name: /poll\(query/ }));
      expect(screen.getByText(/Optional overrides: skip/)).toBeVisible();
      expect(screen.getByRole("option", { name: 'find(arguments={"query": ...})' })).toBeVisible();
    } finally {
      mcpTool.schema = null;
    }
  });

  it("pins the bound email sender to the chosen vault SMTP account", async () => {
    const { updateNodeConfig } = renderForm({
      definition: makeDefinition({
        id: "code.python.actions",
        config_schema: { type: "object", properties: { actions: { type: "object" } } },
      }),
      config: {
        actions: { notify: { type: "email.send", config: { reply_to: "ops@example.com" } } },
      },
      catalogEntries: [
        makeDefinition({
          id: "email.send",
          python_callable: true,
          config_schema: {
            type: "object",
            properties: {
              smtp_secret_id: {
                anyOf: [{ type: "string" }, { type: "null" }],
                "x-resource": "secret",
                "x-secret-kind": "smtp_account",
              },
            },
          },
        }),
      ],
    });
    await userEvent.click(screen.getByRole("button", { name: /notify\(/ }));
    expect(screen.getByText("secret-kind:smtp_account")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "set-secret" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
      actions: {
        notify: {
          type: "email.send",
          config: { reply_to: "ops@example.com", smtp_secret_id: "sec" },
        },
      },
    });
    await userEvent.click(screen.getByRole("button", { name: "clear-secret" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
      actions: { notify: { type: "email.send", config: { reply_to: "ops@example.com" } } },
    });
  });

  it("explains which required settings must be passed in code when no default is bound", async () => {
    const definition = makeDefinition({
      id: "code.python.actions",
      config_schema: { type: "object", properties: { actions: { type: "object" } } },
    });
    const http = makeDefinition({
      id: "http.request",
      python_callable: true,
      config_schema: {
        type: "object",
        properties: { url: { type: "string", "x-bindable": true } },
        required: ["url"],
      },
    });
    renderForm({
      definition,
      config: {
        actions: {
          fetch_data: { type: "http.request" },
          with_default: { type: "http.request", config: { url: "https://example.com" } },
        },
      },
      catalogEntries: [http],
    });
    await userEvent.click(screen.getByRole("button", { name: /fetch_data\(/ }));
    expect(screen.getByText("Supply url in each call, or set a default below.")).toBeVisible();
    expect(screen.queryByText(/Optional overrides:/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /with_default\(/ }));
    expect(screen.getByText(/Optional overrides: url/)).toBeVisible();
    expect(screen.queryByText(/Supply url in each call/)).toBeNull();
  });

  it("preserves unavailable imported bindings and disables editing in a run view", () => {
    renderForm({
      definition: makeDefinition({
        id: "code.python.actions",
        config_schema: { type: "object", properties: { actions: { type: "object" } } },
      }),
      config: { actions: { legacy: { type: "removed.test", config: {} } } },
      disabled: true,
    });
    expect(screen.getByText("Action unavailable")).toBeVisible();
    expect(screen.getByRole("button", { name: "Remove legacy" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Bind function" })).toBeNull();
  });

  it("pins a channel step's bot through the bot picker, and clears it", async () => {
    const channelStep = makeDefinition({
      id: "channel.send",
      config_schema: {
        type: "object",
        properties: { bot_id: { "x-resource": "channel_bot", title: "Bot" } },
      } as Schema,
    });
    const { updateNodeConfig } = renderForm({
      definition: channelStep,
      config: { bot_id: "bot-0" },
    });
    expect(screen.getByText("bot-0")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "set-bot" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { bot_id: "bot-1" });
    await userEvent.click(screen.getByRole("button", { name: "clear-bot" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
  });

  it("names the workflow a Run a workflow step runs through the workflow picker", async () => {
    const callStep = makeDefinition({
      id: "workflow.run",
      config_schema: {
        type: "object",
        properties: { workflow_id: { "x-resource": "workflow", title: "Workflow" } },
      } as Schema,
    });
    const { updateNodeConfig } = renderForm({ definition: callStep });
    expect(screen.getByText("workflow-none")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "set-workflow" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { workflow_id: "wf-1" });
    await userEvent.click(screen.getByRole("button", { name: "clear-workflow" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
  });

  it("sets a Schedule trigger up in its own words rather than as raw fields", () => {
    renderForm({ definition: makeDefinition({ id: "trigger.schedule", category: "triggers" }) });
    expect(screen.getByLabelText("Every")).toBeVisible();
    expect(screen.queryByText("Settings")).toBeNull();
  });

  it.each([
    ["trigger.manual", /Start it with Run/],
    ["core.input", /POST \/api\/v1\/workflow-runs/],
  ])("gives %s its typed input fields, under how it starts", (id, hint) => {
    renderForm({ definition: makeDefinition({ id, category: "triggers" }) });
    expect(screen.getByText(hint)).toBeVisible();
    expect(screen.getByRole("button", { name: "Add field" })).toBeVisible();
    expect(screen.queryByText("Settings")).toBeNull();
  });

  it("gives a form its page's words above the fields it asks for", () => {
    renderForm({ definition: makeDefinition({ id: "trigger.form", category: "triggers" }) });
    expect(screen.getByText(/gives this workflow a public page/)).toBeVisible();
    expect(screen.getByLabelText("Title")).toBeVisible();
    expect(screen.getByLabelText("After sending")).toBeVisible();
    expect(screen.getByRole("button", { name: "Add field" })).toBeVisible();
  });
});

describe("config leaves", () => {
  it("writes a scalar literal into config", async () => {
    const { updateNodeConfig } = renderForm();
    await userEvent.type(screen.getByLabelText("Message"), "h");
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { message: "h" });
  });

  it("shows a field-scoped error on a scalar leaf", () => {
    renderForm({ errors: new Map([["message", "Too short"]]) });
    expect(screen.getByText("Too short")).toBeVisible();
  });

  it("pins an agent through the agent picker", async () => {
    const { updateNodeConfig } = renderForm();
    await userEvent.click(screen.getByLabelText("set-agent"));
    expect(updateNodeConfig).toHaveBeenCalledWith("N", {
      agent: { agent_id: "ag", version_id: "v" },
    });
  });

  it("shows an existing agent pin's value", () => {
    renderForm({ config: { agent: { agent_id: "ag", version_id: "v" } } });
    expect(screen.getByText("ag")).toBeVisible();
  });

  it("hands a live pin to the agent picker whole, without a version", () => {
    renderForm({ config: { agent: { agent_id: "ag", follow_live: true } } });
    expect(JSON.parse(screen.getByTestId("agent-pin").textContent ?? "")).toEqual({
      agent_id: "ag",
      version_id: null,
      follow_live: true,
    });
  });

  it("hands a fixed pin to the agent picker without follow_live", () => {
    renderForm({ config: { agent: { agent_id: "ag", version_id: "v" } } });
    expect(JSON.parse(screen.getByTestId("agent-pin").textContent ?? "")).toEqual({
      agent_id: "ag",
      version_id: "v",
    });
  });

  it("pins and clears a table", async () => {
    const { updateNodeConfig } = renderForm({
      config: { table: { kind: "table", table_id: "t", column_ids: null, schema_version: 1 } },
    });
    expect(screen.getByText("table-set")).toBeVisible();
    await userEvent.click(screen.getByLabelText("set-table"));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
      table: { kind: "table", table_id: "t", column_ids: null, schema_version: 1 },
    });
    await userEvent.click(screen.getByLabelText("clear-table"));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
  });

  it("reads a pinned table that leaves out what the server defaults", async () => {
    const { updateNodeConfig } = renderForm({
      config: { table: { table_id: "t", schema_version: 1 } },
    });
    expect(screen.getByText("table-set")).toBeVisible();
    expect(screen.getByText("columns-all")).toBeVisible();
    await userEvent.click(screen.getByLabelText("set-table"));
    expect(updateNodeConfig).toHaveBeenCalled();
  });

  it("pins and clears a secret", async () => {
    const { updateNodeConfig } = renderForm();
    // The first of the form's two secret leaves: `secret`, then `credential`.
    const [setSecret] = screen.getAllByLabelText("set-secret");
    const [clearSecret] = screen.getAllByLabelText("clear-secret");
    await userEvent.click(setSecret as HTMLElement);
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { secret: "sec" });
    await userEvent.click(clearSecret as HTMLElement);
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
  });

  it("narrows a secret leaf to the vault kind it names", () => {
    renderForm();
    expect(screen.getByText("secret-kind:http_credential")).toBeVisible();
    expect(screen.getByText("secret-kind:any")).toBeVisible();
  });

  it("adds and removes collections as a list of ids", async () => {
    const { updateNodeConfig } = renderForm({ config: { collections: ["kb-b"] } });
    expect(screen.getByText("collections:kb-b")).toBeVisible();
    // An archived collection stays offered only while the step names it.
    expect(screen.getByText("offered:kb-a,kb-b")).toBeVisible();
    await userEvent.click(screen.getByLabelText("toggle-kb-a"));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { collections: ["kb-b", "kb-a"] });
  });

  it("offers a step app-scoped collections, which it reads though an agent cannot bind them", () => {
    renderForm({ config: { collections: [] } });
    expect(screen.getByText("app-scoped:offered")).toBeVisible();
  });

  it("removes a collection already chosen, and ignores what is not an id", async () => {
    const { updateNodeConfig } = renderForm({ config: { collections: ["kb-a", 7] } });
    await userEvent.click(screen.getByLabelText("toggle-kb-a"));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { collections: [] });
  });

  it("chooses recipients by member and counts them on the trigger", async () => {
    const { updateNodeConfig } = renderForm({ config: { recipients: "not-a-list" } });
    expect(screen.getByText("Choose members")).toBeVisible();
    await userEvent.click(screen.getByLabelText("toggle-member-u1"));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { recipients: ["u1"] });
  });

  it("shows a field-scoped error under a collection pin", () => {
    renderForm({ errors: new Map([["collections", "Not accessible"]]) });
    expect(screen.getByText("Not accessible")).toBeVisible();
  });

  it("renders an x-bindable config leaf as a binding, writing bindings not config", async () => {
    const { updateNodeConfig, upsertBinding } = renderForm();
    await userEvent.type(screen.getByLabelText("Dynamic"), "h");
    expect(upsertBinding).toHaveBeenLastCalledWith({
      target_node_id: "N",
      target_field: "dynamic",
      source: { kind: "literal", value: "h" },
    });
    // config is untouched by a bindable leaf
    expect(updateNodeConfig).not.toHaveBeenCalled();
  });

  it("clears a configured value when its bindable field is emptied", async () => {
    const { updateNodeConfig, removeBinding } = renderForm({
      config: { dynamic: "https://api.example.com" },
    });
    const field = screen.getByLabelText("Dynamic");
    expect(field).toHaveValue("https://api.example.com");
    await userEvent.clear(field);
    fireEvent.blur(field);
    expect(removeBinding).toHaveBeenCalledWith("N", "dynamic");
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
  });

  it("recurses into a nested object", async () => {
    const { updateNodeConfig } = renderForm();
    await userEvent.type(screen.getByLabelText("Inner"), "h");
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { nested: { inner: "h" } });
  });
});

describe("a code field", () => {
  const code = makeDefinition({
    id: "test.code",
    config_schema: {
      type: "object",
      properties: {
        code: {
          type: "string",
          title: "Code",
          "x-code": "python",
          "x-placeholder": "sum(args['x'])",
          description: "Read the bound values as args.",
        },
      },
      required: ["code"],
    },
    input_schema: null,
  });

  it("points Python script authors to the step that can call tools", () => {
    renderForm({
      definition: { ...code, id: "code.python.simple" },
      config: { code: "42" },
    });
    expect(screen.getByText(/Add a Python with actions step to call MCP tools/)).toBeVisible();
  });

  it("offers a direct table call and an optional binding with its own alias", async () => {
    renderForm({
      definition: {
        ...code,
        id: "code.python.actions",
        config_schema: {
          type: "object",
          properties: {
            code: { type: "string", "x-code": "python" },
            actions: { type: "object" },
          },
        },
      },
      config: {},
      catalogEntries: [
        makeDefinition({
          id: "table.record.get",
          python_callable: true,
          python_name: "workflow__table_record_get",
          config_schema: {
            type: "object",
            properties: { table: { type: "object", "x-resource": "table" } },
            required: ["table"],
          },
          input_schema: { type: "object", properties: { external_id: { type: "string" } } },
        }),
      ],
    });
    expect(screen.getByLabelText("Insert function call at cursor")).toBeVisible();
    expect(screen.queryByRole("switch", { name: "Use all workflow tools" })).toBeNull();
    expect(screen.queryByLabelText("Python function name")).toBeNull();
    expect(
      screen.getByRole("option", {
        name: "workflow__table_record_get(table=..., external_id=...)",
      }),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Bind function" }));
    await userEvent.selectOptions(screen.getByLabelText("Action to bind"), "table.record.get@1");
    expect(screen.getByRole("textbox", { name: "Python function name" })).toHaveValue(
      "table_record_get",
    );
  });

  it("is edited in the code editor, with its help and its error", async () => {
    const { updateNodeConfig } = renderForm({
      definition: code,
      config: { code: "x" },
      errors: new Map([["code", "Not valid Python"]]),
    });
    const editor = screen.getByRole("textbox", { name: "Code" });
    expect(editor).toHaveAttribute("placeholder", "sum(args['x'])");
    expect(screen.getByText("Read the bound values as args.")).toBeVisible();
    expect(screen.getByText("Not valid Python")).toBeVisible();

    await userEvent.type(editor, "1");
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { code: "x1" });
    await userEvent.clear(editor);
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
  });

  it("starts empty when nothing is written yet", () => {
    renderForm({ definition: code });
    expect(screen.getByRole("textbox", { name: "Code" })).toHaveValue("");
  });
});

describe("an HTTP request", () => {
  it("offers to import a cURL command, and no other step does", () => {
    renderForm({
      definition: makeDefinition({ id: "http.request", config_schema: CONFIG_SCHEMA }),
    });
    expect(screen.getByRole("button", { name: "Import cURL" })).toBeVisible();
  });

  it("is not offered on another step", () => {
    renderForm();
    expect(screen.queryByRole("button", { name: "Import cURL" })).toBeNull();
  });
});

describe("names mapped to text", () => {
  const headers = makeDefinition({
    id: "test.headers",
    config_schema: {
      type: "object",
      properties: {
        headers: {
          type: "object",
          title: "Headers",
          additionalProperties: { type: "string" },
        },
      },
    },
    input_schema: null,
  });

  it("shows each entry as a row, and saves what is typed", async () => {
    const { updateNodeConfig } = renderForm({
      definition: headers,
      config: { headers: { "X-Lead": "yes" } },
    });
    expect(screen.getByLabelText("Name 1")).toHaveValue("X-Lead");
    expect(screen.getByLabelText("Value 1")).toHaveValue("yes");

    await userEvent.type(screen.getByLabelText("Value 1"), "!");
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { headers: { "X-Lead": "yes!" } });
  });

  it("adds a row that is saved once it has a name, and removes one", async () => {
    const { updateNodeConfig } = renderForm({ definition: headers });
    await userEvent.click(screen.getByRole("button", { name: "Add row" }));
    await userEvent.type(screen.getByLabelText("Value 1"), "v");
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
    await userEvent.type(screen.getByLabelText("Name 1"), "X");
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { headers: { X: "v" } });

    await userEvent.click(screen.getByRole("button", { name: "Remove row 1" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
    expect(screen.queryByLabelText("Name 1")).toBeNull();
  });
});

describe("array of objects", () => {
  const twoRows = {
    config: {
      mappings: [{ column: "a" }, { column: "b" }],
    },
    bindings: [
      {
        target_node_id: "N",
        target_field: "mappings/0/value",
        source: { kind: "literal", value: "x" },
      },
      {
        target_node_id: "N",
        target_field: "mappings/1/value",
        source: { kind: "literal", value: "y" },
      },
    ] as Binding[],
  };

  it("adds a row", async () => {
    const { updateNodeConfig } = renderForm({ config: { mappings: [{ column: "a" }] } });
    await userEvent.click(screen.getByRole("button", { name: "Add row" }));
    expect(updateNodeConfig).toHaveBeenCalledWith("N", { mappings: [{ column: "a" }, {}] });
  });

  it("removes a row and rebases later bindings", async () => {
    const { updateNodeConfig, removeBinding, upsertBinding } = renderForm(twoRows);
    await userEvent.click(screen.getByRole("button", { name: "Remove row 1" }));
    expect(removeBinding).toHaveBeenCalledWith("N", "mappings/0/value");
    expect(removeBinding).toHaveBeenCalledWith("N", "mappings/1/value");
    expect(upsertBinding).toHaveBeenCalledWith({
      target_node_id: "N",
      target_field: "mappings/0/value",
      source: { kind: "literal", value: "y" },
    });
    expect(updateNodeConfig).toHaveBeenCalledWith("N", { mappings: [{ column: "b" }] });
  });

  it("drops the whole array when the last row is removed", async () => {
    const { updateNodeConfig } = renderForm({ config: { mappings: [{ column: "only" }] } });
    await userEvent.click(screen.getByRole("button", { name: "Remove row 1" }));
    expect(updateNodeConfig).toHaveBeenCalledWith("N", {});
  });

  it("reorders rows and disables the ends", async () => {
    const { updateNodeConfig } = renderForm(twoRows);
    expect(screen.getByRole("button", { name: "Move row 1 up" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move row 2 down" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Move row 1 down" }));
    expect(updateNodeConfig).toHaveBeenCalledWith("N", {
      mappings: [{ column: "b" }, { column: "a" }],
    });
    await userEvent.click(screen.getByRole("button", { name: "Move row 2 up" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
      mappings: [{ column: "b" }, { column: "a" }],
    });
  });

  it("disables the reorder and add controls when the form is disabled", () => {
    renderForm({ ...twoRows, disabled: true });
    expect(screen.getByRole("button", { name: "Move row 1 down" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Remove row 1" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add row" })).toBeDisabled();
  });

  it("edits a non-bindable field within a row", async () => {
    const { updateNodeConfig } = renderForm({ config: { mappings: [{ column: "" }] } });
    await userEvent.type(screen.getByLabelText("Column"), "c");
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { mappings: [{ column: "c" }] });
  });
});

describe("discriminated union", () => {
  it("renders only the selector when no branch is chosen", () => {
    renderForm();
    expect(screen.getByRole("combobox", { name: "Result type" })).toBeVisible();
    expect(screen.queryByLabelText("Text field")).toBeNull();
  });

  it("renders the chosen branch's fields and edits them", async () => {
    const { updateNodeConfig } = renderForm({ config: { result: { kind: "text" } } });
    await userEvent.type(screen.getByLabelText("Text field"), "h");
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { result: { kind: "text", text: "h" } });
  });

  it("switches branch, discarding the old shape and its bindings", async () => {
    const { updateNodeConfig, removeBinding } = renderForm({
      config: { result: { kind: "text" } },
      bindings: [
        {
          target_node_id: "N",
          target_field: "result/text",
          source: { kind: "literal", value: "x" },
        },
      ],
    });
    await userEvent.click(screen.getByRole("combobox", { name: "Result type" }));
    await userEvent.click(screen.getByRole("option", { name: "Number" }));
    expect(removeBinding).toHaveBeenCalledWith("N", "result/text");
    expect(updateNodeConfig).toHaveBeenCalledWith("N", { result: { kind: "number" } });
  });
});

describe("input fields", () => {
  it("binds a scalar input", async () => {
    const { upsertBinding } = renderForm();
    await userEvent.type(screen.getByLabelText("In scalar"), "h");
    expect(upsertBinding).toHaveBeenLastCalledWith({
      target_node_id: "N",
      target_field: "in_scalar",
      source: { kind: "literal", value: "h" },
    });
  });

  it("recurses a nested input group, keying the binding by path", async () => {
    const { upsertBinding } = renderForm();
    expect(screen.getByText("Group")).toBeVisible();
    await userEvent.type(screen.getByLabelText("G"), "h");
    expect(upsertBinding).toHaveBeenLastCalledWith({
      target_node_id: "N",
      target_field: "in_group/g",
      source: { kind: "literal", value: "h" },
    });
  });
});

describe("a step's optional settings", () => {
  const needs = makeDefinition({
    id: "test.short",
    name: "Short",
    config_schema: {
      type: "object",
      required: ["message"],
      properties: {
        message: { type: "string", title: "Message" },
        tone: { type: "string", title: "Tone" },
        signature: { type: "string", title: "Signature" },
      },
    },
    input_schema: {
      type: "object",
      properties: { extra: { type: "string", title: "Extra" } },
    },
  });

  it("shows what the step needs and what is set, folding the rest under More options", () => {
    renderForm({ definition: needs, config: { signature: "Ada" }, folded: true });

    expect(screen.getByLabelText(/Message/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Signature/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/Tone/)).toBeNull();
    expect(screen.queryByText("Extra")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "2 more options" }));
    expect(screen.getByLabelText(/Tone/)).toBeInTheDocument();
    expect(screen.getByText("Extra")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Fewer options" }));
    expect(screen.queryByLabelText(/Tone/)).toBeNull();
  });

  it("brings the folded options out just above its button, and keeps them there while filled", () => {
    const shown = () =>
      Array.from(document.querySelectorAll("[data-field]")).map((field) =>
        field.getAttribute("data-field"),
      );
    const props = (config: Record<string, unknown>) => {
      const instance = node("N", needs.id, config);
      return {
        definition: needs,
        node: instance,
        graph: graph({ entry: "N", nodes: [instance], bindings: [] }),
        catalog: makeCatalog([needs]),
        bindings: [],
        errors: new Map<string, string>(),
        updateNodeConfig: vi.fn(),
        upsertBinding: vi.fn(),
        removeBinding: vi.fn(),
      };
    };
    const { rerender } = render(<NodeForm {...props({ signature: "Ada" })} />);
    fireEvent.click(screen.getByRole("button", { name: "2 more options" }));
    // Not in their usual places up the form, where a click below would not see them.
    expect(shown()).toEqual(["message", "signature", "tone", "extra"]);

    // Given a value, Tone stays where it came out rather than jumping up the form.
    rerender(<NodeForm {...props({ signature: "Ada", tone: "warm" })} />);
    expect(shown()).toEqual(["message", "signature", "tone", "extra"]);

    // Folded again, what is set takes its usual place, and the rest goes.
    fireEvent.click(screen.getByRole("button", { name: "Fewer options" }));
    expect(shown()).toEqual(["message", "tone", "signature"]);
  });

  it("keeps a field it showed in place while open, after it is cleared or unbound", () => {
    const shown = () =>
      Array.from(document.querySelectorAll("[data-field]")).map((field) =>
        field.getAttribute("data-field"),
      );
    const extra: Binding = {
      target_node_id: "N",
      target_field: "extra",
      source: { kind: "literal", value: "x" },
    };
    const props = (config: Record<string, unknown>, bindings: Binding[]) => {
      const instance = node("N", needs.id, config);
      return {
        definition: needs,
        node: instance,
        graph: graph({ entry: "N", nodes: [instance], bindings }),
        catalog: makeCatalog([needs]),
        bindings,
        errors: new Map<string, string>(),
        updateNodeConfig: vi.fn(),
        upsertBinding: vi.fn(),
        removeBinding: vi.fn(),
      };
    };
    const { rerender } = render(<NodeForm {...props({ signature: "Ada" }, [extra])} />);
    fireEvent.click(screen.getByRole("button", { name: "1 more option" }));
    expect(shown()).toEqual(["message", "signature", "extra", "tone"]);

    // Cleared and unbound under the cursor, neither leaves while the options are open.
    rerender(<NodeForm {...props({}, [])} />);
    expect(shown()).toEqual(["message", "signature", "extra", "tone"]);

    // Folded again, they fold by the usual rule.
    fireEvent.click(screen.getByRole("button", { name: "Fewer options" }));
    expect(shown()).toEqual(["message"]);
  });

  it("keeps a bound optional input in view", () => {
    renderForm({
      definition: needs,
      folded: true,
      bindings: [
        { target_node_id: "N", target_field: "extra", source: { kind: "literal", value: "x" } },
      ],
    });

    expect(screen.getByText("Extra")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "2 more options" })).toBeInTheDocument();
  });
});

describe("an approval step's choices", () => {
  const approval = makeDefinition({
    id: "human.approval",
    name: "Ask for approval",
    config_schema: {
      type: "object",
      properties: {
        title: { type: "string", title: "Title", minLength: 1 },
        choices: {
          type: "array",
          title: "Ways to approve",
          maxItems: 5,
          items: { $ref: "#/$defs/ApprovalChoice" },
        },
      },
      required: ["title"],
      $defs: {
        ApprovalChoice: {
          type: "object",
          title: "ApprovalChoice",
          properties: {
            id: { type: "string", title: "Port id", pattern: "^[a-z][a-z0-9_]{0,31}$" },
            label: { type: "string", title: "Button label", maxLength: 40 },
          },
          required: ["id", "label"],
        },
      },
    },
  });

  it("edits each choice's id and label as a row", async () => {
    const { updateNodeConfig } = renderForm({
      definition: approval,
      config: { title: "Send?", choices: [{ id: "draft", label: "Keep a draft" }] },
    });
    expect(screen.getByLabelText(/Port id/)).toHaveValue("draft");
    await userEvent.type(screen.getByLabelText(/Button label/), "!");
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
      title: "Send?",
      choices: [{ id: "draft", label: "Keep a draft!" }],
    });
    await userEvent.click(screen.getByRole("button", { name: "Add row" }));
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
      title: "Send?",
      choices: [{ id: "draft", label: "Keep a draft" }, {}],
    });
  });
});

afterEach(() => {
  tableColumns.columns = initialColumns;
});

it("shows writable table columns as immediate record value fields", async () => {
  renderForm({
    folded: true,
    config: { table: { table_id: "table-id", schema_version: 1, column_ids: null } },
    definition: makeDefinition({
      id: "table.record.create",
      input_schema: {
        type: "object",
        properties: { values: { type: "object", title: "Values", additionalProperties: {} } },
      },
    }),
  });
  expect(screen.getByText("Full name")).toBeVisible();
  expect(screen.queryByText("Computed")).toBeNull();
});

describe("a step's primary controls", () => {
  it("shows the HTTP method, authentication and body before opening advanced options", () => {
    renderForm({
      folded: true,
      definition: makeDefinition({
        id: "http.request",
        config_schema: {
          type: "object",
          properties: {
            method: { type: "string", enum: ["GET", "POST"], title: "Method", default: "GET" },
            auth: { type: "string", title: "Authentication" },
            timeout_seconds: { type: "integer", title: "Timeout" },
          },
        },
        input_schema: {
          type: "object",
          properties: { body: { type: "string", title: "Request body" } },
        },
      }),
    });
    expect(screen.getByLabelText("Method")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Authentication" })).toBeInTheDocument();
    expect(screen.getByText("Request body")).toBeInTheDocument();
    expect(screen.queryByLabelText("Timeout")).toBeNull();
  });

  it.each([
    ["text", "Text"],
    ["json", "JSON value"],
    ["csv", "Rows"],
  ])("shows the %s file's payload without hiding it under more options", (format, payload) => {
    renderForm({
      folded: true,
      config: { format },
      definition: makeDefinition({
        id: "file.write",
        config_schema: {
          type: "object",
          properties: {
            format: { type: "string", enum: ["text", "json", "csv"], title: "Format" },
          },
        },
        input_schema: {
          type: "object",
          properties: {
            text: { type: "string", title: "Text" },
            json_value: { type: "string", title: "JSON value" },
            rows: { type: "string", title: "Rows" },
          },
        },
      }),
    });
    expect(screen.getByLabelText("Format")).toBeInTheDocument();
    expect(screen.getByText(payload)).toBeInTheDocument();
  });
});

describe("record values from a table's columns", () => {
  const column = (overrides: Record<string, unknown>) => ({
    archived: false,
    nullable: true,
    default: null,
    options: [],
    ...overrides,
  });
  const recordStep = (id = "table.record.create") =>
    makeDefinition({
      id,
      input_schema: {
        type: "object",
        properties: { values: { type: "object", title: "Values", additionalProperties: {} } },
      },
    });

  it("types each field after its column, offers a choice's live options and marks the required ones", () => {
    tableColumns.columns = [
      column({ id: "title", label: "Title", type: "text", nullable: false }),
      column({ id: "notes", label: "Notes", type: "long_text" }),
      column({ id: "done", label: "Done", type: "boolean" }),
      column({ id: "price", label: "Price", type: "number" }),
      column({ id: "stars", label: "Stars", type: "rating" }),
      column({ id: "tags", label: "Tags", type: "multi_select" }),
      column({
        id: "stage",
        label: "Stage",
        type: "single_select",
        options: [
          { id: "o1", label: "Open", archived: false },
          { id: "o2", label: "Gone", archived: true },
        ],
      }),
      column({ id: "old", label: "Old", type: "text", archived: true }),
    ];
    renderForm({
      folded: true,
      config: { table: { table_id: "table-id", schema_version: 1, column_ids: null } },
      definition: recordStep(),
    });

    for (const label of ["Title", "Notes", "Done", "Price", "Stars", "Tags", "Stage"]) {
      expect(screen.getByText(label)).toBeVisible();
    }
    expect(screen.queryByText("Old")).toBeNull();
    expect(screen.getAllByText("*").length).toBeGreaterThan(0);
  });

  it("shows only the columns the step was narrowed to", () => {
    tableColumns.columns = [
      column({ id: "title", label: "Title", type: "text" }),
      column({ id: "notes", label: "Notes", type: "text" }),
    ];
    renderForm({
      folded: true,
      config: { table: { table_id: "table-id", schema_version: 1, column_ids: ["notes"] } },
      definition: recordStep("table.record.update"),
    });

    expect(screen.getByText("Notes")).toBeVisible();
    expect(screen.queryByText("Title")).toBeNull();
  });

  it("shows a value bound by column label, as a template binds it, and keeps id-keyed ones", () => {
    tableColumns.columns = [
      column({ id: "title-col", label: "Title", type: "text" }),
      column({ id: "notes-col", label: "Notes", type: "text" }),
      column({ id: "source-col", label: "Source ID", type: "text" }),
    ];
    const literal = (target_field: string, value: string) =>
      ({ target_node_id: "N", target_field, source: { kind: "literal", value } }) as Binding;
    renderForm({
      folded: true,
      config: { table: { table_id: "table-id", schema_version: 1, column_ids: null } },
      bindings: [
        literal("values/Title", "Hello"),
        literal("values/notes", "Folded"),
        literal("values/source-col", "By id"),
      ],
      definition: recordStep("table.record.upsert"),
    });

    expect(screen.getByLabelText("Title")).toHaveValue("Hello");
    expect(screen.getByLabelText("Notes")).toHaveValue("Folded");
    expect(screen.getByLabelText("Source ID")).toHaveValue("By id");
  });

  it("keys a column by its id, whatever key another step's value uses", () => {
    tableColumns.columns = [column({ id: "title-col", label: "Title", type: "text" })];
    const { upsertBinding } = renderForm({
      folded: true,
      config: { table: { table_id: "table-id", schema_version: 1, column_ids: null } },
      bindings: [
        {
          target_node_id: "Other",
          target_field: "values/Title",
          source: { kind: "literal", value: "Elsewhere" },
        } as Binding,
      ],
      definition: recordStep("table.record.upsert"),
    });

    const title = screen.getByLabelText("Title");
    expect(title).toHaveValue("");
    fireEvent.change(title, { target: { value: "Mine" } });
    fireEvent.blur(title);
    expect(upsertBinding).toHaveBeenLastCalledWith(
      expect.objectContaining({ target_node_id: "N", target_field: "values/title-col" }),
    );
  });

  it("falls back to one untyped values field once the whole object is bound", () => {
    tableColumns.columns = [column({ id: "title", label: "Title", type: "text" })];
    renderForm({
      folded: true,
      config: { table: { table_id: "table-id", schema_version: 1, column_ids: null } },
      bindings: [
        {
          target_node_id: "N",
          target_field: "values",
          source: { kind: "literal", value: {} },
        } as Binding,
      ],
      definition: recordStep(),
    });

    expect(screen.queryByText("Title")).toBeNull();
  });
});

describe("a record filter's column", () => {
  const filterStep = (id = "table.record.exists") =>
    makeDefinition({
      id,
      config_schema: {
        type: "object",
        properties: {
          table: { type: "object", title: "Table", "x-resource": "table" },
          filters: {
            type: "array",
            title: "Filters",
            "x-bindable-filter-values": id !== "trigger.table_record",
            items: {
              type: "object",
              properties: {
                column_id: { type: "string", format: "uuid", title: "Column Id" },
                op: { type: "string", enum: ["eq", "ne", "in", "is_null"], title: "Op" },
                value: {
                  title: "Typed value",
                  anyOf: [
                    { type: "string" },
                    { type: "boolean" },
                    { type: "array", items: { type: "string" } },
                    { type: "null" },
                  ],
                },
              },
              required: ["column_id", "op"],
            },
          },
        },
      },
    });

  const tablePin = { table_id: "table-id", schema_version: 1, column_ids: null };
  const filter = { column_id: "name-col", op: "eq" };
  const bound: Binding = {
    target_node_id: "N",
    target_field: "filters/0/value",
    source: { kind: "node_output", node_id: "A", port: "out", field_path: ["echoed"] },
  };

  function renderThreadFilter(operand: typeof filter & { value?: string } = filter) {
    const def = filterStep("table.record.query");
    const payload = {
      type: "object",
      properties: { payload: { type: "object", additionalProperties: true } },
    };
    const manual = makeDefinition({
      id: "trigger.manual",
      name: "Manual trigger",
      ports: [port("out", "output", payload)],
      output_schema: payload,
    });
    const result = {
      type: "object",
      properties: {
        records: {
          type: "array",
          items: {
            type: "object",
            properties: { fields: { type: "object", additionalProperties: true } },
          },
        },
      },
    };
    const previous = makeDefinition({
      id: "test.read",
      name: "Earlier read",
      ports: [port("in", "input", null), port("out", "output", result)],
    });
    const target = node("N", def.id, { table: tablePin, filters: [operand] });
    const upsertBinding = vi.fn();
    const updateNodeConfig = vi.fn();
    render(
      <>
        <DataView
          source="A"
          names={new Map([["A", "Manual trigger"]])}
          value={{ payload: { thread_id: "f9c6635548a8" } }}
        />
        <NodeForm
          definition={def}
          node={target}
          graph={graph({
            entry: "A",
            nodes: [node("A", manual.id), node("R", previous.id), target],
            edges: [edge("e", "A", "out", "R", "in"), edge("f", "R", "out", "N", "in")],
          })}
          catalog={makeCatalog([manual, previous, def])}
          bindings={[]}
          errors={new Map()}
          updateNodeConfig={updateNodeConfig}
          upsertBinding={upsertBinding}
          removeBinding={vi.fn()}
        />
      </>,
    );
    return { input: screen.getByLabelText("Typed value"), upsertBinding, updateNodeConfig };
  }

  it("copies and drags a manual trigger field into eq as the same typed reference", async () => {
    const user = userEvent.setup();
    const { input, upsertBinding, updateNodeConfig } = renderThreadFilter();
    const expression = "{{Manual trigger.payload.thread_id}}";
    const column = screen.getByRole("columnheader", { name: "payload.thread_id" });
    await user.click(screen.getByRole("button", { name: "Copy reference " + expression }));
    expect(await navigator.clipboard.readText()).toBe(expression);
    await user.click(input);
    await user.paste();
    const expected = {
      ...bound,
      source: { ...bound.source, field_path: ["payload", "thread_id"] },
    };
    expect(upsertBinding).toHaveBeenLastCalledWith(expected);
    const data = new Map<string, string>();
    const dataTransfer = {
      setData: (k: string, v: string) => data.set(k, v),
      getData: (k: string) => data.get(k) ?? "",
      get types() {
        return [...data.keys()];
      },
    };
    fireEvent.dragStart(column, { dataTransfer });
    expect(data.get("text/plain")).toEqual(expression);
    fireEvent.dragOver(input, { dataTransfer });
    fireEvent.drop(input, { dataTransfer });
    expect(upsertBinding).toHaveBeenCalledTimes(2);
    expect(upsertBinding).toHaveBeenLastCalledWith(expected);
    expect(updateNodeConfig).not.toHaveBeenCalled();
  });

  it("replaces a stale literal when a typed filter reference is completed", () => {
    const { input, upsertBinding, updateNodeConfig } = renderThreadFilter({
      ...filter,
      value: "old",
    });
    fireEvent.change(input, { target: { value: "{{Manual trigger.payload.thread_id}}" } });
    expect(upsertBinding).toHaveBeenCalledWith({
      ...bound,
      source: { ...bound.source, field_path: ["payload", "thread_id"] },
    });
    expect(updateNodeConfig).toHaveBeenCalledExactlyOnceWith("N", {
      table: tablePin,
      filters: [filter],
    });
  });

  it("resolves an indexed record reference and refuses unknown steps and self reads", () => {
    const { input, upsertBinding, updateNodeConfig } = renderThreadFilter();
    const paste = (text: string) =>
      fireEvent.paste(input, { clipboardData: { getData: () => text } });
    expect(paste("a,b")).toBe(true);
    expect(paste("{{Missing.output}}")).toBe(false);
    expect(paste("{{table.record.query.records}}")).toBe(false);
    expect(upsertBinding).not.toHaveBeenCalled();
    expect(paste("{{Earlier read.records.1.fields.thread_id}}")).toBe(false);
    expect(upsertBinding).toHaveBeenCalledWith({
      ...bound,
      source: {
        kind: "node_output",
        node_id: "R",
        port: "out",
        field_path: ["records", "1", "fields", "thread_id"],
      },
    });
    expect(updateNodeConfig).not.toHaveBeenCalled();
  });

  it("clears an incompatible operand when changing a list operator to equality", async () => {
    const { updateNodeConfig, removeBinding } = renderForm({
      definition: filterStep(),
      config: { table: tablePin, filters: [{ ...filter, op: "in", value: ["one"] }] },
      bindings: [bound],
    });
    await userEvent.click(screen.getByRole("combobox", { name: /Op/ }));
    await userEvent.click(screen.getByRole("option", { name: "eq" }));
    expect(removeBinding).toHaveBeenCalledWith("N", "filters/0/value");
    expect(updateNodeConfig).toHaveBeenCalledWith("N", { table: tablePin, filters: [filter] });
  });

  it("binds only the value of an existing filter to an earlier step", async () => {
    const def = filterStep("table.record.query");
    const target = node("N", def.id, { table: tablePin, filters: [filter] });
    const upsertBinding = vi.fn();
    render(
      <NodeForm
        definition={def}
        node={target}
        graph={graph({
          entry: "A",
          nodes: [echo("A"), target],
          edges: [edge("e", "A", "out", "N", "in")],
        })}
        catalog={makeCatalog([DEBUG_ECHO, def])}
        bindings={[]}
        errors={new Map()}
        updateNodeConfig={vi.fn()}
        upsertBinding={upsertBinding}
        removeBinding={vi.fn()}
      />,
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Take Typed value from an earlier step" }),
    );
    await userEvent.click(screen.getByRole("option", { name: /^Echo/ }));
    await userEvent.click(screen.getByRole("option", { name: /echoed/ }));
    expect(upsertBinding).toHaveBeenCalledWith(bound);
  });

  it("edits a literal imported in bindings without leaving a stale override", () => {
    const { removeBinding, updateNodeConfig } = renderForm({
      config: { table: tablePin, filters: [filter] },
      definition: filterStep(),
      bindings: [{ ...bound, source: { kind: "literal", value: "original" } }],
    });
    const input = screen.getByLabelText("Typed value");
    expect(input).toHaveValue("original");
    fireEvent.change(input, { target: { value: "changed" } });
    expect(removeBinding).toHaveBeenCalledWith("N", "filters/0/value");
    expect(updateNodeConfig).toHaveBeenCalledWith("N", {
      table: tablePin,
      filters: [{ ...filter, value: "changed" }],
    });
  });

  it("clears a bound operand and its old literal together", async () => {
    const { removeBinding, updateNodeConfig } = renderForm({
      config: { table: tablePin, filters: [{ ...filter, value: "old" }] },
      definition: filterStep(),
      bindings: [bound],
    });
    await userEvent.click(screen.getByRole("button", { name: "Type Typed value instead" }));
    expect(removeBinding).toHaveBeenCalledWith("N", "filters/0/value");
    expect(updateNodeConfig).toHaveBeenCalledWith("N", { table: tablePin, filters: [filter] });
  });

  it("defaults to created time and stores the sortable column id", async () => {
    const definition = makeDefinition({
      id: "table.record.query",
      config_schema: {
        type: "object",
        properties: { sort: { type: "object", properties: { by: { type: "string" } } } },
      },
    });
    const { updateNodeConfig } = renderForm({
      config: { table: tablePin, sort: { by: "" } },
      definition,
    });
    const picker = screen.getByRole("combobox", { name: "Sort by" });
    expect(picker).toHaveTextContent("Created");
    await userEvent.click(picker);
    await userEvent.click(screen.getByRole("option", { name: "Full name" }));
    expect(updateNodeConfig).toHaveBeenCalledWith("N", {
      table: tablePin,
      sort: { by: "name-col" },
    });
  });

  it("drops the old binding when choosing a new column", async () => {
    const { removeBinding } = renderForm({
      config: { table: tablePin, filters: [{ column_id: "old", op: "eq" }] },
      definition: filterStep(),
      bindings: [bound],
    });
    await userEvent.click(screen.getByRole("combobox", { name: "Column" }));
    await userEvent.click(screen.getByRole("option", { name: "Full name" }));
    expect(removeBinding).toHaveBeenCalledWith("N", "filters/0/value");
  });

  it("keeps a comma inside an equality operand, and a trigger filter static", () => {
    const { updateNodeConfig } = renderForm({
      config: { table: tablePin, filters: [filter] },
      definition: filterStep("trigger.table_record"),
    });
    expect(screen.queryByRole("button", { name: /from an earlier step/ })).toBeNull();
    fireEvent.change(screen.getByLabelText("Typed value"), { target: { value: "Smith, Jo" } });
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
      table: tablePin,
      filters: [{ ...filter, value: "Smith, Jo" }],
    });
  });

  it("offers a select column's options as the value, and leaves any other column typed", async () => {
    tableColumns.columns = [
      { id: "email-col", label: "Email", type: "text", archived: false, options: [] },
      {
        id: "status-col",
        label: "Status",
        type: "single_select",
        archived: false,
        options: [{ id: "o2", label: "Not worth sharing", archived: false }],
      },
    ];
    const table = { table_id: "table-id", schema_version: 1, column_ids: null };
    const { updateNodeConfig } = renderForm({
      config: {
        table,
        filters: [
          { column_id: "status-col", op: "eq" },
          { column_id: "email-col", op: "eq" },
        ],
      },
      definition: filterStep(),
    });

    expect(screen.getAllByLabelText("Typed value")).toHaveLength(1);
    await userEvent.click(screen.getByRole("combobox", { name: "Value" }));
    await userEvent.click(screen.getByRole("option", { name: "Not worth sharing" }));

    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
      table,
      filters: [
        { column_id: "status-col", op: "eq", value: "o2" },
        { column_id: "email-col", op: "eq" },
      ],
    });
  });

  it.each([
    ["Email", { column_id: "email-col", op: "contains" }],
    ["Done", { column_id: "done-col", op: "eq", value: true }],
  ])(
    "is chosen by name, saved as the column's id, and starts the row afresh for %s",
    async (label, row) => {
      tableColumns.columns = [
        { id: "email-col", label: "Email", type: "text", archived: false },
        { id: "done-col", label: "Done", type: "boolean", archived: false },
      ];
      const table = { table_id: "table-id", schema_version: 1, column_ids: null };
      const { updateNodeConfig } = renderForm({
        config: { table, filters: [{ column_id: "status-col", op: "in", value: ["o1"] }] },
        definition: filterStep(),
      });

      expect(screen.queryByLabelText("Column Id")).toBeNull();
      await userEvent.click(screen.getByRole("combobox", { name: "Column" }));
      await userEvent.click(screen.getByRole("option", { name: label }));

      expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { table, filters: [row] });
    },
  );

  it("waits for a table before offering any column", () => {
    renderForm({
      config: { filters: [{ op: "eq" }] },
      errors: new Map([["filters/0/column_id", "Not a live column of this table"]]),
      definition: filterStep(),
    });

    expect(screen.getByRole("combobox", { name: "Column" })).toBeDisabled();
    expect(screen.getByText("Choose a table first")).toBeInTheDocument();
    expect(screen.getByText("Not a live column of this table")).toBeInTheDocument();
  });

  it.each([
    ["table.record.exists", false],
    ["table.record.query", false],
    ["trigger.table_record", true],
  ])("%s offers the table's column list: %s", (id, pins) => {
    renderForm({ definition: filterStep(id) });
    expect(screen.queryByText("pins-columns") !== null).toBe(pins);
  });
});

it("offers the notification channels a notification step sends through", () => {
  renderForm({
    definition: makeDefinition({
      id: "notification.send",
      config_schema: {
        type: "object",
        properties: { channels: { type: "array", items: { type: "string" }, title: "Channels" } },
      },
    }),
  });

  expect(screen.getByText("Channels", { selector: "legend" })).toBeVisible();
});

it("keeps a file's own fields reachable while a legacy binding to one of them stands", () => {
  renderForm({
    bindings: [
      {
        target_node_id: "N",
        target_field: "file/file_id",
        source: { kind: "literal", value: "f1" },
      } as Binding,
    ],
    definition: makeDefinition({
      id: "convert.json_to_csv",
      input_schema: {
        type: "object",
        properties: { file: { $ref: "#/$defs/FileRef" } },
        required: ["file"],
        $defs: {
          FileRef: {
            type: "object",
            properties: {
              file_id: { type: "string" },
              content_type: { type: "string" },
              byte_size: { type: "integer" },
            },
            required: ["file_id", "content_type", "byte_size"],
          },
        },
      },
    }),
  });

  const summary = screen.getByText("File", { selector: "summary" });
  fireEvent.click(summary);
  expect(screen.getAllByText(/File ID/i).length).toBeGreaterThan(0);
});

it("writes the chosen HTTP authentication into the step's settings", async () => {
  const { updateNodeConfig } = renderForm({
    folded: true,
    definition: makeDefinition({
      id: "http.request",
      config_schema: {
        type: "object",
        properties: { auth: { type: "string", title: "Authentication" } },
      },
    }),
  });

  await userEvent.click(screen.getByRole("combobox", { name: /Authentication|Type/ }));
  await userEvent.click(screen.getByRole("option", { name: /Bearer/i }));

  expect(updateNodeConfig).toHaveBeenLastCalledWith(
    "N",
    expect.objectContaining({ auth: expect.objectContaining({ kind: "bearer" }) }),
  );
});

vi.mock("./reply-mailbox-picker", () => ({
  ReplyMailboxPicker: ({ onChange }: { onChange: (changes: Record<string, unknown>) => void }) => (
    <button onClick={() => onChange({ connection_id: "reviewed-mailbox" })}>
      Choose reply mailbox
    </button>
  ),
}));
it("writes the explicitly chosen mailbox into the await reply node", async () => {
  const form = renderForm({
    definition: makeDefinition({
      id: "flow.await_reply",
      config_schema: { type: "object", properties: { connection_id: { type: "string" } } },
    }),
  });
  await userEvent.click(screen.getByRole("button", { name: "Choose reply mailbox" }));
  expect(form.updateNodeConfig).toHaveBeenCalledWith(
    expect.any(String),
    expect.objectContaining({ connection_id: "reviewed-mailbox" }),
  );
});

it("uses group selection for an approval audience and saves group ids", () => {
  const { updateNodeConfig } = renderForm({
    definition: makeDefinition({
      id: "human.approval",
      config_schema: {
        type: "object",
        properties: {
          approver_group_ids: { type: "array", items: { type: "string" }, "x-resource": "group" },
        },
      },
    }),
    config: { approver_group_ids: ["finance"] },
  });
  expect(screen.getByText("approval-groups:finance")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "pick-approval-group" }));
  expect(updateNodeConfig).toHaveBeenCalledWith("N", { approver_group_ids: ["engineering"] });
});

it.each([
  { nodeId: "N", binding: null, requiresReview: true, expected: true },
  { nodeId: "other", binding: null, requiresReview: true, expected: false },
  { nodeId: "N", binding: 0, requiresReview: true, expected: false },
  { nodeId: "N", binding: null, requiresReview: false, expected: false },
])(
  "routes the matching config-table review to its picker: %j",
  ({ nodeId, binding, requiresReview, expected }) => {
    useWorkflowEditorStore.getState().setTableDrift([
      {
        nodeId,
        field: binding === null ? null : "rows",
        site: { nodeId, binding },
        requiresReview,
        rebound: { kind: "table", table_id: "t", column_ids: null, schema_version: 2 },
      },
    ]);
    try {
      renderForm({ config: { table: { table_id: "t", column_ids: null, schema_version: 1 } } });
      expect(screen.getByRole("button", { name: "set-table" })).toHaveAttribute(
        "data-requires-review",
        String(expected),
      );
    } finally {
      act(() => useWorkflowEditorStore.getState().setTableDrift([]));
    }
  },
);

it("replaces legacy decision credentials with the selected decision model profile", async () => {
  const { updateNodeConfig } = renderForm({
    definition: makeDefinition({
      id: "decide.yes_no",
      config_schema: {
        type: "object",
        properties: {
          model_profile_id: {
            type: "string",
            "x-resource": "model_profile",
            "x-model-purpose": "decision",
            title: "Model",
          },
          secret_id: { type: "string", "x-resource": "secret", title: "Legacy key" },
          model: { type: "string", title: "Legacy model" },
        },
      },
    }),
    config: { secret_id: "old-key", model: "old-model" },
  });
  await userEvent.click(screen.getByRole("button", { name: "pick-model" }));
  expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { model_profile_id: "m1" });
});

it("opens a saved condition and retains it when switching to its expression with help", async () => {
  const { updateNodeConfig } = renderForm({
    definition: makeDefinition({
      id: "data.filter",
      config_schema: {
        type: "object",
        properties: {
          condition: {
            type: "string",
            title: "Condition",
            "x-condition": "item",
            description: "Keep only active rows.",
          },
        },
        required: ["condition"],
      },
    }),
    config: { condition: "item.active" },
  });
  expect(screen.getByLabelText("Field of condition 1")).toHaveValue("active");
  await userEvent.click(screen.getByRole("button", { name: "Write it as an expression" }));
  expect(screen.getByRole("textbox", { name: /^Condition/ })).toHaveValue("item.active");
  expect(screen.getByText("Keep only active rows.")).toBeVisible();
  const input = screen.getByRole("textbox", { name: /^Condition/ });
  fireEvent.change(input, { target: { value: "" } });
  expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
});

it.each(["source", "item"])("updates and clears an expression rooted at %s", (root) => {
  const { updateNodeConfig } = renderForm({
    definition: makeDefinition({
      id: "data.map",
      config_schema: {
        type: "object",
        properties: { path: { type: "string", title: "Path", "x-expression": root } },
        required: ["path"],
      },
    }),
    config: root === "item" ? { path: "item.value" } : {},
    errors: new Map([["path", "Invalid path"]]),
  });
  const input = screen.getByRole("textbox", { name: "Path" });
  expect(screen.getByText("Invalid path")).toBeVisible();
  expect(input).toHaveValue(root === "item" ? "item.value" : "");
  fireEvent.change(input, { target: { value: root + ".price * 2" } });
  expect(updateNodeConfig).toHaveBeenLastCalledWith("N", { path: root + ".price * 2" });
  if (root === "item") {
    fireEvent.change(input, { target: { value: "" } });
    expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {});
  }
});

it("explains the input contract of a workflow called by another workflow", () => {
  renderForm({ definition: makeDefinition({ id: "trigger.workflow_call" }) });
  expect(screen.getByText(/Another workflow's Run a workflow step starts this one/)).toBeVisible();
});

it("keeps monetary transport descriptors out of the rendered config controls", () => {
  renderForm({
    definition: makeDefinition({
      id: "test.currency",
      config_schema: {
        type: "object",
        properties: {
          prompt: { type: "string", title: "Task instructions" },
          monetary_inputs: { type: "object", title: "Monetary Inputs", "x-internal": true },
          monetary_terms: { type: "object", title: "Monetary Terms", "x-internal": true },
        },
        required: ["prompt", "monetary_inputs"],
      },
    }),
    config: { prompt: "Read the project", monetary_terms: { max_cost_usd: { currency: "PLN" } } },
  });
  expect(screen.getByLabelText(/Task instructions/)).toHaveValue("Read the project");
  expect(screen.queryByText("Monetary Inputs")).toBeNull();
  expect(screen.queryByText("Monetary Terms")).toBeNull();
  expect(screen.queryByLabelText("Monetary Inputs")).toBeNull();
  expect(screen.queryByLabelText("Monetary Terms")).toBeNull();
});

it("retains invalid monetary input and explicitly clears a valid optional node limit", () => {
  const { updateNodeConfig } = renderForm({
    definition: makeDefinition({
      id: "agent.run",
      config_schema: {
        type: "object",
        properties: { max_cost_usd: { type: ["number", "null"], maximum: 5 } },
      },
    }),
    config: { max_cost_usd: 1 },
  });
  const input = screen.getByLabelText("Limit (USD)");
  fireEvent.change(input, { target: { value: "bad" } });
  expect(input).toBeInvalid();
  expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
    max_cost_usd: "bad",
    monetary_inputs: { max_cost_usd: { amount: "bad", currency: "USD" } },
  });
  fireEvent.change(input, { target: { value: "2" } });
  expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
    max_cost_usd: "2",
    monetary_inputs: { max_cost_usd: { amount: "2", currency: "USD" } },
  });
  fireEvent.change(input, { target: { value: "" } });
  expect(updateNodeConfig).toHaveBeenLastCalledWith("N", {
    max_cost_usd: null,
    monetary_inputs: {},
  });
});

describe("Teams Adaptive Card inputs", () => {
  function cardStep(id: string) {
    return makeDefinition({
      id,
      input_schema: {
        type: "object",
        properties: {
          text: { type: "string", title: "Message" },
          card_title: { anyOf: [{ type: "string" }, { type: "null" }] },
          card_label_1: { type: "string" },
          card_value_1: { type: "string" },
          card_completed: { type: "boolean", default: false },
          card_details: { type: "string" },
          card_link_url: { type: "string" },
        },
        required: ["text"],
      },
    });
  }
  it.each(["teams.message.send", "teams.message.update"])(
    "keeps %s text-only until fields are bound",
    async (id) => {
      const { upsertBinding } = renderForm({ definition: cardStep(id), folded: true });
      const section = screen.getByText("Teams Adaptive Card");
      expect(section.closest("details")).not.toHaveAttribute("open");
      await userEvent.click(section);
      await userEvent.type(screen.getByLabelText("Card title"), "A");
      expect(upsertBinding).toHaveBeenLastCalledWith({
        target_node_id: "N",
        target_field: "card_title",
        source: { kind: "literal", value: "A" },
      });
      expect(screen.getByLabelText("Label 1")).toBeVisible();
      expect(screen.getByLabelText("Value 1")).toBeVisible();
      expect(screen.getByLabelText("Link URL")).toBeVisible();
      expect(screen.getByText("Show as completed")).toBeVisible();
    },
  );
  it("reveals configured cards and keeps the original title binding", () => {
    renderForm({
      definition: cardStep("teams.message.update"),
      bindings: [
        {
          target_node_id: "N",
          target_field: "card_title",
          source: { kind: "literal", value: "Closed" },
        },
      ],
      disabled: true,
    });
    expect(screen.getByText("Teams Adaptive Card").closest("details")).toHaveAttribute("open");
    expect(screen.getByLabelText("Card title")).toHaveValue("Closed");
  });
});

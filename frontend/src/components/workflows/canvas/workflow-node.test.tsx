import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { makeDefinition, port } from "@/components/workflows/validation/fixtures";
import type {
  NodeInstance,
  WorkflowDetail,
  WorkflowGraph,
  WorkflowNodeRunRead,
} from "@/lib/workflows/types";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";
import { useWorkflowNodeStyleStore } from "@/stores/workflow-node-style-store";

import { WORKFLOW_APPS } from "@/components/workflows/apps";
import type { McpAppStep } from "@/components/workflows/use-app-connections";
import type { OrgMcpConnectionRecord } from "@/lib/org-mcp-connections-api";

import { PORT_Y } from "./node-size";
import { NodeRunOverlayProvider, summarizeNodeRuns } from "./run-overlay";
import { WorkflowCanvas } from "./workflow-canvas";
import { nodeSummary } from "./workflow-node";

const appConns = vi.hoisted(() => ({ list: null as OrgMcpConnectionRecord[] | null }));
const mcpApp = vi.hoisted(() => ({ step: null as McpAppStep | null }));
vi.mock("@/components/workflows/use-app-connections", () => ({
  useAppConnections: () => ({ connections: appConns.list, canConnect: false }),
  useMcpAppStep: () => mcpApp.step,
}));

// Adding a step reads the channel bots to start a reply wired; none are known here.
vi.mock("@/hooks/use-permissions", async (original) => ({
  ...(await original<typeof import("@/hooks/use-permissions")>()),
  usePermissions: () => ({ can: () => false }),
}));
vi.mock("@/hooks/use-channel-bots", async (original) => ({
  ...(await original<typeof import("@/hooks/use-channel-bots")>()),
  useChannelBots: () => ({ bots: [], isLoading: false, error: null }),
}));

/**
 * What a node card says about its step: a line of what it is set to do, its
 * policy, its labelled ports, and - on a run's canvas - what the run did with it.
 */

vi.mock("./node-resource", async (original) => ({
  ...(await original<typeof import("./node-resource")>()),
  AgentTile: ({ agentId }: { agentId: string }) => <span>face of {agentId}</span>,
  InlineAgentTile: ({ name }: { name: string }) => <span>own face of {name}</span>,
  ResourceLine: ({ pin }: { pin: { id: string } }) => <>uses {pin.id}</>,
}));

// The resize controls with their floor readable: `minHeight` is a prop, not a DOM attribute.
vi.mock("@xyflow/react", async (original) => {
  const real = await original<typeof import("@xyflow/react")>();
  return {
    ...real,
    NodeResizeControl: (props: React.ComponentProps<typeof real.NodeResizeControl>) => (
      <>
        <span
          hidden
          data-resize-position={props.position}
          data-resize-min-height={props.minHeight}
        />
        <real.NodeResizeControl {...props} />
      </>
    ),
  };
});

const store = useWorkflowEditorStore;

const IO = [port("in", "input", null), port("out", "output", null)];
const CATALOG = [
  makeDefinition({
    id: "logic.if",
    name: "If",
    kind: "control",
    ports: [port("in", "input", null), port("true", "output", null), port("false", "output", null)],
  }),
  makeDefinition({ id: "http.request", name: "HTTP", ports: IO }),
  makeDefinition({
    id: "error.raise",
    name: "Raise",
    category: "error",
    ports: [port("in", "input", null)],
  }),
  makeDefinition({
    id: "error.handle",
    name: "Handle",
    kind: "control",
    ports: [port("in", "input", null), port("default", "output", null)],
  }),
  makeDefinition({
    id: "control.foreach",
    name: "Loop",
    kind: "control",
    ports: [port("in", "input", null), port("done", "output", null)],
  }),
  makeDefinition({
    id: "data.map",
    name: "Map",
    category: "data",
    description: "Maps fields",
    ports: IO,
  }),
  makeDefinition({ id: "trigger.manual", name: "Manual", category: "triggers", ports: IO }),
  makeDefinition({ id: "trigger.gmail", name: "Gmail", category: "triggers", ports: IO }),
  makeDefinition({ id: "agent.run", name: "Agent", category: "agent", ports: IO }),
  makeDefinition({ id: "ai.classify", name: "Classify", category: "model", ports: IO }),
  makeDefinition({ id: "slack.message.send", name: "Send", category: "slack", ports: IO }),
  makeDefinition({ id: "human.approval", name: "Approval", category: "people", ports: IO }),
  makeDefinition({ id: "flow.wait", name: "Wait", category: "control", ports: IO }),
  makeDefinition({ id: "workflow.run", name: "Run a workflow", category: "control", ports: IO }),
  makeDefinition({ id: "mcp.call", name: "MCP call", category: "mcp", ports: IO }),
];

function instance(
  id: string,
  definitionId: string,
  extra: Partial<NodeInstance> = {},
): NodeInstance {
  return {
    id,
    definition_id: definitionId,
    definition_version: 1,
    config: {},
    layout: { x: 0, y: 0 },
    ...extra,
  };
}

const WORKFLOW: WorkflowDetail = {
  id: "wf",
  slug: "wf",
  name: "WF",
  description: null,
  status: "draft",
  visibility: "private",
  owner_user_id: null,
  current_version_id: null,
  live_trigger: null,
  tags: [],
  trigger_active: null,
  draft_revision: 0,
  entry_node: null,
  step_count: 0,
  last_run: null,
  created_at: null,
  updated_at: null,
  draft_graph: null,
  can_edit: true,
  settings: {
    timezone: "UTC",
    default_deadline_seconds: null,
    error_workflow_id: null,
    run_retention_days: null,
    keep_succeeded_runs: true,
    max_concurrent_runs: null,
    run_budget_usd: null,
    monthly_budget_usd: null,
    error_workflow_run_as: null,
  },
};

function seed(nodes: NodeInstance[], extra: Partial<WorkflowGraph> = {}): void {
  store.getState().seedGraph({
    entry_node_id: nodes[0]?.id ?? "",
    nodes,
    edges: [],
    bindings: [],
    scopes: [],
    ...extra,
  });
}

beforeEach(() => {
  mcpApp.step = null;
  appConns.list = null;
  store.getState().teardown();
  useWorkflowNodeStyleStore.setState({ style: "colour" });
});

describe("a node card", () => {
  it("shows the agent a step runs as its face, and names what a step works with", () => {
    seed([
      instance("a", "data.map", { config: { agent: { agent_id: "a1", version_id: "v1" } } }),
      instance("t", "data.map", { config: { table: { table_id: "t1" } } }),
      instance("o", "data.map", { config: { inline: { name: "Lead scorer" } } }),
    ]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    expect(screen.getByText("face of a1")).toBeInTheDocument();
    expect(screen.getByText("own face of Lead scorer")).toBeInTheDocument();
    expect(screen.getByText("uses a1")).toBeInTheDocument();
    expect(screen.getByText("uses t1")).toBeInTheDocument();
  });

  it("says what each kind of step is set to do", () => {
    seed([
      instance("i", "logic.if", {
        config: { condition: "value.score >= `80` || contains(value.tags || '', 'vip')" },
      }),
      instance("i2", "logic.if", { config: { condition: "length(value.tags) > `2`" } }),
      instance("h", "http.request", {
        config: { url: "https://api.example.com/x", method: "POST" },
      }),
      instance("h2", "http.request", { config: { url: "not a url" } }),
      instance("r", "error.raise", { config: { code: "REJECTED" } }),
      instance("e", "error.handle", { config: { branches: [{ name: "gone" }] } }),
      instance("f", "control.foreach", { config: { item_error_policy: "collect" } }),
      instance("m", "data.map", { config: { mappings: [{}, {}] } }),
    ]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    // A condition the builder could have written reads as one; any other is shown as code.
    expect(screen.getByText("score ≥ 80 or tags contains vip")).not.toHaveClass("font-mono");
    expect(screen.getByText("length(value.tags) > `2`")).toHaveClass("font-mono");
    expect(screen.getByText("POST api.example.com")).toBeTruthy();
    expect(screen.getByText("GET not a url")).toBeTruthy();
    expect(screen.getByText("REJECTED")).toBeTruthy();
    expect(screen.getByText("1 branch and default")).toBeTruthy();
    expect(screen.getByText("Collects failed items and carries on")).toBeTruthy();
    expect(screen.getByText("2 fields")).toBeTruthy();
  });

  it("sums up a switch and a filter", () => {
    const t = ((key: string, values?: Record<string, unknown>) =>
      `${key}:${JSON.stringify(values ?? {})}`) as unknown as Parameters<typeof nodeSummary>[1];
    const summary = (definitionId: string, config: Record<string, unknown>) =>
      nodeSummary({ ...instance("x", definitionId), config }, t);
    expect(summary("logic.switch", { rules: [{}, {}] })).toBe('nodeSummaryRules:{"count":2}');
    expect(summary("logic.switch", {})).toBe('nodeSummaryRules:{"count":0}');
    expect(summary("logic.split", { branches: [{ name: "a" }, { name: "b" }] })).toBe(
      'nodeSummarySplitBranches:{"count":2}',
    );
    expect(summary("logic.split", {})).toBe('nodeSummarySplitBranches:{"count":0}');
    // A wait's time is the band's to say, not the summary's.
    expect(summary("flow.wait", { seconds: 30 })).toBeNull();
    expect(summary("data.filter", { condition: "item.ok" })).toBe("ok conditionOps.notEmpty:{}");
    expect(summary("data.filter", { condition: "!item.gone && item == 'x'" })).toBe(
      "gone conditionOps.empty:{}nodeSummaryAnd:{}item = x",
    );
    expect(summary("data.filter", {})).toBeNull();
    expect(summary("mcp.call", { tool: "find_contact" })).toBe("find_contact");
    expect(summary("mcp.call", { tool: "" })).toBeNull();
  });

  it("says what a Transform step and a schedule are set to do", () => {
    const t = ((key: string, values?: Record<string, unknown>) =>
      `${key}:${JSON.stringify(values ?? {})}`) as unknown as Parameters<typeof nodeSummary>[1];
    const summary = (definitionId: string, config: Record<string, unknown>) =>
      nodeSummary({ ...instance("x", definitionId), config }, t);

    expect(summary("transform.limit", { count: 3 })).toBe('nodeSummaryFirst:{"count":3}');
    expect(summary("transform.limit", { count: 2, from_end: true })).toBe(
      'nodeSummaryLast:{"count":2}',
    );
    expect(summary("transform.limit", {})).toBeNull();
    expect(
      summary("transform.sort", {
        by: [{ field: "score", descending: true }, { field: "name" }, "junk"],
      }),
    ).toBe('nodeSummarySort:{"fields":"score ↓, name ↑"}');
    expect(summary("transform.sort", {})).toBeNull();
    expect(summary("transform.remove_duplicates", { fields: ["email"] })).toBe(
      'nodeSummaryUniqueBy:{"fields":"email"}',
    );
    expect(summary("transform.remove_duplicates", { fields: [] })).toBe("nodeSummaryUnique:{}");
    expect(summary("transform.aggregate", { fields: ["email", ""] })).toBe(
      'nodeSummaryAggregate:{"fields":"email"}',
    );
    expect(summary("transform.aggregate", { fields: "email" })).toBeNull();
    expect(summary("transform.split_out", { field: "lines" })).toBe(
      'nodeSummarySplitOut:{"field":"lines"}',
    );
    expect(summary("transform.split_out", {})).toBeNull();
    expect(
      summary("transform.summarize", {
        summaries: [{ operation: "sum", field: "amount" }],
        group_by: ["region"],
      }),
    ).toBe(
      'nodeSummaryGrouped:{"what":"nodeSummaryOperation.sum:{\\"field\\":\\"amount\\"}","groups":"region"}',
    );
    expect(summary("transform.summarize", { summaries: [{ operation: "count" }] })).toBe(
      'nodeSummaryOperation.count:{"field":""}',
    );
    expect(summary("transform.summarize", { summaries: [] })).toBeNull();
    expect(summary("transform.edit_fields", { set: [{}, {}] })).toBe('nodeSummarySets:{"count":2}');
    expect(summary("transform.edit_fields", {})).toBeNull();
    expect(summary("transform.date_time", { operation: "add", amount: 2, unit: "hours" })).toBe(
      'nodeSummaryAdds:{"span":"nodeSummaryUnit.hours:{\\"count\\":2}"}',
    );
    expect(summary("transform.date_time", { operation: "subtract" })).toBe(
      'nodeSummarySubtracts:{"span":"nodeSummaryUnit.days:{\\"count\\":0}"}',
    );
    expect(summary("transform.date_time", { operation: "format" })).toBe("nodeSummaryFormats:{}");
    expect(summary("transform.date_time", {})).toBe("nodeSummaryNow:{}");
    expect(summary("transform.crypto", { operation: "uuid" })).toBe("nodeSummaryCrypto.uuid:{}");
    expect(summary("transform.crypto", {})).toBeNull();

    expect(summary("trigger.schedule", { schedule_kind: "interval", interval_seconds: 7200 })).toBe(
      'nodeSummaryEvery.hours:{"count":2}',
    );
    expect(
      summary("trigger.schedule", { schedule_kind: "cron", cron_expression: "30 9 * * *" }),
    ).toBe('nodeSummaryDaily:{"time":"09:30"}');
    expect(
      summary("trigger.schedule", { schedule_kind: "cron", cron_expression: "0 9 * * 1-5" }),
    ).toBe("0 9 * * 1-5");
  });

  it("sets a crontab in monospace, and names a renamed step's kind under it", () => {
    seed([
      instance("s", "trigger.schedule", {
        config: { schedule_kind: "cron", cron_expression: "0 9 * * 1-5" },
      }),
      instance("m", "data.map", { label: "Tidy the lead" }),
    ]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);
    expect(screen.getByText("0 9 * * 1-5")).toHaveClass("font-mono");
    expect(screen.getByText("Tidy the lead")).toBeInTheDocument();
    // Its own name on top, the kind of step it is above it.
    expect(screen.getByText("Data · Map")).toBeInTheDocument();
  });

  it("says what kind of step it is above the name, keeping its description for a hover", () => {
    seed([
      instance("m", "data.map", { label: "Tidy" }),
      instance("f", "control.foreach", { label: "Each lead" }),
      instance("e", "error.handle"),
      // No URL, no condition, a step the switch does not know: nothing to say.
      instance("h", "http.request"),
      instance("i", "logic.if"),
      instance("r", "error.raise", { config: { code: "" } }),
      instance("u", "unknown.kind", { label: "Mystery" }),
    ]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);
    expect(screen.getByText("Data · Map").getAttribute("title")).toBe("Maps fields");
    expect(screen.getByText("Flow · Loop")).toBeTruthy();
    expect(screen.getByText("Flow · unknown.kind")).toBeTruthy();
    expect(screen.getByText("Stops at the first failed item")).toBeTruthy();
    expect(screen.getByText("Default branch only")).toBeTruthy();
  });

  it("goes by the name the builder gave, and marks a note, pinned data and a step that is off", () => {
    seed([
      instance("i", "logic.if", { config: { condition: "value.ok" } }),
      instance("m", "data.map", {
        label: "Tidy the lead",
        notes: "For the EU team",
        disabled: true,
        pinned_output: { values: {} },
      }),
    ]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    expect(screen.getByText("Tidy the lead")).toBeInTheDocument();
    expect(screen.getByTitle("For the EU team")).toHaveAttribute("aria-label", "Has a note");
    expect(screen.getByLabelText(/Switched off/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Has pinned data/)).toBeInTheDocument();
  });

  it("warns on a pin whose step was edited since, never on an old pin or a step that is off", () => {
    seed([
      instance("m", "data.map", { pinned_output: { a: 1 }, pin_digest: "00000000" }),
      instance("n", "data.map", { pinned_output: { a: 1 } }),
      instance("o", "data.map", {
        pinned_output: { a: 1 },
        pin_digest: "00000000",
        disabled: true,
      }),
    ]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    expect(screen.getAllByLabelText("Edited since pinned")).toHaveLength(1);
    expect(screen.getAllByLabelText(/Has pinned data/)).toHaveLength(2);
    // Said in words under the card too, not only by the pin's colour.
    expect(screen.getAllByText("Edited since pinned")).toHaveLength(1);
  });

  it("shows a policy and the error port it gives the step", () => {
    seed([
      instance("m", "data.map", {
        policy: { timeout_seconds: 30, retry: { max_attempts: 3 }, on_error: "route" },
      }),
    ]);
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);
    expect(screen.getByText("30s limit")).toBeTruthy();
    expect(screen.getByText("3 tries")).toBeTruthy();
    expect(screen.getByText("Handles errors")).toBeTruthy();
    expect(container.querySelector('[data-port-variant="error"]')).not.toBeNull();
  });

  it("puts a step's one input and one output level with its name, summary or not", () => {
    seed([instance("a", "data.map"), instance("b", "data.map")]);
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);
    const ports = [
      ...container.querySelectorAll<HTMLElement>(
        '[data-port-variant="input"], [data-port-variant="output"]',
      ),
    ];
    expect(ports.length).toBeGreaterThan(0);
    for (const port of ports) expect(port.style.top).toBe(`${PORT_Y}px`);
  });

  it("keeps a wired output and its + level with the name, beside a quick log too", () => {
    seed(
      [
        instance("a", "data.map", { quick_log: { message: "m", outputs: null } }),
        instance("b", "data.map"),
      ],
      {
        edges: [
          {
            id: "e",
            source_node_id: "a",
            source_port: "out",
            target_node_id: "b",
            target_port: "in",
          },
        ],
      },
    );
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);
    const card = container.querySelector('[data-node-id="a"]') as HTMLElement;

    const output = card.querySelector<HTMLElement>('[data-port-variant="output"]');
    // On the strip's outer edge, at the input's height rather than the card's middle.
    expect(output?.style.top).toBe(`${PORT_Y}px`);
    expect(output?.style.right).toBe("-21px");
    const add = card.querySelector('button[aria-label^="Add a step or a branch after"]');
    expect(add?.closest<HTMLElement>("[style]")?.style.top).toBe(`${PORT_Y}px`);
  });

  it("starts a connection without selecting the step it starts from", () => {
    seed([instance("a", "data.map"), instance("b", "data.map")]);
    // xyflow keeps a node hidden until it is measured, which jsdom never does, so
    // the buttons are found by label rather than by role.
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);
    const button = (label: string) =>
      container.querySelector(`button[aria-label="${label}"]`) as HTMLElement;
    fireEvent.click(button("Start a connection from Map port out"));
    expect(store.getState().selection.nodeIds).toEqual([]);
    fireEvent.click(button("Complete the connection to Map port in"));
    expect(store.getState().graph?.edges).toHaveLength(1);
  });

  it("opens a loop body, counting its steps, without selecting the loop", () => {
    seed([instance("f", "control.foreach"), instance("m", "data.map", { scope_id: "f" })], {
      scopes: [
        {
          scope_node_id: "f",
          body_node_ids: ["m"],
          exit_node_id: "f",
          exit_port: "done",
        },
      ],
    });
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);
    expect(screen.getByText("1 step")).toBeTruthy();
    fireEvent.click(
      container.querySelector('button[aria-label="Open the body of Loop"]') as HTMLElement,
    );
    expect(store.getState().scopePath).toEqual(["f"]);
    expect(store.getState().selection.nodeIds).toEqual([]);
  });
});

describe("a node card by family", () => {
  const family = (container: HTMLElement, id: string) =>
    container.querySelector(`[data-node-id="${id}"]`);
  const FAMILIES: Array<[string, string, string]> = [
    ["trigger.manual", "start", "Start · Manual"],
    ["agent.run", "ai", "AI · Agent"],
    ["ai.classify", "ai", "AI · Classify"],
    ["human.approval", "flow", "Flow · Approval"],
    ["data.map", "data", "Data · Map"],
    ["slack.message.send", "apps", "Apps · Send"],
    ["error.raise", "error", "Error · Raise"],
  ];

  it("says the family alone over a step still called by its kind's name", () => {
    seed([instance("m", "data.map"), instance("l", "data.map", { label: "Tidy the lead" })]);
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    const label = (id: string) => family(container, id)?.querySelector('[data-slot="node-header"]');
    expect(label("m")?.textContent).toBe("Data");
    expect(label("l")?.textContent).toBe("Data · Map");
  });

  it("labels each step by its family and kind, and marks the family on the card", () => {
    seed(
      FAMILIES.map(([definitionId], index) =>
        instance(`n${index}`, definitionId, { label: `Step ${index}` }),
      ),
    );
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    FAMILIES.forEach(([, expected, label], index) => {
      expect(family(container, `n${index}`)).toHaveAttribute("data-node-family", expected);
      expect(screen.getByText(label)).toBeInTheDocument();
    });
  });

  // The header's glyph, and the step's own icon at the start of the body's first row.
  const glyph = (container: HTMLElement, id: string) =>
    family(container, id)?.querySelector('[data-slot="node-header"] svg');
  const stepIcon = (container: HTMLElement, id: string) =>
    family(container, id)?.querySelector('[data-slot="node-body"] > div svg');

  it("draws each family's glyph and label in its ink, and every step's own icon muted", () => {
    seed(
      FAMILIES.map(([definitionId], index) =>
        instance(`n${index}`, definitionId, { label: `Step ${index}` }),
      ),
    );
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    expect(glyph(container, "n1")?.getAttribute("class")).toContain("--family-ai-ink");
    expect(glyph(container, "n4")?.getAttribute("class")).toContain("--family-data-ink");
    expect(glyph(container, "n3")?.getAttribute("class")).toContain("text-muted-foreground");
    expect(screen.getByText("AI · Agent").className).toContain("--family-ai-ink");
    // Not the shared destructive token: its 3.05:1 on the dark card is too faint for small text.
    expect(screen.getByText("Error · Raise").className).toContain("--family-error-ink");
    expect(screen.getByText("Flow · Approval")).toHaveClass("text-muted-foreground");
    FAMILIES.forEach((_, index) => {
      // Small and muted in every family: the header carries the family's colour.
      expect(stepIcon(container, `n${index}`)).toHaveClass("size-4", "text-muted-foreground");
    });
    // No coloured tile in the card any more: that is the picker's and the dialog's.
    expect(container.querySelector("[data-node-id] span[data-node-family]")).toBeNull();
  });

  it("draws a grey glyph and label in Simple, in the same silhouette", () => {
    useWorkflowNodeStyleStore.setState({ style: "simple" });
    seed(
      FAMILIES.map(([definitionId], index) =>
        instance(`n${index}`, definitionId, { label: `Step ${index}` }),
      ),
    );
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    expect(glyph(container, "n1")?.getAttribute("class")).toContain("text-muted-foreground");
    expect(glyph(container, "n1")?.getAttribute("class")).not.toContain("--family");
    expect(screen.getByText("AI · Agent")).toHaveClass("text-muted-foreground");
    expect(screen.getByText("Data · Map")).toHaveClass("text-muted-foreground");
    expect(family(container, "n0")?.className).toBe(family(container, "n1")?.className);
  });

  it("draws every family in one shape: a header tinted in its colour over a plain body", () => {
    seed(
      FAMILIES.map(([definitionId], index) =>
        instance(`n${index}`, definitionId, { label: `Step ${index}` }),
      ),
    );
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);
    const parts = (id: string) => {
      const card = family(container, id) as HTMLElement;
      const header = card.querySelector(':scope > [data-slot="node-header"]') as HTMLElement;
      const body = card.querySelector(':scope > [data-slot="node-body"]') as HTMLElement;
      return { card, header, body };
    };
    // The family's own tint and line, taken out: what is left is the shape.
    const shape = (element: HTMLElement) =>
      element.className.replace(/(?:bg|border)-\[var\(--family-[a-z]+-(?:subtle|line)\)\]/g, "");

    const first = parts("n0");
    expect(first.card).toHaveClass("bg-card", "rounded-xl", "border");
    expect(first.card.className).not.toContain("rounded-l-");
    // One card, not a shell around a second one.
    expect(first.body.className).not.toMatch(/\b(bg-card|border|rounded-xl)\b/);
    // The header comes before the body, and the step's name lives in the body.
    expect(first.header.compareDocumentPosition(first.body)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    FAMILIES.forEach(([, , label], index) => {
      const { card, header, body } = parts(`n${index}`);
      const name = card.dataset.nodeFamily;
      expect(header).toHaveTextContent(label);
      expect(within(body).getByText(`Step ${index}`)).toBeInTheDocument();
      // The header is tinted, and the card bordered, in the family's own colour.
      expect(header).toHaveClass(`bg-[var(--family-${name}-subtle)]`);
      expect(card).toHaveClass(`border-[var(--family-${name}-line)]`);
      // Otherwise no family shapes its card.
      expect(shape(card)).toBe(shape(first.card));
      expect(shape(header)).toBe(shape(first.header));
      expect(body.className).toBe(first.body.className);
    });
  });

  it("never lets a family draw a ring round its card", () => {
    seed(
      FAMILIES.map(([definitionId], index) =>
        instance(`n${index}`, definitionId, { label: `Step ${index}` }),
      ),
    );
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    for (let index = 0; index < FAMILIES.length; index += 1) {
      const card = family(container, `n${index}`) as HTMLElement;
      const classes = card.className.split(/\s+/);
      // A ring is the selection's or a run's; a family has only its line.
      expect(classes.filter((name) => /^ring-/.test(name))).toEqual([]);
      expect(classes.filter((name) => /^border-/.test(name))).toEqual([
        `border-[var(--family-${card.dataset.nodeFamily}-line)]`,
      ]);
    }
  });

  it("keeps the run state's border on a family's card", () => {
    seed([instance("a", "agent.run")]);
    const rows = summarizeNodeRuns([
      {
        id: "1",
        node_instance_id: "a",
        scope_path: [],
        status: "waiting",
        waiting_reason: "approval",
        attempts: 1,
        cost: 0,
        error: null,
        output: null,
        last_attempt_status: null,
        late_output: null,
        started_at: null,
        ended_at: null,
      },
    ]);
    const { container } = render(
      <NodeRunOverlayProvider value={{ summaries: rows, live: false, watched: false }}>
        <WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} readOnly />
      </NodeRunOverlayProvider>,
    );

    const card = family(container, "a");
    expect(card).toHaveAttribute("data-node-family", "ai");
    expect(card).toHaveClass("border-[var(--domain-admin)]", "ring-[var(--domain-admin-line)]");
    expect(card?.className).not.toContain("domain-build");
  });

  it("puts the model profile or the agent's name before what the step does", () => {
    seed([
      instance("m", "http.request", {
        config: { model_profile_id: "p1", url: "https://api.example.com/x" },
      }),
    ]);
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    const line = container.querySelector('[data-node-id="m"] p.text-muted-foreground');
    expect(line?.textContent).toBe("uses p1GET api.example.com");
  });

  it("separates the resource from the summary with a dot, when there are both", () => {
    seed([
      instance("a", "http.request", {
        config: { table: { table_id: "t1" }, url: "https://api.example.com/x" },
      }),
      instance("b", "data.map", { config: { table: { table_id: "t2" } } }),
    ]);
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    expect(screen.getByText("uses t1").className).toContain("after:content");
    expect(screen.getByText("uses t2").className).not.toContain("after:content");
    expect(container.querySelector('[data-node-id="a"]')).toHaveTextContent("GET api.example.com");
  });
});

describe("a node card's waits band", () => {
  const band = (container: HTMLElement, id: string) =>
    container.querySelector(`[data-node-id="${id}"] [role="note"]`);
  const draw = (nodes: NodeInstance[], extra: Partial<WorkflowGraph> = {}) => {
    seed(nodes, extra);
    return render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />).container;
  };

  it("says a step waits for a person, in rose", () => {
    const container = draw([instance("h", "human.approval")]);

    expect(band(container, "h")).toHaveTextContent("Waits for a person");
    expect(band(container, "h")).toHaveAttribute(
      "aria-label",
      "Can pause the run. Waits for a person",
    );
    expect(band(container, "h")?.className).toContain("--domain-admin");
  });

  it("is a row of the body under the name, taking the body's corners when it is last", () => {
    const container = draw([instance("h", "human.approval")]);

    const row = band(container, "h") as HTMLElement;
    expect(row.parentElement).toHaveAttribute("data-slot", "node-body");
    expect(row.previousElementSibling).toHaveTextContent("Approval");
    expect(row).toHaveClass("border-t", "last:rounded-b-[11px]");
  });

  it("says how long a wait lasts, in the largest whole unit", () => {
    const container = draw([
      instance("d", "flow.wait", { config: { seconds: 172_800 } }),
      instance("h", "flow.wait", { config: { seconds: 3_600 } }),
      instance("m", "flow.wait", { config: { seconds: 120 } }),
      instance("s", "flow.wait", { config: { seconds: 90 } }),
      instance("o", "flow.wait", { config: { seconds: 1 } }),
    ]);

    expect(band(container, "d")).toHaveTextContent("Waits 2 days");
    expect(band(container, "h")).toHaveTextContent("Waits 1 hour");
    expect(band(container, "m")).toHaveTextContent("Waits 2 minutes");
    expect(band(container, "s")).toHaveTextContent("Waits 90 seconds");
    expect(band(container, "o")).toHaveTextContent("Waits 1 second");
    expect(band(container, "d")?.className).toContain("bg-muted");
  });

  it("says a wait ends on a call, which wins over a duration, or at a bound time", () => {
    const container = draw(
      [
        instance("c", "flow.wait", { config: { seconds: 60, until_called: true } }),
        instance("u", "flow.wait"),
        instance("x", "flow.wait"),
      ],
      {
        bindings: [
          {
            target_node_id: "u",
            target_field: "until",
            source: { kind: "literal", value: "2026-11-01T00:00:00Z" },
          } as WorkflowGraph["bindings"][number],
          {
            target_node_id: "x",
            target_field: "other",
            source: { kind: "literal", value: 1 },
          } as WorkflowGraph["bindings"][number],
        ],
      },
    );

    expect(band(container, "c")).toHaveTextContent("Waits for a call");
    expect(band(container, "u")).toHaveTextContent("Waits until a time");
    // A bound field that is not the time says nothing about waiting.
    expect(band(container, "x")).toBeNull();
  });

  it("says an MCP call asks first, by its approval setting, and says nothing when it never does", () => {
    const container = draw([
      instance("w", "mcp.call", { config: { approval: "writes" } }),
      instance("d", "mcp.call"),
      instance("a", "mcp.call", { config: { approval: "all" } }),
      instance("n", "mcp.call", { config: { approval: "none" } }),
    ]);

    expect(band(container, "w")).toHaveTextContent("Asks before writes");
    expect(band(container, "d")).toHaveTextContent("Asks before writes");
    expect(band(container, "a")).toHaveTextContent("Asks before every call");
    expect(band(container, "a")?.className).toContain("--domain-admin");
    expect(band(container, "n")).toBeNull();
  });

  it("gives an agent step no band, and a plain step none either", () => {
    const container = draw([instance("a", "agent.run"), instance("m", "data.map")]);

    expect(band(container, "a")).toBeNull();
    expect(band(container, "m")).toBeNull();
  });

  it("keeps a band neutral in Simple", () => {
    useWorkflowNodeStyleStore.setState({ style: "simple" });
    const container = draw([instance("h", "human.approval")]);

    expect(band(container, "h")).toHaveTextContent("Waits for a person");
    expect(band(container, "h")?.className).toContain("bg-muted");
    expect(band(container, "h")?.className).not.toContain("--domain-admin");
  });

  it("keeps an MCP call's band neutral in Simple", () => {
    useWorkflowNodeStyleStore.setState({ style: "simple" });
    const container = draw([instance("w", "mcp.call", { config: { approval: "all" } })]);

    expect(band(container, "w")).toHaveTextContent("Asks before every call");
    expect(band(container, "w")?.className).toContain("bg-muted");
    expect(band(container, "w")?.className).not.toContain("--domain-admin");
  });

  it("says a wait whose time is bound from an earlier step waits a set time", () => {
    const container = draw([instance("b", "flow.wait", { config: { seconds: 60 } })], {
      bindings: [
        {
          target_node_id: "b",
          target_field: "seconds",
          source: { kind: "literal", value: 5 },
        } as WorkflowGraph["bindings"][number],
      ],
    });

    expect(band(container, "b")).toHaveTextContent("Waits a set time");
  });

  it("says a workflow step waits for the one it calls, unless told not to", () => {
    const container = draw([
      instance("w", "workflow.run", { config: { workflow_id: "x" } }),
      instance("t", "workflow.run", { config: { workflow_id: "x", wait: true } }),
      instance("n", "workflow.run", { config: { workflow_id: "x", wait: false } }),
    ]);

    expect(band(container, "w")).toHaveTextContent("Waits for the called workflow");
    expect(band(container, "t")).toHaveTextContent("Waits for the called workflow");
    expect(band(container, "w")?.className).toContain("bg-muted");
    expect(band(container, "n")).toBeNull();
  });

  it("says nothing of a wait with nothing set", () => {
    const container = draw([instance("w", "flow.wait")]);

    expect(band(container, "w")).toBeNull();
  });
});

describe("a node card's +", () => {
  it("adds the chosen step after that output, wired to it, and selects it", async () => {
    seed([instance("i", "logic.if")]);
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    // xyflow keeps an unmeasured node out of the accessibility tree in jsdom.
    await userEvent.click(
      container.querySelector('button[aria-label="Add a step after If (false)"]') as HTMLElement,
    );
    // Map is the only step of its group, so the picker offers it at the top.
    await userEvent.click(await screen.findByText("Map"));

    const graph = store.getState().graph;
    expect(graph?.nodes.map((node) => node.definition_id)).toEqual(["logic.if", "data.map"]);
    expect(graph?.edges).toEqual([
      expect.objectContaining({ source_node_id: "i", source_port: "false" }),
    ]);
    expect(store.getState().selection.nodeIds).toEqual([graph?.nodes[1]?.id]);
  });

  it("adds an app's action as an MCP call set up for its connection and tool", async () => {
    appConns.list = [
      {
        id: "c1",
        name: "gmail-dev",
        label: null,
        catalog_key: "google-workspace",
        is_enabled: true,
        allowed_tools: null,
        last_tools: [{ name: "draft_gmail_message", description: "Draft" }],
      } as OrgMcpConnectionRecord,
    ];
    seed([instance("m", "data.map")]);
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    await userEvent.click(
      container.querySelector('button[aria-label="Add a step after Map (out)"]') as HTMLElement,
    );
    await userEvent.click(await screen.findByText("Mail trigger and Gmail actions"));
    await userEvent.click(screen.getByRole("option", { name: /Create draft/ }));

    const graph = store.getState().graph;
    const added = graph?.nodes[1];
    expect(added?.definition_id).toBe("mcp.call");
    expect(added?.config).toEqual({ connection_id: "c1", tool: "draft_gmail_message" });
    expect(graph?.edges).toEqual([
      expect.objectContaining({ source_node_id: "m", target_node_id: added?.id }),
    ]);
  });

  it("puts the step into an output's connection, before the step it led to", async () => {
    seed([instance("i", "logic.if"), instance("m", "data.map", { layout: { x: 320, y: 0 } })], {
      edges: [
        {
          id: "e1",
          source_node_id: "i",
          source_port: "true",
          target_node_id: "m",
          target_port: "in",
        },
      ],
    });
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    await userEvent.click(
      container.querySelector(
        'button[aria-label="Add a step or a branch after If (true)"]',
      ) as HTMLElement,
    );
    expect(screen.getByRole("radio", { name: "Insert before Map" })).toBeChecked();
    await userEvent.type(screen.getByPlaceholderText("Search steps"), "HTTP");
    await userEvent.click(await screen.findByText("HTTP"));

    const graph = store.getState().graph;
    const added = graph?.nodes.find((node) => node.definition_id === "http.request");
    expect(graph?.edges).toHaveLength(2);
    expect(graph?.edges).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          source_node_id: "i",
          source_port: "true",
          target_node_id: added?.id,
        }),
        expect.objectContaining({ source_node_id: added?.id, target_node_id: "m" }),
      ]),
    );
  });

  it("branches instead when the chosen step cannot carry the connection on", async () => {
    seed([instance("i", "logic.if"), instance("m", "data.map", { layout: { x: 320, y: 0 } })], {
      edges: [
        {
          id: "e1",
          source_node_id: "i",
          source_port: "true",
          target_node_id: "m",
          target_port: "in",
        },
      ],
    });
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    await userEvent.click(
      container.querySelector(
        'button[aria-label="Add a step or a branch after If (true)"]',
      ) as HTMLElement,
    );
    await userEvent.type(screen.getByPlaceholderText("Search steps"), "Raise");
    await userEvent.click(await screen.findByText("Raise"));

    const graph = store.getState().graph;
    const added = graph?.nodes.find((node) => node.definition_id === "error.raise");
    expect(graph?.edges).toEqual([
      expect.objectContaining({ id: "e1", target_node_id: "m" }),
      expect.objectContaining({ source_node_id: "i", target_node_id: added?.id }),
    ]);
  });

  it("adds a parallel branch beside what follows when asked to", async () => {
    seed([instance("i", "logic.if"), instance("m", "data.map", { layout: { x: 320, y: 0 } })], {
      edges: [
        {
          id: "e1",
          source_node_id: "i",
          source_port: "true",
          target_node_id: "m",
          target_port: "in",
        },
      ],
    });
    const { container } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    await userEvent.click(
      container.querySelector(
        'button[aria-label="Add a step or a branch after If (true)"]',
      ) as HTMLElement,
    );
    await userEvent.click(screen.getByRole("radio", { name: "Add a parallel branch" }));
    await userEvent.type(screen.getByPlaceholderText("Search steps"), "HTTP");
    await userEvent.click(await screen.findByText("HTTP"));

    const graph = store.getState().graph;
    const added = graph?.nodes.find((node) => node.definition_id === "http.request");
    expect(graph?.edges).toEqual([
      expect.objectContaining({ id: "e1", target_node_id: "m" }),
      expect.objectContaining({
        source_node_id: "i",
        source_port: "true",
        target_node_id: added?.id,
      }),
    ]);
  });

  it("marks a deciding step none of whose outcomes leads on, but not on a read-only canvas", () => {
    const deciding = CATALOG.map((definition) =>
      definition.id === "logic.if" ? { ...definition, exclusive_branches: true } : definition,
    );
    seed([instance("i", "logic.if")]);
    const editing = render(<WorkflowCanvas workflow={WORKFLOW} catalog={deciding} />);
    const badge = editing.container.querySelector(
      '[data-node-id="i"] button[aria-label="1 thing worth a look"]',
    ) as HTMLElement;
    expect(badge).toBeTruthy();
    // A click opens the step, where the warning is said in full.
    fireEvent.click(badge);
    expect(store.getState().editingNodeId).toBe("i");
    editing.unmount();

    const readOnly = render(<WorkflowCanvas workflow={WORKFLOW} catalog={deciding} readOnly />);
    expect(readOnly.container.querySelector('button[aria-label$="worth a look"]')).toBeNull();
  });

  it("sits beside a single output too, and is not offered on a read-only canvas", () => {
    seed([instance("m", "data.map")]);
    const first = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);
    expect(
      first.container.querySelector('button[aria-label="Add a step after Map (out)"]'),
    ).toBeTruthy();
    first.unmount();

    const readOnly = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} readOnly />);
    expect(readOnly.container.querySelector('button[aria-label^="Add a step after"]')).toBeNull();
  });
});

describe("a node card on a run's canvas", () => {
  it("says what the run did with it, and fades what the run never reached", () => {
    seed([instance("a", "data.map"), instance("b", "data.map"), instance("c", "data.map")]);
    const summaries = summarizeNodeRuns([
      {
        id: "1",
        node_instance_id: "a",
        scope_path: [],
        status: "failed",
        waiting_reason: null,
        attempts: 2,
        cost: 0,
        error: { code: "BAD", message: "It broke" },
        output: null,
        last_attempt_status: null,
        late_output: null,
        started_at: null,
        ended_at: null,
      },
      {
        id: "2",
        node_instance_id: "b",
        scope_path: [{ loop_node_id: "l", index: 0 }],
        status: "succeeded",
        waiting_reason: null,
        attempts: 1,
        cost: 0,
        error: null,
        output: null,
        last_attempt_status: null,
        late_output: null,
        started_at: null,
        ended_at: null,
      },
      {
        id: "3",
        node_instance_id: "b",
        scope_path: [{ loop_node_id: "l", index: 1 }],
        status: "succeeded",
        waiting_reason: null,
        attempts: 1,
        cost: 0,
        error: null,
        output: null,
        last_attempt_status: null,
        late_output: null,
        started_at: null,
        ended_at: null,
      },
    ]);
    const { container } = render(
      <NodeRunOverlayProvider value={{ summaries, live: false, watched: false }}>
        <WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} readOnly />
      </NodeRunOverlayProvider>,
    );
    expect(screen.getByText("Failed")).toBeTruthy();
    // The step's own error, under its card.
    expect(screen.getByRole("alert")).toHaveTextContent("BADIt broke");
    expect(screen.getByText("2 tries")).toBeTruthy();
    expect(screen.getByText("2/2 iterations")).toBeTruthy();
    expect(container.querySelector('[data-node-id="c"]')?.className).toContain("opacity-50");
  });
});

describe("a node card's retry policy on a run's canvas", () => {
  const retrying = instance("a", "http.request", {
    policy: { retry: { max_attempts: 3 }, on_error: "fail_run" },
  });
  const row = (attempts: number): WorkflowNodeRunRead => ({
    id: "1",
    node_instance_id: "a",
    scope_path: [],
    status: "failed",
    waiting_reason: null,
    attempts,
    cost: 0,
    error: { code: "URL_REFUSED", message: "Refused" },
    output: null,
    last_attempt_status: null,
    late_output: null,
    started_at: null,
    ended_at: null,
  });
  const draw = (attempts: number) => {
    seed([retrying]);
    render(
      <NodeRunOverlayProvider
        value={{ summaries: summarizeNodeRuns([row(attempts)]), live: false, watched: false }}
      >
        <WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} readOnly />
      </NodeRunOverlayProvider>,
    );
  };

  it("says the tries that happened once, not the policy's ceiling beside them", () => {
    draw(3);
    expect(screen.getAllByText("3 tries")).toHaveLength(1);
  });

  it("does not read as three tries when a refusal ended it after one", () => {
    draw(1);
    expect(screen.queryByText("3 tries")).toBeNull();
  });
});

describe("a node card in a run being watched", () => {
  const step = (
    status: WorkflowNodeRunRead["status"],
    extra: Partial<WorkflowNodeRunRead> = {},
  ): WorkflowNodeRunRead => ({
    id: status,
    node_instance_id: "a",
    scope_path: [],
    status,
    waiting_reason: null,
    attempts: 1,
    cost: 0,
    error: null,
    output: null,
    last_attempt_status: null,
    late_output: null,
    started_at: null,
    ended_at: null,
    ...extra,
  });
  const draw = (rows: WorkflowNodeRunRead[], live: boolean, watched: boolean) => {
    seed([instance("a", "data.map"), instance("b", "data.map")]);
    const { container } = render(
      <NodeRunOverlayProvider value={{ summaries: summarizeNodeRuns(rows), live, watched }}>
        <WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} readOnly />
      </NodeRunOverlayProvider>,
    );
    const card = (id: string) => container.querySelector(`[data-node-id="${id}"]`)?.className ?? "";
    const pill = (id: string) => container.querySelector(`[data-node-id="${id}"] [data-run-state]`);
    return { card, pill };
  };

  it("glows on the step running and waits dashed on the next, while watched", () => {
    const { card, pill } = draw([step("running")], true, true);
    expect(card("a")).toContain("run-breathe");
    expect(pill("a")).toHaveAttribute("data-run-state", "running");
    expect(card("b")).toContain("border-dashed");
    expect(pill("b")).toHaveTextContent("Pending");
  });

  it("does not glow on a running step of a run it is not watching", () => {
    const { card, pill } = draw([step("running")], false, false);
    expect(pill("a")).toHaveAttribute("data-run-state", "running");
    expect(card("a")).not.toContain("run-breathe");
  });

  it("shows the step after a finished one as starting, glowing, before the engine picks it up", () => {
    const { card, pill } = draw(
      [step("succeeded"), { ...step("pending"), id: "b", node_instance_id: "b" }],
      true,
      true,
    );
    expect(pill("b")).toHaveTextContent("Starting");
    expect(card("b")).toContain("run-breathe");
    expect(card("b")).not.toContain("border-dashed");
  });

  it("shakes a step that fails while watched, and stays still on a run opened after", () => {
    const failed = step("failed", { error: { code: "MODEL_RATE_LIMITED", message: "429" } });
    expect(draw([failed], false, true).card("a")).toContain("run-crash");
    cleanup();
    store.getState().teardown();
    expect(draw([failed], false, false).card("a")).not.toContain("run-crash");
  });

  it("draws a step needing attention as a failure, with its error under it", () => {
    const stuck = step("needs_attention", { error: { code: "UNCERTAIN", message: "Unsure" } });
    const { card, pill } = draw([stuck], false, true);
    expect(card("a")).toContain("border-destructive");
    expect(pill("a")).toHaveTextContent("Needs attention");
    expect(screen.getByRole("alert")).toHaveTextContent("UNCERTAINUnsure");
  });

  it("says how long a step took once done", () => {
    const done = step("succeeded", {
      started_at: "2026-10-19T10:00:00Z",
      ended_at: "2026-10-19T10:00:01.400Z",
    });
    expect(draw([done], false, false).pill("a")).toHaveTextContent("1.4 s");
  });
});

describe("a resizable node card", () => {
  const card = (container: HTMLElement, id: string) =>
    container.querySelector(`[data-node-id="${id}"]`) as HTMLElement;
  const handles = (container: HTMLElement) =>
    container.querySelectorAll(".react-flow__resize-control");
  const draw = (nodes: NodeInstance[], selected: string[] = [], readOnly = false) => {
    seed(nodes);
    store.getState().setSelection({ nodeIds: selected, edgeIds: [] });
    return render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} readOnly={readOnly} />)
      .container;
  };
  const sized = (height?: number, width?: number) =>
    instance("a", "http.request", {
      config: { url: "https://api.example.com/x" },
      layout: {
        x: 0,
        y: 0,
        ...(width !== undefined ? { width } : {}),
        ...(height !== undefined ? { height } : {}),
      },
    });

  it("draws a selected step's ring on the card itself, and around card and strip when one is docked", () => {
    const logged = { quick_log: { message: "seen", outputs: null } };
    const plain = draw([sized()], ["a"]);
    expect(card(plain, "a").className).toContain("ring-primary");
    expect(plain.querySelector('[data-testid="card-ring"]')).toBeNull();
    cleanup();

    const container = draw([{ ...sized(), ...logged } as NodeInstance], ["a"]);
    const overlay = container.querySelector('[data-testid="card-ring"]') as HTMLElement;
    expect(card(container, "a").className).not.toContain("ring-primary");
    expect(overlay.className).toContain("ring-primary");
    expect(overlay.className).toContain("pointer-events-none");
    expect(overlay.className).toContain("-right-5");
  });

  it("shows handles on the right edge, the bottom edge and the corner of a selected step", () => {
    const container = draw([sized()], ["a"]);

    const kinds = [...handles(container)].map((handle) =>
      [...handle.classList].filter((name) => !/^(react-flow__|nodrag)/.test(name)).join(" "),
    );
    expect(kinds).toEqual(["right line", "bottom line", "bottom right handle"]);
  });

  it("shows none on a step that is not selected, nor on a canvas that cannot be edited", () => {
    expect(handles(draw([sized()], []))).toHaveLength(0);
    cleanup();
    expect(handles(draw([sized()], ["a"], true))).toHaveLength(0);
  });

  it("keeps the default card at the default size, one line each", () => {
    const container = draw([sized()]);

    expect(card(container, "a").className).toContain("w-[300px]");
    expect(card(container, "a").className).not.toContain("h-full");
    expect(screen.getByText("HTTP")).toHaveClass("truncate");
    expect(screen.getByText("GET api.example.com")).toHaveClass("truncate");
  });

  it("fills the size it was given, and keeps its ports at the bottom of a taller card", () => {
    const container = draw([sized(200, 320)]);

    expect(card(container, "a").className).toContain("w-full");
    expect(card(container, "a").className).toContain("h-full");
    expect(container.querySelector(".react-flow__node")).toHaveStyle({
      width: "320px",
      height: "200px",
    });
  });

  it("draws a step whose layout has null sizes exactly as one with none", () => {
    // The API once sent `width: null, height: null` for every step.
    const container = draw([
      instance("a", "http.request", {
        config: { url: "https://api.example.com/x" },
        layout: { x: 0, y: 0, width: null, height: null },
      }),
    ]);

    expect(card(container, "a").className).toContain("w-[300px]");
    expect(card(container, "a").className).not.toContain("w-full");
    expect(card(container, "a").className).not.toContain("h-full");
    expect(screen.getByText("HTTP")).toHaveClass("truncate");
    expect(container.querySelector(".react-flow__node")).not.toHaveStyle({ width: "0px" });
    fireEvent.contextMenu(card(container, "a"));
    expect(screen.queryByText("Reset size")).not.toBeInTheDocument();
  });

  describe("its height floor", () => {
    const floor = (container: HTMLElement) =>
      container
        .querySelector("[data-resize-position='bottom']")
        ?.getAttribute("data-resize-min-height");

    // Each step drawn alone leads nowhere yet, so each closes with the 37 px Add step row.
    it("is the card's own height once sized: 79 px with no summary line", () => {
      const plain = instance("a", "data.map", { layout: { x: 0, y: 0, height: 200 } });
      expect(floor(draw([plain], ["a"]))).toBe(String(79 + 37));
    });

    it("is 97 px with a summary line", () => {
      expect(floor(draw([sized(200)], ["a"]))).toBe(String(97 + 37));
    });

    it("counts a loop's enter row, 37 px under its first row", () => {
      // The frame and the row with its summary line (97) and the 37 px enter row; its one
      // output, Done, takes no labelled row - the body is entered by that row, not by a port.
      const loop = instance("a", "control.foreach", { layout: { x: 0, y: 0, height: 300 } });
      expect(floor(draw([loop], ["a"]))).toBe(String(97 + 37 + 37));
    });

    it("counts the policy badges, and the row they wrap onto", () => {
      const badges = instance("a", "data.map", {
        layout: { x: 0, y: 0, height: 300 },
        policy: { timeout_seconds: 30, retry: { max_attempts: 3 }, on_error: "route" },
      } as Partial<NodeInstance>);
      // Three badges wrap onto two rows; the error port makes the output rows labelled.
      expect(floor(draw([badges], ["a"]))).toBe(String(79 + 41 + 30 + 66));
    });

    it("is what xyflow measured while the card is unsized, not the estimate", () => {
      // jsdom measures nothing, so xyflow hands over the 108 px it started from.
      const plain = instance("a", "data.map");
      expect(floor(draw([plain], ["a"]))).toBe("108");
    });
  });

  it("grows a sized card for a row it did not count, instead of spilling out of it", () => {
    const container = draw([sized(200), instance("b", "data.map")]);
    const button = (label: string) =>
      container.querySelector(`button[aria-label="${label}"]`) as HTMLElement;
    fireEvent.click(button("Start a connection from Map port out"));

    expect(button("Complete the connection to HTTP port in")).not.toBeNull();
    expect(card(container, "a").className).toContain("min-h-full");
    expect(card(container, "a").className).not.toMatch(/(^|\s)h-full/);
  });

  it("lets the name wrap onto more lines, then the summary, as the card grows", () => {
    // A plain card measures 134 px (97 and its Add step row); each extra 20 px is a line for the name.
    const lines = (height?: number) => {
      cleanup();
      draw([sized(height)]);
      return [
        screen.getByText("HTTP").className.match(/line-clamp-\d|truncate/)?.[0],
        screen.getByText("GET api.example.com").className.match(/line-clamp-\d|truncate/)?.[0],
      ];
    };

    expect(lines(134)).toEqual(["truncate", "truncate"]);
    expect(lines(154)).toEqual(["line-clamp-2", "truncate"]);
    expect(lines(174)).toEqual(["line-clamp-3", "truncate"]);
    // Then 18 px more for the summary's second line.
    expect(lines(191)).toEqual(["line-clamp-3", "truncate"]);
    expect(lines(192)).toEqual(["line-clamp-3", "line-clamp-2"]);
    expect(lines(400)).toEqual(["line-clamp-3", "line-clamp-2"]);
  });

  it("counts a taller natural height - a waits row - before it gives text more lines", () => {
    // An Approval with no summary line needs 149 px (79, a 33 px waits row and the 37 px
    // Add step row): lines start 20 px beyond that.
    const name = (height: number) => {
      cleanup();
      draw([instance("a", "human.approval", { layout: { x: 0, y: 0, height } })]);
      return screen.getByText("Approval").className;
    };

    expect(name(168)).toContain("truncate");
    expect(name(169)).toContain("line-clamp-2");
  });
});

describe("an MCP call on an app's connection", () => {
  const gmail = WORKFLOW_APPS[0] as (typeof WORKFLOW_APPS)[number];
  const step = (tool: string): McpAppStep => ({
    app: gmail,
    connection: { id: "c1", name: "gmail-dev", label: null } as OrgMcpConnectionRecord,
    tool,
  });
  const card = (id: string) => document.querySelector(`[data-node-id="${id}"]`) as HTMLElement;

  it("reads as the app's action, and still says it is an MCP call on that connection and tool", () => {
    mcpApp.step = step("draft_gmail_message");
    seed([
      instance("m", "mcp.call", { config: { connection_id: "c1", tool: "draft_gmail_message" } }),
    ]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    const el = card("m");
    expect(within(el).getByText("Gmail · Create draft")).toBeInTheDocument();
    expect(within(el).getByText("MCP")).toBeInTheDocument();
    expect(within(el).getByText("gmail-dev · draft_gmail_message")).toBeInTheDocument();
    // Still an Apps step, drawn with the app's own mark; the kind it is stays in the label.
    expect(el).toHaveAttribute("data-node-family", "apps");
    expect(within(el).getByText("Apps · MCP call")).toBeInTheDocument();
  });

  it("never cuts the app action's name or its connection and raw tool line", () => {
    mcpApp.step = step("draft_gmail_message");
    seed([
      instance("m", "mcp.call", { config: { connection_id: "c1", tool: "draft_gmail_message" } }),
    ]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    for (const text of ["Gmail · Create draft", "gmail-dev · draft_gmail_message"]) {
      const el = within(card("m")).getByText(text);
      expect(el.className).toContain("break-words");
      expect(el.className).not.toMatch(/truncate|line-clamp/);
    }
  });

  it("keeps the label with a quick log's strip docked, and a person's own name over the app's", () => {
    mcpApp.step = step("list_gmail_drafts");
    seed([
      instance("m", "mcp.call", {
        config: { connection_id: "c1", tool: "list_gmail_drafts" },
        quick_log: { message: "seen", outputs: null },
      }),
      instance("n", "mcp.call", {
        label: "Mine",
        config: { connection_id: "c1", tool: "list_gmail_drafts" },
      }),
    ]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    expect(within(card("m")).getByText("Gmail · List gmail drafts")).toBeInTheDocument();
    expect(within(card("m")).getByText("MCP")).toBeInTheDocument();
    expect(within(card("n")).getByText("Mine")).toBeInTheDocument();
    expect(within(card("n")).getByText("MCP")).toBeInTheDocument();
  });

  it("names the app alone until a tool is chosen, and leaves any other connection's call as it was", () => {
    mcpApp.step = step("");
    seed([instance("m", "mcp.call", { config: { connection_id: "c1" } })]);
    const { unmount } = render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);
    expect(within(card("m")).getByText("MCP call")).toBeInTheDocument();
    // Still known to be an app's MCP call: the badge and the app's tile stay.
    expect(within(card("m")).getByText("MCP")).toBeInTheDocument();
    expect(card("m").querySelector("[data-node-family]")?.querySelector("svg")).not.toBeNull();
    expect(card("m").querySelector("svg.lucide-zap")).toBeNull();
    unmount();

    mcpApp.step = null;
    store.getState().teardown();
    seed([instance("m", "mcp.call", { config: { connection_id: "c9", tool: "find_contact" } })]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);
    expect(within(card("m")).getByText("find_contact")).toBeInTheDocument();
    expect(within(card("m")).queryByText("MCP")).toBeNull();
  });
});

describe("a node card's header pills", () => {
  const header = (id: string) =>
    document.querySelector(`[data-node-id="${id}"] [data-slot="node-header"]`) as HTMLElement;

  it("says on an unattended trigger whether the live version's trigger is on", () => {
    seed([instance("g", "trigger.gmail"), instance("m", "trigger.manual")]);
    const live = { ...WORKFLOW, current_version_id: "v1" };
    const { rerender } = render(
      <WorkflowCanvas workflow={{ ...live, trigger_active: true }} catalog={CATALOG} />,
    );
    expect(within(header("g")).getByText("Active")).toHaveClass("text-success");
    // A trigger a person starts has nothing to switch.
    expect(within(header("m")).queryByText("Active")).toBeNull();

    rerender(<WorkflowCanvas workflow={{ ...live, trigger_active: false }} catalog={CATALOG} />);
    expect(within(header("g")).getByText("Paused")).toHaveClass("text-muted-foreground");
  });

  it("says nothing of a trigger's state before a version is published", () => {
    seed([instance("g", "trigger.gmail")]);
    render(<WorkflowCanvas workflow={{ ...WORKFLOW, trigger_active: true }} catalog={CATALOG} />);
    expect(within(header("g")).queryByText("Active")).toBeNull();
  });

  it("counts a condition's rules once there is more than one, and a loop's steps", () => {
    seed([
      instance("two", "logic.if", {
        config: { condition: "value.score >= `80` || contains(value.tags || '', 'vip')" },
      }),
      instance("one", "logic.if", { config: { condition: "value.score >= `80`" } }),
      instance("f", "control.foreach"),
    ]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    expect(within(header("two")).getByText("2 rules")).toBeInTheDocument();
    expect(header("one")).toHaveTextContent(/^Flow$/);
    expect(within(header("f")).getByText("Empty")).toBeInTheDocument();
  });
});

describe("a node card's Add step row", () => {
  const card = (id: string) => document.querySelector(`[data-node-id="${id}"]`) as HTMLElement;
  const row = (id: string) => within(card(id)).queryByRole("button", { name: /^Add a step after/ });

  it("closes the body of a step whose one output leads nowhere yet", () => {
    seed([instance("m", "data.map")]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    const button = row("m") as HTMLElement;
    expect(button).toHaveTextContent("Add step");
    // Inside the body, as its last row - not a chip floating beside the card.
    const body = card("m").querySelector('[data-slot="node-body"]') as HTMLElement;
    expect(body.lastElementChild?.contains(button)).toBe(true);
  });

  it("gives way to the hover chip once the output is wired, and is not on labelled outputs", () => {
    seed([instance("m", "data.map"), instance("n", "data.map"), instance("i", "logic.if")], {
      edges: [
        {
          id: "e",
          source_node_id: "m",
          source_port: "out",
          target_node_id: "n",
          target_port: "in",
        },
      ],
    });
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} />);

    expect(row("m")).toBeNull();
    expect(
      within(card("m")).getByRole("button", { name: "Add a step or a branch after Map (out)" }),
    ).not.toHaveTextContent("Add step");
    expect(row("n")).toHaveTextContent("Add step");
    for (const port of ["true", "false"]) {
      expect(
        within(card("i")).getByRole("button", { name: `Add a step after If (${port})` }),
      ).not.toHaveTextContent("Add step");
    }
  });

  it("is not drawn on a canvas that cannot be edited", () => {
    seed([instance("m", "data.map")]);
    render(<WorkflowCanvas workflow={WORKFLOW} catalog={CATALOG} readOnly />);
    expect(row("m")).toBeNull();
  });
});

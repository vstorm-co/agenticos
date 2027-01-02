import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ToolCall } from "@/types";
import { platformObjects, PlatformObjects, platformCallError } from "./platform-objects";

const id = "10000000-0000-4000-8000-000000000001";
const tableId = "20000000-0000-4000-8000-000000000002";
function call(name: string, value: unknown, status: ToolCall["status"] = "completed"): ToolCall {
  return { id: name, name, args: {}, status, result: JSON.stringify(value) };
}
describe("platform objects", () => {
  it("links a successful task to its real table with its title and status", () => {
    render(
      <PlatformObjects
        calls={[
          call("agenticos_create_task", {
            id,
            table_id: tableId,
            title: "Review the draft",
            status: "waiting_for_user",
          }),
        ]}
      />,
    );
    expect(screen.getByRole("link", { name: /Review the draft/ })).toHaveAttribute(
      "href",
      `/tables/${tableId}`,
    );
    expect(screen.getByText("Waiting for you")).toBeInTheDocument();
  });
  it("never turns an error, pending operation or unrelated payload into a created object", () => {
    expect(
      platformObjects([
        call("agenticos_create_task", { id, table_id: tableId, error: { message: "Refused" } }),
        call("agenticos_create_project", { id, name: "Pending" }, "running"),
        call("read_skill_resource", { id, name: "Not a project" }),
        call("agenticos_create_project", { id: "https://example.com", name: "Bad id" }),
      ]),
    ).toEqual([]);
  });
  it("keeps one card per record and resolves its title from the actual table schema", () => {
    const result = platformObjects([
      call("agenticos_get_virtual_table", {
        id: tableId,
        columns: [{ id: "title", label: "Task", type: "text" }],
      }),
      call("agenticos_add_virtual_table_record", {
        id,
        table_id: tableId,
        values: { title: "First title" },
      }),
      call("agenticos_update_virtual_table_record", {
        id,
        table_id: tableId,
        values: { title: "Updated title" },
      }),
    ]);
    expect(result).toHaveLength(1);
    expect(result[0]?.title).toBe("Updated title");
  });
  it("shows a knowledge base once, however many documents were added to it", () => {
    const added = (kb: unknown) => ({
      ...call("agenticos_add_document", { id }),
      args: { kb_id: kb },
    });
    expect(platformObjects([added(tableId), added(tableId), added("not an id")])).toEqual([
      { id: tableId, kind: "knowledge", title: null, href: `/rag/${tableId}` },
    ]);
  });
  it("names a draft agent by its spec, and shows the workflow made with a table", () => {
    const made = platformObjects([
      call("agenticos_create_agent_draft", { id, draft_spec: { name: "Nora" } }),
      call("agenticos_prepare_workflow_draft", { workflow: { id: tableId, name: "Refunds" } }),
      call("agenticos_create_task", { id: tableId, table_id: id, title: "Plan" }),
    ]);
    expect(made.map(({ kind, title }) => [kind, title])).toEqual([
      ["agent", "Nora"],
      ["workflow", "Refunds"],
      ["task", "Plan"],
    ]);
  });
  describe("the revisions a turn wrote to a record", () => {
    const write = (tool: string, args: unknown, revision: number): ToolCall => ({
      id: `${tool}-${revision}`,
      name: `agenticos_${tool}_virtual_table_record`,
      args: args as ToolCall["args"],
      status: "completed",
      result: JSON.stringify({ id, table_id: tableId, revision, values: {} }),
    });
    const update = (read: number, revision: number) =>
      write("update", { update: { expected_revision: read, values: {} } }, revision);
    const upsert = (read: number | null, revision: number) =>
      write("upsert", { record: { expected_revision: read, values: {} } }, revision);
    const spans = (calls: ToolCall[]) => platformObjects(calls).map((item) => item.revisions);

    it("takes no credit for a write that changed nothing", () => {
      expect(spans([update(7, 7)])).toEqual([]);
      expect(spans([upsert(7, 7)])).toEqual([]);
      expect(spans([update(6, 7), update(7, 7)])).toEqual([{ from: 7, to: 7 }]);
    });

    it("takes no credit for a write that does not say what it changed", () => {
      expect(spans([write("update", undefined, 5), upsert(null, 5)])).toEqual([]);
    });

    it("joins writes that follow each other", () => {
      expect(spans([write("add", {}, 1), update(1, 2)])).toEqual([{ from: 1, to: 2 }]);
      expect(spans([upsert(null, 1)])).toEqual([{ from: 1, to: 1 }]);
      expect(spans([upsert(4, 1)])).toEqual([{ from: 1, to: 1 }]);
    });

    it("leaves out a write somebody else's change came after", () => {
      expect(spans([update(2, 3), update(4, 5)])).toEqual([{ from: 5, to: 5 }]);
    });
  });
});

it.each([
  ["agenticos_create_project", "Project", `/projects/${id}`],
  ["agenticos_create_virtual_table", "Table", `/tables/${id}`],
  ["agenticos_create_agent_draft", "Agent", `/agents/${id}`],
  ["agenticos_create_workflow_draft", "Workflow", `/workflows/${id}`],
  ["agenticos_create_skill", "Skill", "/skills"],
  ["agenticos_create_context_file", "Context file", "/context"],
])("opens the saved object for %s", (name, label, href) => {
  render(<PlatformObjects calls={[call(name, { id, name: "Saved resource" })]} />);
  expect(screen.getByRole("link", { name: new RegExp(label) })).toHaveAttribute("href", href);
  expect(screen.getByText("Saved resource")).toBeInTheDocument();
});

it("recognizes a platform refusal even when the transport completed", () => {
  expect(
    platformCallError(
      call("agenticos_create_task", { error: { message: "Project does not match" } }),
    ),
  ).toBe("Project does not match");
  expect(platformCallError(call("agenticos_create_task", { id, title: "Saved" }))).toBeNull();
  expect(
    platformCallError(call("other_tool", { error: { message: "Not a platform envelope" } })),
  ).toBeNull();
});

it("draws no card for a task that does not name its table", () => {
  expect(platformObjects([call("agenticos_create_task", { id, title: "Adrift" })])).toEqual([]);
});

it("ignores malformed provider JSON instead of presenting it as a platform object", () => {
  expect(
    platformObjects([{ ...call("agenticos_create_project", null), result: "{invalid" }]),
  ).toEqual([]);
});

it("does not hide an unexpected parser failure as an empty object list", () => {
  const parse = vi.spyOn(JSON, "parse").mockImplementationOnce(() => {
    throw new Error("Parser failed");
  });
  try {
    expect(() => platformObjects([call("agenticos_create_project", { id })])).toThrow(
      "Parser failed",
    );
  } finally {
    parse.mockRestore();
  }
});

it("shows current platform results only with server-owned provenance", () => {
  const created = call("agenticos_create_project", { id, name: "Plan" });
  expect(platformObjects([{ ...created, presentation_kind: "platform" }])).toHaveLength(1);
  expect(platformObjects([{ ...created, presentation_kind: "generic" }])).toEqual([]);
  expect(platformObjects([{ ...created, tool_id: "create_chart" }])).toEqual([]);
  const refusal = call("agenticos_create_project", { error: { message: "Refused" } });
  expect(platformCallError({ ...refusal, presentation_kind: "platform" })).toBe("Refused");
  expect(platformCallError({ ...refusal, presentation_kind: "generic" })).toBeNull();
});

it("keeps the whole task a write answered with, and none when a part is missing", () => {
  const whole = {
    id,
    table_id: tableId,
    board_id: "b-1",
    title: "Review the draft",
    status: "planned",
    revision: 2,
    description: "Before Friday",
    assignee_agent_id: id,
    next_actor: "agent",
    created_at: "2026-12-01T00:00:00Z",
  };
  const task = (value: Record<string, unknown>) =>
    platformObjects([call("agenticos_create_task", value)])[0]?.task;
  expect(task(whole)).toMatchObject({
    title: "Review the draft",
    description: "Before Friday",
    assignee_agent_id: id,
    assignee_user_id: null,
    next_actor: "agent",
    created_at: "2026-12-01T00:00:00Z",
  });
  const { description, created_at, next_actor, ...bare } = whole;
  expect([description, created_at, next_actor]).not.toContain(undefined);
  expect(task(bare)).toMatchObject({ description: "", created_at: "", next_actor: "user" });
  expect(task({ ...whole, revision: "2" })).toBeUndefined();
});

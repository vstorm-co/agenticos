import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { archiveTable, getTable } from "@/lib/tables-api";

import { ApiError } from "@/lib/api-error";
import { readOperatorPlan } from "@/lib/operator-plan";
import type { ToolCall } from "@/types";

import { OperatorPlanProposal, TurnOperatorPlan } from "./operator-plan";

vi.mock("@/lib/tables-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/tables-api")>()),
  getTable: vi.fn(),
  archiveTable: vi.fn(),
}));

function withQueries(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

const PLAN = {
  title: "Vendor review",
  steps: [
    { kind: "table", name: "Vendors", operation: "reuse", tool: null, arguments: null },
    {
      kind: "routine",
      name: "Digest",
      operation: "new",
      tool: "create_routine",
      arguments: { prompt: "d" },
    },
    {
      kind: "agent",
      name: "Scout",
      operation: "change",
      tool: "publish_agent",
      arguments: { agent_id: "a" },
    },
  ],
};

describe("OperatorPlanProposal", () => {
  it("says which steps the approval stands in for and which ask again", () => {
    render(<OperatorPlanProposal plan={readOperatorPlan({ plan: PLAN }, "2")!} />);
    expect(screen.getByText("Vendor review")).toBeInTheDocument();
    expect(
      screen.getByText("Runs without asking again once you approve the plan"),
    ).toBeInTheDocument();
    expect(screen.getByText("Asks again when it runs")).toBeInTheDocument();
    expect(screen.getByText("Reuse")).toBeInTheDocument();
  });

  it("shows the exact call a covered step runs unasked", () => {
    render(<OperatorPlanProposal plan={readOperatorPlan({ plan: PLAN }, "2")!} />);
    const details = screen.getAllByRole("button", { name: "Details" });
    expect(details).toHaveLength(1);
    fireEvent.click(details[0]!);
    expect(screen.getByText("agenticos_create_routine")).toBeInTheDocument();
    expect(screen.getByText("d")).toBeInTheDocument();
    expect(screen.queryByText("agenticos_publish_agent")).not.toBeInTheDocument();
  });

  it("says a plan nobody priced is not estimated, never free", () => {
    // #3959 review: a missing price read as nothing, or as $0 when the model filled one in.
    const { rerender } = render(
      <OperatorPlanProposal plan={readOperatorPlan({ plan: PLAN }, "2")!} />,
    );
    expect(screen.getByText("Weekly cost not estimated")).toBeInTheDocument();
    rerender(
      <OperatorPlanProposal
        plan={readOperatorPlan({ plan: { ...PLAN, weekly_cost_usd: 1.5 } }, "2")!}
      />,
    );
    expect(screen.getByText(/a week to run/)).toBeInTheDocument();
    expect(screen.queryByText("Weekly cost not estimated")).not.toBeInTheDocument();
  });

  it("claims nothing about coverage the server did not state", () => {
    render(<OperatorPlanProposal plan={readOperatorPlan({ plan: PLAN })!} />);
    expect(screen.queryByText("Asks again when it runs")).not.toBeInTheDocument();
  });
});

describe("TurnOperatorPlan", () => {
  const answer = JSON.stringify({
    ...PLAN,
    steps: PLAN.steps.map((step, index) => ({ ...step, number: index + 1, covered: index === 1 })),
  });
  const calls: ToolCall[] = [
    {
      id: "p",
      name: "agenticos_propose_plan",
      args: { plan: PLAN },
      status: "completed",
      result: answer,
      approval_id: "plan-approval",
      decided_via: "click",
    },
    {
      id: "r",
      name: "agenticos_create_routine",
      args: { prompt: "d" },
      status: "completed",
      result: "{}",
      approval_id: "routine-approval",
      decided_via: "plan",
      plan_approval_id: "plan-approval",
    },
  ];
  const publish: ToolCall = {
    id: "a",
    name: "agenticos_publish_agent",
    args: { agent_id: "a" },
    status: "completed",
    result: "{}",
    approval_id: "publish-approval",
    decided_via: "click",
  };

  it("is the turn's receipt: what changed, what was reused, and as whom", () => {
    render(<TurnOperatorPlan calls={calls} live={false} />);
    expect(screen.getByRole("region", { name: "Approved plan" })).toBeInTheDocument();
    expect(screen.getByText("Reused table: Vendors")).toBeInTheDocument();
    expect(screen.getByText("New routine: Digest")).toBeInTheDocument();
    expect(
      screen.getByText("These changes ran as you, under the one plan you approved"),
    ).toBeInTheDocument();
  });

  it("says how many changes the plan let run when a person clicked the others", () => {
    render(<TurnOperatorPlan calls={[...calls, publish]} live={false} />);
    expect(screen.getByText("1 of 2 changes ran under the plan you approved")).toBeInTheDocument();
  });

  it("claims nothing about the plan for a turn read live, before the transcript says", () => {
    const live = calls.map((call) => ({
      ...call,
      approval_id: undefined,
      decided_via: undefined,
      plan_approval_id: undefined,
    }));
    render(<TurnOperatorPlan calls={live} live />);
    expect(screen.getByText("New routine: Digest")).toBeInTheDocument();
    expect(screen.queryByText(/under the one plan you approved/)).not.toBeInTheDocument();
  });

  it("draws one receipt for each plan the turn approved", () => {
    const second = { ...calls[0]!, id: "p2" };
    render(<TurnOperatorPlan calls={[...calls, second]} live={false} />);
    expect(screen.getAllByRole("region", { name: "Approved plan" })).toHaveLength(2);
  });

  it("draws nothing for a turn without an approved plan", () => {
    const { container } = render(<TurnOperatorPlan calls={calls.slice(1)} live={false} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("TurnOperatorPlan undo and failure", () => {
  const TABLE = "00000000-0000-4000-8000-0000000000aa";
  const plan = {
    title: "Vendor review",
    steps: [
      {
        kind: "table",
        name: "Vendors",
        operation: "new",
        tool: "create_virtual_table",
        arguments: { name: "Vendors" },
      },
      {
        kind: "routine",
        name: "Digest",
        operation: "new",
        tool: "create_routine",
        arguments: { prompt: "d" },
      },
    ].map((step, index) => ({ ...step, number: index + 1, covered: true })),
  };
  const created = {
    id: TABLE,
    name: "Vendors",
    schema_version: 1,
    created_at: "2026-12-09T09:59:00Z",
    updated_at: "2026-12-09T10:00:00Z",
  };
  const calls = (routine: Partial<ToolCall>): ToolCall[] => [
    {
      id: "p",
      name: "agenticos_propose_plan",
      args: {},
      status: "completed",
      result: JSON.stringify(plan),
    },
    {
      id: "t",
      name: "agenticos_create_virtual_table",
      args: { name: "Vendors" },
      status: "completed",
      result: JSON.stringify(created),
    },
    {
      id: "r",
      name: "agenticos_create_routine",
      args: { prompt: "d" },
      status: "completed",
      result: "{}",
      ...routine,
    },
  ];

  beforeEach(() => {
    vi.mocked(getTable).mockReset();
    vi.mocked(archiveTable).mockReset();
  });

  it("offers to archive a table it created while nobody has changed it", async () => {
    vi.mocked(getTable).mockResolvedValue({
      ...created,
      archived_at: null,
      can_manage: true,
    } as never);
    vi.mocked(archiveTable).mockResolvedValue({} as never);
    withQueries(<TurnOperatorPlan calls={calls({})} live={false} />);

    fireEvent.click(await screen.findByRole("button", { name: "Archive this table" }));
    await waitFor(() => expect(archiveTable).toHaveBeenCalledWith(TABLE, created.updated_at));
  });

  it("names who changed the table when the server refuses the undo", async () => {
    vi.mocked(getTable).mockResolvedValue({
      ...created,
      archived_at: null,
      can_manage: true,
    } as never);
    vi.mocked(archiveTable).mockRejectedValue(
      new ApiError(409, "Conflict", {
        error: {
          code: "CONFLICT",
          message: "The table changed",
          details: { changed: "records", changed_by: "Ada" },
        },
      }),
    );
    withQueries(<TurnOperatorPlan calls={calls({})} live={false} />);

    fireEvent.click(await screen.findByRole("button", { name: "Archive this table" }));
    expect(await screen.findByText(/Ada changed this table after it was made/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open it to archive it" })).toHaveAttribute(
      "href",
      `/tables/${TABLE}`,
    );
  });

  it("offers nothing for a table somebody changed since", async () => {
    vi.mocked(getTable).mockResolvedValue({
      ...created,
      schema_version: 2,
      archived_at: null,
      can_manage: true,
    } as never);
    withQueries(<TurnOperatorPlan calls={calls({})} live={false} />);
    await waitFor(() => expect(getTable).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: "Archive this table" })).not.toBeInTheDocument();
  });

  it("says why a step stopped, leaving the finished ones in place", () => {
    vi.mocked(getTable).mockReturnValue(new Promise(() => {}));
    withQueries(
      <TurnOperatorPlan
        calls={calls({ status: "error", result: "Creating a routine requires triggers:manage" })}
        live
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Digest stopped: Creating a routine requires triggers:manage",
    );
    expect(screen.getByText("New table: Vendors")).toBeInTheDocument();
  });

  it("stops at an import that left rows out, saying how many", () => {
    vi.mocked(getTable).mockReturnValue(new Promise(() => {}));
    const importing = {
      ...plan,
      steps: [
        ...plan.steps.slice(0, 1),
        {
          kind: "table",
          name: "Vendors rows",
          operation: "change",
          tool: "import_virtual_table_records",
          arguments: { rows: 3 },
          number: 2,
          covered: true,
        },
      ],
    };
    withQueries(
      <TurnOperatorPlan
        calls={[
          { ...calls({})[0]!, result: JSON.stringify(importing) },
          calls({})[1]!,
          {
            id: "i",
            name: "agenticos_import_virtual_table_records",
            args: { rows: 3 },
            status: "completed",
            result: JSON.stringify({ outcome: "partial", created: 2, updated: 0, failed: [{}] }),
          },
        ]}
        live
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Vendors rows stopped: rows refused: 1 of 3",
    );
  });
});

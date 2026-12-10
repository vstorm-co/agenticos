import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { archiveTable, getTable } from "@/lib/tables-api";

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
    },
    {
      id: "r",
      name: "agenticos_create_routine",
      args: { prompt: "d" },
      status: "completed",
      result: "{}",
    },
  ];

  it("is the turn's receipt: what changed, what was reused, and as whom", () => {
    render(<TurnOperatorPlan calls={calls} live={false} />);
    expect(screen.getByRole("region", { name: "Approved plan" })).toBeInTheDocument();
    expect(screen.getByText("Reused table: Vendors")).toBeInTheDocument();
    expect(screen.getByText("New routine: Digest")).toBeInTheDocument();
    expect(
      screen.getByText("These changes ran as you, under the one plan you approved"),
    ).toBeInTheDocument();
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
    await waitFor(() => expect(archiveTable).toHaveBeenCalledWith(TABLE));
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
});

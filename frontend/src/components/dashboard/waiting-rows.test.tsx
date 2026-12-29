import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { InboxQueues } from "@/components/inbox/inbox-cards";
import type { Suggestion } from "@/lib/suggestions-api";
import type { ToolApproval } from "@/types/runs";
import { WaitingRows } from "./waiting-rows";

const decide = vi.hoisted(() => vi.fn());
const decideStep = vi.hoisted(() => vi.fn());
const actions = vi.hoisted(() => ({ take: vi.fn(), notNow: vi.fn() }));
vi.mock("@/lib/answer-undo", () => ({ ANSWER_UNDO_MS: 0 }));
vi.mock("@/hooks/use-runs", () => ({
  useDecideApproval: () => ({ mutate: decide, isPending: false }),
}));
vi.mock("@/hooks/use-workflow-approvals", () => ({
  useDecideWorkflowApproval: () => ({ mutate: decideStep, isPending: false }),
}));
vi.mock("@/components/runs/workflow-approvals-card", () => ({
  StepApprovalRow: ({
    onDecide,
  }: {
    onDecide: (approved: boolean, final: boolean, choice: null, note: string) => void;
  }) => <button onClick={() => onDecide(true, true, null, "ok")}>Approve the step</button>,
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));
vi.mock("@/components/chat/tool-approval-dialog", async (original) => ({
  ...(await original<object>()),
  RequestSubject: () => <p>the whole request</p>,
}));
vi.mock("@/components/chat/suggestion-actions", async (original) => ({
  ...(await original<object>()),
  useSuggestionActions: () => ({ ...actions, dialog: null }),
  SuggestionMark: () => null,
}));

const call = (args: Record<string, unknown>, extra: Partial<ToolApproval> = {}) =>
  ({
    id: "t",
    tool_id: "lookup_order",
    tool_args: args,
    agent_id: "a",
    agent_name: "Support",
    created_at: null,
    ...extra,
  }) as unknown as ToolApproval;
const suggestion = (id: string, urgent = false) =>
  ({ id, title: `Topic ${id}`, detail: "Why", kind: "finding", urgent, payload: {} }) as Suggestion;
const show = (inbox: Partial<Omit<InboxQueues, "setup">>, limit = 5) =>
  render(
    <WaitingRows
      limit={limit}
      inbox={{
        questions: [],
        workflowQuestions: [],
        steps: [],
        tools: [],
        suggestions: [],
        ...inbox,
      }}
    />,
  );

beforeEach(() => {
  vi.clearAllMocks();
});

describe("a tool call that waits", () => {
  it("says every argument on one line, and is answered in place", async () => {
    show({ tools: [call({ order_id: "A-12", refund: true })] });
    expect(screen.getByText("Order ID: A-12, Refund: true")).toBeInTheDocument();
    expect(screen.queryByText("the whole request")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(decide).toHaveBeenCalledWith(expect.objectContaining({ id: "t", approved: true })),
    );
  });

  it("opens the whole request from its line", async () => {
    show({ tools: [call({ order_id: "A-12" })] });
    await userEvent.click(screen.getByRole("button", { name: /A-12/ }));
    expect(screen.getByText("the whole request")).toBeInTheDocument();
  });

  it("is refused in place too", async () => {
    show({ tools: [call({ order_id: "A-12" })] });
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    await waitFor(() =>
      expect(decide).toHaveBeenCalledWith(expect.objectContaining({ approved: false })),
    );
  });

  it.each([
    ["a nested value", { order: { id: 1 } }],
    ["a long one", { body: "x".repeat(90) }],
    ["several lines", { body: "one\ntwo" }],
    ["an id nobody can read", { id: "1b2c3d4e-0000-4000-8000-000000000000" }],
    ["more than a line holds", { a: 1, b: 2, c: 3, d: 4, e: 5 }],
    ["nothing", {}],
  ])("shows the whole request when it carries %s", (_, args) => {
    show({ tools: [call(args)] });
    expect(screen.getByText("the whole request")).toBeInTheDocument();
  });

  it("hides what the reader may not see, and says who can approve it", () => {
    show({ tools: [call({ order_id: "A-12" }, { content_hidden: true, always_asks: true })] });
    expect(screen.queryByText(/A-12/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
  });

  it("says when an approval is somebody else's to give", () => {
    show({
      tools: [
        call({ order_id: "A-12" }, { may_approve: false, created_at: "2026-01-01T00:00:00Z" }),
      ],
    });
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
  });
});

describe("the rest of what waits", () => {
  it("answers questions where they were asked", () => {
    show({
      questions: [
        {
          run_id: "r1",
          conversation_id: "c1",
          conversation_title: "Q3 report",
          agent_name: "Support",
        },
        { run_id: "r2", conversation_id: "c2", conversation_title: null, agent_name: "Support" },
      ] as InboxQueues["questions"],
      workflowQuestions: [
        { id: "w1", title: "Which plan?", source: "Onboarding", href: "/workflows/w1" },
      ] as unknown as InboxQueues["workflowQuestions"],
    });
    expect(screen.getByText("Q3 report")).toBeInTheDocument();
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
      "/chat?id=c1&question=c1%3Ar1",
      "/chat?id=c2&question=c2%3Ar2",
      "/workflows/w1",
    ]);
  });

  it("answers a workflow's step", async () => {
    show({ steps: [{ id: "s1" }] as InboxQueues["steps"] });
    await userEvent.click(screen.getByRole("button", { name: "Approve the step" }));
    expect(decideStep).toHaveBeenCalledWith({
      id: "s1",
      approved: true,
      final: true,
      choice: null,
      note: "ok",
    });
  });

  it("puts an urgent suggestion first, and stops at the limit", async () => {
    show({ suggestions: [suggestion("a"), suggestion("b", true), suggestion("c")] }, 2);
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Topic b");

    const [take] = screen.getAllByRole("button");
    await userEvent.click(take!);
    expect(actions.take).toHaveBeenCalledWith(expect.objectContaining({ id: "b" }));
    await userEvent.click(screen.getAllByRole("button", { name: "Not now" })[0]!);
    expect(actions.notNow).toHaveBeenCalledWith(expect.objectContaining({ id: "b" }));
  });
});

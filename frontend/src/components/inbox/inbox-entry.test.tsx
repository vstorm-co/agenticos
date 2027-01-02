import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowApprovalRead } from "@/lib/workflows/types";
import type { ToolApproval } from "@/types/runs";
import { ApprovalsWaiting } from "./approvals-waiting";
import { InboxEntries, InboxEntry, useEntry } from "./inbox-entry";

const decideTool = vi.hoisted(() => vi.fn());
const decideStep = vi.hoisted(() => vi.fn());
vi.mock("@/lib/answer-undo", () => ({ ANSWER_UNDO_MS: 0 }));
vi.mock("@/hooks/use-runs", () => ({
  useDecideApproval: () => ({ mutate: decideTool, isPending: false }),
}));
vi.mock("@/hooks/use-workflow-approvals", () => ({
  useDecideWorkflowApproval: () => ({ mutate: decideStep, isPending: false }),
}));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/hooks", () => ({ useWorkflowApprovals: vi.fn() }));
vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));
vi.mock("@/components/chat/approval-subject", () => ({
  ApprovalSubject: ({ action }: { action: { args: { role: string } } }) => (
    <p>Role: {action.args.role}</p>
  ),
}));

const ASK = "Invite this person to the organization?";
const invite = (id: string, extra: Partial<ToolApproval> = {}) =>
  ({
    id,
    run_id: "run",
    tool_id: "agenticos_invite_member",
    tool_args: { email: `${id}@example.com`, role: "viewer" },
    platform_call: true,
    agent_id: "a",
    agent_name: "AgenticOS",
    ...extra,
  }) as ToolApproval;
const step = (extra: Partial<WorkflowApprovalRead> = {}) =>
  ({
    id: "s1",
    title: "Which plan?",
    workflow_id: "w",
    workflow_run_id: "r",
    workflow_name: "Onboarding",
    created_at: "2026-10-23T06:00:00Z",
    expires_at: null,
    details: null,
    proposal: null,
    editable: false,
    approver_user_ids: [],
    choices: [],
    ...extra,
  }) as unknown as WorkflowApprovalRead;
const show = (tools: ToolApproval[], steps: WorkflowApprovalRead[] = [], decidesAll = true) =>
  render(
    <InboxEntries>
      <ApprovalsWaiting tools={tools} steps={steps} decidesAll={decidesAll} />
    </InboxEntries>,
  );
const rowOf = (text: string | RegExp) => screen.getByText(text).closest("li")!;

beforeEach(() => vi.clearAllMocks());

describe("a call in the inbox", () => {
  it("asks in the approval's own words with the fact beside it, and records the answer", async () => {
    show([invite("nina"), invite("piotr")]);
    expect(screen.getAllByRole("button", { name: ASK })).toHaveLength(2);
    expect(screen.getByText(/^nina@example.com/)).toBeVisible();
    const piotr = within(rowOf(/^piotr@example.com/));
    await userEvent.click(piotr.getByRole("button", { name: "Invite" }));
    await waitFor(() =>
      expect(decideTool).toHaveBeenCalledExactlyOnceWith({ id: "piotr", approved: true }),
    );
  });

  it("opens one entry at a time, and folds it when it is pressed again", async () => {
    show([
      invite("nina"),
      invite("piotr", { tool_args: { email: "p@example.com", role: "admin" } }),
    ]);
    const [first, second] = screen.getAllByRole("button", { name: ASK });
    expect(screen.queryByText("Role: viewer")).toBeNull();
    await userEvent.click(first!);
    expect(screen.getByText("Role: viewer")).toBeInTheDocument();
    await userEvent.click(second!);
    expect(first).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("Role: admin")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("Role: viewer")).toBeNull());
    await userEvent.click(second!);
    await waitFor(() => expect(screen.queryByText("Role: admin")).toBeNull());
  });

  it.each([
    [{ may_approve: false }, /Only the person this run acts for can approve/],
    [
      { may_approve: false, tool_id: "agenticos_change_deployment" },
      /signed in as a deployment admin/,
    ],
    [{ always_asks: true, content_hidden: true }, /Only somebody who can see the run/],
  ] satisfies [Partial<ToolApproval>, RegExp][])(
    "says why it cannot be approved and offers only the no: %o",
    async (extra, why) => {
      show([invite("nina", extra)]);
      expect(screen.getByText(why)).toBeVisible();
      expect(screen.queryByRole("button", { name: /^(Invite|Approve)$/ })).toBeNull();
      const no = screen.getByRole("button", { name: /^(Don’t invite|Reject)$/ });
      expect(no).toHaveAttribute("data-second");
      await userEvent.click(no);
      await waitFor(() =>
        expect(decideTool).toHaveBeenCalledExactlyOnceWith({ id: "nina", approved: false }),
      );
    },
  );

  it("leads with who is written to, whatever order the arguments came in", () => {
    show([
      invite("a", { tool_args: { role: "member", email: "zofia@example.com" } }),
      invite("b", {
        tool_id: "gmail_send_message",
        platform_call: false,
        tool_args: { body: "See you\nthen", to: "marta@example.com" },
      }),
    ]);
    expect(screen.getByText("zofia@example.com · member")).toBeVisible();
    expect(screen.getByText(/^marta@example.com · See you\s+then$/)).toBeVisible();
  });

  it("never previews what the reader may not see", async () => {
    show([invite("nina", { content_hidden: true, may_approve: true })]);
    await userEvent.click(screen.getByRole("button", { name: ASK }));
    expect(screen.queryByText(/nina@example.com/)).toBeNull();
    expect(screen.queryByText("Role: viewer")).toBeNull();
  });

  it("rejects with a note from the menu", async () => {
    show([invite("nina")]);
    await userEvent.click(screen.getByRole("button", { name: /^More actions for/ }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Reject with feedback" }));
    const dialog = within(screen.getByRole("dialog"));
    await userEvent.type(dialog.getByRole("textbox"), "Not this week");
    await userEvent.click(dialog.getByRole("button", { name: "Reject and send feedback" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() =>
      expect(decideTool).toHaveBeenCalledExactlyOnceWith({
        id: "nina",
        approved: false,
        note: "Not this week",
      }),
    );
  });

  it("is swiped: right approves, left rejects, and only rejects what may not be approved", async () => {
    const swipe = (text: string | RegExp, to: number) => {
      const row = screen.getByText(text).closest("li")!.querySelector(".touch-pan-y")!;
      fireEvent.pointerDown(row, { pointerId: 1, pointerType: "touch", clientX: 0, clientY: 0 });
      fireEvent.pointerMove(row, { pointerId: 1, pointerType: "touch", clientX: to, clientY: 0 });
      fireEvent.pointerUp(row, { pointerId: 1, pointerType: "touch" });
    };
    show([invite("ann"), invite("bob"), invite("cat", { may_approve: false })]);
    swipe(/^ann@example.com/, 160);
    await waitFor(() => expect(decideTool).toHaveBeenCalledWith({ id: "ann", approved: true }));
    swipe(/^bob@example.com/, -160);
    await waitFor(() => expect(decideTool).toHaveBeenCalledWith({ id: "bob", approved: false }));
    swipe(/Only the person this run acts for/, 160);
    expect(decideTool).toHaveBeenCalledTimes(2);
  });

  it("lists every call where there is no queue to send the reader to", () => {
    const six = ["a", "b", "c", "d", "e", "f"].map((id) => invite(id));
    show(six, [], false);
    expect(screen.getAllByRole("listitem")).toHaveLength(6);
    expect(screen.queryByRole("link", { name: /more approval/ })).toBeNull();
  });
});

describe("a workflow step in the inbox", () => {
  it("reads its choices in the opened entry before one is taken", async () => {
    show(
      [],
      [
        step({
          choices: [
            { id: "a", label: "Basic" },
            { id: "b", label: "Team" },
          ],
        }),
      ],
    );
    expect(screen.queryByRole("button", { name: "Team" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Choose" }));
    await userEvent.click(screen.getByRole("button", { name: "Team" }));
    await waitFor(() =>
      expect(decideStep).toHaveBeenCalledWith({
        id: "s1",
        approved: true,
        final: undefined,
        choice: "b",
        note: undefined,
      }),
    );
  });

  it("takes its only choice at once", async () => {
    show([], [step({ choices: [{ id: "a", label: "Ship it" }] })]);
    await userEvent.click(screen.getByRole("button", { name: "Ship it" }));
    await waitFor(() =>
      expect(decideStep).toHaveBeenCalledWith(expect.objectContaining({ choice: "a" })),
    );
  });

  it("tells somebody it does not name who decides, with nothing to press", async () => {
    show(
      [],
      [step({ can_decide: false, approver_user_ids: ["u"], expires_at: "2026-10-24T06:00:00Z" })],
    );
    expect(screen.getByText("Only the people this step names can decide it.")).toBeVisible();
    expect(screen.queryByRole("button", { name: /^(Approve|Reject)$/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Which plan?" }));
    expect(screen.getByText("1 named approver")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^More actions for/ }));
    expect(screen.getByRole("menuitem", { name: "Open the run" })).toHaveAttribute(
      "href",
      "/workflows/w/runs/r",
    );
    expect(screen.queryByRole("menuitem", { name: "Reject with feedback" })).toBeNull();
  });

  it("rejects with a note, and by a swipe", async () => {
    show([], [step({ details: "Three seats" })]);
    await userEvent.click(screen.getByRole("button", { name: /^More actions for/ }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Reject with feedback" }));
    await userEvent.type(screen.getByRole("textbox"), "Later");
    await userEvent.click(screen.getByRole("button", { name: "Reject and send feedback" }));
    await waitFor(() =>
      expect(decideStep).toHaveBeenCalledWith(
        expect.objectContaining({ approved: false, note: "Later" }),
      ),
    );
  });

  it.each([
    [160, true],
    [-160, false],
  ])("is decided by a swipe of %i", async (to, approved) => {
    show([], [step({ details: "Three seats" })]);
    const row = screen.getByText("Three seats").closest("li")!.querySelector(".touch-pan-y")!;
    fireEvent.pointerDown(row, { pointerId: 1, pointerType: "touch", clientX: 0, clientY: 0 });
    fireEvent.pointerMove(row, { pointerId: 1, pointerType: "touch", clientX: to, clientY: 0 });
    fireEvent.pointerUp(row, { pointerId: 1, pointerType: "touch" });
    await waitFor(() =>
      expect(decideStep).toHaveBeenCalledWith(expect.objectContaining({ approved })),
    );
  });
});

describe("an entry on its own", () => {
  function Alone({ title, children }: { title: string; children?: React.ReactNode }) {
    return (
      <InboxEntry
        mark={null}
        title={title}
        source="Setup"
        actions={<button type="button">Go</button>}
        entry={useEntry("one")}
      >
        {children}
      </InboxEntry>
    );
  }

  it("does not offer to open when it has nothing more to say", () => {
    render(<Alone title="Invite your team" />);
    expect(screen.queryByRole("button", { name: "Invite your team" })).toBeNull();
    expect(screen.getByText("Invite your team")).toBeVisible();
  });

  it("opens to the whole of a title its line may cut", async () => {
    const title = "Check the delivery dates of every open order in the spring batch";
    render(<Alone title={title} />);
    await userEvent.click(screen.getByRole("button", { name: title }));
    expect(screen.getAllByText(title)).toHaveLength(2);
  });
});

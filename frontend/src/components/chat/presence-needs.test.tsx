import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { PresenceNeeds } from "./presence-needs";
import type { PresenceRun } from "@/lib/agent-presence-api";

const { decide, answer, answering } = vi.hoisted(() => ({
  decide: vi.fn(),
  answer: vi.fn(),
  answering: { isPending: false, isSuccess: false },
}));
vi.mock("@/hooks/use-runs", () => ({
  useDecideApproval: () => ({ mutate: decide, isPending: false }),
}));
vi.mock("@/hooks/use-agent-presence", () => ({
  useAnswerParkedRun: () => ({ mutate: answer, ...answering }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function run(overrides: Partial<PresenceRun>): PresenceRun {
  return {
    run_id: "r1",
    state: "waiting",
    waiting_for: null,
    step: null,
    step_started_at: null,
    started_at: new Date().toISOString(),
    ended_at: null,
    place: "chat",
    place_label: "Weekly report",
    conversation_id: "c1",
    project_id: null,
    project_name: null,
    trigger_id: null,
    for_agent_id: null,
    approvals: [],
    questions: [],
    live_view: null,
    headline: null,
    ...overrides,
  };
}

function show(value: PresenceRun, onOpen = vi.fn()) {
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  render(<PresenceNeeds run={value} agentName="Legal" onOpen={onOpen} />, { wrapper });
  return onOpen;
}

const approval = (overrides = {}) =>
  run({
    waiting_for: "approval",
    approvals: [{ id: "ap1", tool_name: "send_email", may_decide: true, ...overrides }],
  });

const asking = (question: PresenceRun["questions"][number]["questions"][number]) =>
  run({ waiting_for: "answer", questions: [{ tool_call_id: "q1", questions: [question] }] });

beforeEach(() => {
  vi.clearAllMocks();
  answering.isPending = false;
  answering.isSuccess = false;
});

describe("PresenceNeeds", () => {
  it("approves or rejects the parked call from the row", async () => {
    show(approval());

    expect(screen.getByText("Send email")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));

    expect(decide.mock.calls.map(([vars]) => vars)).toEqual([
      { id: "ap1", approved: true },
      { id: "ap1", approved: false },
    ]);
  });

  it("offers only Reject where the caller's approval is not accepted, and counts the rest", () => {
    const value = approval({ may_approve: false, subagent_name: "Mailer" });
    value.approvals.push({ id: "ap2", tool_name: "send_email", may_decide: true });
    show(value);

    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.getByText("Send email · asked by Mailer")).toBeInTheDocument();
    expect(screen.getByText("1 more call waits after this one")).toBeInTheDocument();
  });

  it("leaves a call the caller may not decide, and a run waiting on nothing, alone", () => {
    show(approval({ may_decide: false }));
    show(run({ state: "done", headline: "Done." }));

    expect(screen.queryAllByRole("button")).toEqual([]);
  });

  it("settles the call that the caller may decide, past one that somebody else has to", async () => {
    const value = approval({ may_decide: false });
    value.approvals.push({ id: "ap2", tool_name: "web_search", may_decide: true });
    show(value);

    await userEvent.click(screen.getByRole("button", { name: "Approve" }));

    expect(decide.mock.calls.map(([vars]) => vars)).toEqual([{ id: "ap2", approved: true }]);
  });

  it("answers a plain question with a pick or typed text", async () => {
    show(asking({ question: "Which region?", options: [{ label: "EU" }, { label: "US" }] }));

    await userEvent.click(screen.getByRole("button", { name: "EU" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Answer Legal" }), " Both ");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(answer.mock.calls.map(([vars]) => vars)).toEqual([
      { runId: "r1", responses: { q1: [{ selected: ["EU"], answer: "", skipped: false }] } },
      { runId: "r1", responses: { q1: [{ selected: [], answer: "Both", skipped: false }] } },
    ]);
  });

  it("says a failed answer went nowhere", async () => {
    answer.mockImplementation((_vars, options: { onError: (error: Error) => void }) =>
      options.onError(new Error("Gone")),
    );
    show(asking({ question: "Which region?", allow_custom: true }));

    await userEvent.type(screen.getByRole("textbox"), "EU{Enter}");

    expect(toast.error).toHaveBeenCalled();
  });

  it("keeps a question without free text to its choices, and an empty answer unsent", async () => {
    show(asking({ question: "Ship it?", options: [{ label: "Yes" }], allow_custom: false }));

    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Yes" })).toBeInTheDocument();
  });

  it("does not send blank text", async () => {
    show(asking({ question: "Which region?" }));

    await userEvent.type(screen.getByRole("textbox"), "   {Enter}");

    expect(answer).not.toHaveBeenCalled();
  });

  it("says the answer is on its way once sent", () => {
    answering.isPending = true;
    show(asking({ question: "Which region?" }));

    expect(screen.getByRole("status")).toHaveTextContent("Sent. Legal carries on.");
  });

  it("starts over when the same run asks its next question", async () => {
    const client = new QueryClient();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const next = run({
      waiting_for: "answer",
      questions: [{ tool_call_id: "q2", questions: [{ question: "Which year?" }] }],
    });
    const { rerender } = render(
      <PresenceNeeds
        run={asking({ question: "Which region?" })}
        agentName="Legal"
        onOpen={vi.fn()}
      />,
      { wrapper },
    );
    await userEvent.type(screen.getByRole("textbox"), "EU");

    rerender(<PresenceNeeds run={next} agentName="Legal" onOpen={vi.fn()} />);

    expect(screen.getByText("Which year?")).toBeInTheDocument();
    expect(screen.getByRole("textbox")).toHaveValue("");
  });

  it("sends several questions, or several picks, to the chat", async () => {
    const onOpen = show(asking({ question: "Which regions?", multi_select: true }));

    await userEvent.click(screen.getByRole("button", { name: "Answer in chat" }));

    expect(onOpen).toHaveBeenCalled();
    expect(screen.getByText("Which regions?")).toBeInTheDocument();
  });
});

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DEFAULT_SCORING } from "@/lib/scoring";
import { caseScore } from "@/test-utils/scores";
import type { Dataset } from "@/types/datasets";
import type { CaseScore } from "@/types/scoring";
import { useOrgStore } from "@/stores/org-store";
import { ReviewPanel } from "./review-panel";

type Query = { pending: boolean; limit?: number; [filter: string]: unknown };

const state = vi.hoisted(() => ({
  answer: {} as Record<string, unknown>,
  otherTotal: 0,
  calls: [] as [string, Record<string, unknown>][],
  verdict: vi.fn(),
  review: vi.fn(),
  withdraw: vi.fn(),
  rescore: vi.fn(),
  toCriterion: vi.fn(),
  refetch: vi.fn(),
  canRun: true,
  canViewRuns: true,
  agents: [] as { id: string; name: string }[],
  queued: [] as unknown[],
}));
vi.mock("@/hooks/use-scoring", () => ({
  useReviewQueue: () => ({ datasets: state.queued }),
  useSetScoring: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useNoteToCriterion: () => ({ mutateAsync: state.toCriterion, isPending: false }),
  useScores: (datasetId: string, query: Query) => {
    state.calls.push([datasetId, query]);
    const counting = query.limit === 1;
    return {
      scores: [],
      total: counting ? state.otherTotal : 0,
      isLoading: false,
      error: null,
      refetch: state.refetch,
      verdict: { mutateAsync: state.verdict, isPending: false },
      review: { mutateAsync: state.review, isPending: false },
      withdraw: { mutateAsync: state.withdraw, isPending: false },
      rescore: { mutateAsync: state.rescore, isPending: false },
      ...(counting ? {} : state.answer),
    };
  },
}));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: state.agents }) }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    can: (perm: string) =>
      (perm !== "datasets:run" || state.canRun) && (perm !== "runs:view" || state.canViewRuns),
  }),
}));
vi.mock("@/hooks/use-eval-runs", () => ({ useEvalRun: () => ({ run: null, error: null }) }));
vi.mock("@/hooks/use-eval-suites", () => ({ useAgentEvalSuites: () => ({ suites: [] }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
import { toast } from "sonner";

const onClose = vi.fn();
vi.mock("@/components/dashboard/agent-face", () => ({
  AgentFace: ({ mood }: { mood?: string }) => <i data-testid="face" data-mood={mood} />,
}));

const SCORE: CaseScore = caseScore({ passed: false, outcome: false });

function dataset(overrides: Partial<Dataset> = {}): Dataset {
  return {
    id: "d1",
    import_max_bytes: 10_485_760,
    name: "Refunds",
    description: null,
    visibility: "org",
    owner_user_id: null,
    agent_id: null,
    latest_version: 1,
    case_count: 2,
    can_edit: true,
    can_run: true,
    run_needs: [],
    pending_proposals: 0,
    scoring: DEFAULT_SCORING,
    judge_name: "Eval judge",
    stats: {
      with_reference: 0,
      with_counter_example: 0,
      with_tool_calls: 0,
      with_checks: 0,
      expectation_mix: [],
      by_source: { manual: 2, import: 0, conversation: 0, synthetic: 0 },
      top_tags: [{ tag: "billing", cases: 2 }],
    },
    created_at: "2026-10-01T00:00:00Z",
    updated_at: null,
    ...overrides,
  };
}

/** The main listing's query, not the one counting the other segment. */
const listed = () => state.calls.filter(([, query]) => query.limit !== 1).at(-1)?.[1];

beforeEach(() => {
  useOrgStore.setState({ activeOrgId: null });
  vi.clearAllMocks();
  state.answer = {};
  state.otherTotal = 0;
  state.queued = [];
  state.calls = [];
  state.agents = [{ id: "a1", name: "Support" }];
  state.canRun = true;
  state.canViewRuns = true;
});

describe("ReviewPanel", () => {
  it("shows all results immediately without a queue policy or review-state segments", () => {
    state.answer = { total: 1, scores: [SCORE] };
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);
    expect(
      screen.getByRole("button", { name: /How long is the return window/ }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Waiting for a decision|All results/ })).toBeNull();
    expect(screen.queryByText("Review by a person")).toBeNull();
    expect(screen.queryByLabelText("Send answers graded by hand to the review queue")).toBeNull();
    expect(listed()).toMatchObject({ pending: false, skip: 0, limit: 50 });
    expect(state.calls.every(([, query]) => query.pending === false && query.limit !== 1)).toBe(
      true,
    );
  });

  it("shows an empty result list without suggesting that hidden results wait elsewhere", () => {
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);
    expect(screen.getByText("No results yet")).toBeInTheDocument();
    expect(listed()).toMatchObject({ pending: false, skip: 0 });
  });

  it("narrows by outcome, agent and tag, and back", async () => {
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    await userEvent.click(screen.getByRole("combobox", { name: "Outcome" }));
    await userEvent.click(screen.getByRole("option", { name: "Not graded" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    await userEvent.click(screen.getByRole("option", { name: "Support" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Tag" }));
    await userEvent.click(screen.getByRole("option", { name: "billing" }));
    expect(listed()).toMatchObject({ outcome: "not_graded", agentId: "a1", tag: "billing" });

    await userEvent.click(screen.getByRole("combobox", { name: "Outcome" }));
    await userEvent.click(screen.getByRole("option", { name: "Any outcome" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    await userEvent.click(screen.getByRole("option", { name: "Every agent" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Tag" }));
    await userEvent.click(screen.getByRole("option", { name: "Every tag" }));
    expect(listed()).toMatchObject({ outcome: null, agentId: null, tag: null });
  });

  it("offers no agent or tag filter where there is nothing to pick", () => {
    state.agents = [];
    render(
      <ReviewPanel
        dataset={dataset({ stats: { ...dataset().stats, top_tags: [] } })}
        onClose={onClose}
      />,
    );

    expect(screen.queryByRole("combobox", { name: "Agent" })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Tag" })).toBeNull();
  });

  it("shows answers in one table with source links and preserves the server order", async () => {
    state.answer = {
      scores: [
        caseScore({
          id: "b",
          eval_run_id: "e1",
          agent_id: "x",
          agent_name: "Support",
          question: "Second",
          created_at: "2026-10-13T09:01:00Z",
        }),
        caseScore({
          id: "a",
          eval_run_id: "e1",
          agent_id: "x",
          agent_name: "Support",
          question: "First",
          agent_version: 2,
          run_model: "OpenRouter · anthropic/claude-sonnet-4-6",
          created_at: "2026-10-13T09:00:00Z",
        }),
        caseScore({ id: "c", eval_run_id: null, agent_id: null }),
      ],
      total: 3,
    };
    render(<ReviewPanel dataset={dataset({ can_edit: false })} onClose={onClose} />);

    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Question" })).toBeInTheDocument();
    expect(screen.getAllByText("Support").length).toBeGreaterThan(0);
    expect(screen.getByText("An agent that is gone")).toBeInTheDocument();
    expect(screen.getByText("v2")).toBeInTheDocument();
    expect(screen.getByText("claude-sonnet-4-6")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Eval run ↗" })[0]).toHaveAttribute(
      "href",
      "/agents/x/evals/e1",
    );
    const questions = screen.getAllByRole("button", { name: /^(First|Second)$/ });
    expect(questions.map((link) => link.textContent)).toEqual(["Second", "First"]);
    expect(screen.queryByRole("button", { name: /from the queue/ })).toBeNull();
  });

  it("says which side of a skill's check and which re-ask each answer came from", () => {
    const checked = { skill_id: "sk-1", check_id: "c-1", version: 3 };
    state.answer = {
      scores: [
        caseScore({
          id: "a",
          eval_run_id: "e1",
          agent_id: "x",
          agent_name: "Store counter",
          skill_check: { ...checked, arm: "proposed", version: null },
          eval_attempt: 0,
        }),
        caseScore({
          id: "b",
          eval_run_id: "e1",
          agent_id: "x",
          agent_name: "Store counter",
          skill_check: { ...checked, arm: "current" },
          eval_attempt: 1,
        }),
      ],
      total: 2,
    };
    render(<ReviewPanel dataset={dataset({ can_edit: false })} onClose={onClose} />);

    expect(screen.getByText("Skill check · proposed text")).toBeInTheDocument();
    expect(screen.getByText("Skill check · current v3 · re-ask 1")).toBeInTheDocument();
  });

  it("links no eval run or Activity run to a reader without runs:view", () => {
    state.canViewRuns = false;
    state.answer = {
      scores: [
        caseScore({ id: "a", eval_run_id: "e1", agent_id: "x", agent_name: "Support" }),
        caseScore({ id: "b", eval_run_id: null, run_id: "run-1" }),
      ],
      total: 2,
    };
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    expect(screen.getAllByRole("row")).toHaveLength(3);
    expect(screen.queryByRole("link", { name: "Eval run ↗" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Scored run" })).toBeNull();
  });

  it("takes a group out of the queue undecided, and says so", async () => {
    state.answer = {
      scores: [
        caseScore({ id: "a", review_state: "pending" }),
        caseScore({ id: "b", review_state: "pending" }),
      ],
      total: 2,
    };
    state.withdraw.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error("Gone"));
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    await userEvent.click(screen.getByRole("button", { name: "Remove 2 from the queue" }));
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith("2 results taken out of the queue"),
    );
    expect(state.withdraw).toHaveBeenCalledWith(["a", "b"]);

    await userEvent.click(screen.getByRole("button", { name: "Remove 2 from the queue" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Gone"));
  });

  it("steps back a page when a decision empties the last one", async () => {
    state.answer = { scores: [SCORE], total: 51 };
    const { rerender } = render(<ReviewPanel dataset={dataset()} onClose={onClose} />);
    await userEvent.click(screen.getByRole("button", { name: /next/i }));
    expect(listed()).toMatchObject({ pending: false, skip: 50 });

    state.answer = { scores: [], total: 50 };
    rerender(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    expect(listed()).toMatchObject({ pending: false, skip: 0 });
  });

  it("offers a retry when the scores could not be read", async () => {
    state.answer = { error: new Error("502") };
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    await userEvent.click(screen.getByRole("button", { name: /retry/i }));

    expect(state.refetch).toHaveBeenCalled();
  });

  it("shows a skeleton while loading", () => {
    state.answer = { isLoading: true };
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    expect(screen.queryByText("Nothing is waiting for a decision")).toBeNull();
  });

  it("records a decision and a withdrawal, each with an undo that puts back what was", async () => {
    state.answer = { scores: [{ ...SCORE, human_passed: true, human_note: "ok" }], total: 1 };
    state.verdict
      .mockResolvedValueOnce({
        ...SCORE,
        human_passed: false,
        human_note: "ok",
        reviewed_at: "2026-10-24T12:00:00Z",
      })
      .mockResolvedValueOnce({ ...SCORE, human_passed: null, human_note: null })
      .mockResolvedValueOnce({ ...SCORE, human_passed: true, human_note: "ok" });
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    await userEvent.click(screen.getByText(SCORE.question));
    await userEvent.click(screen.getByRole("button", { name: "Mark as failed" }));
    await userEvent.click(screen.getByRole("button", { name: "Withdraw decision" }));

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith("Decision withdrawn", expect.anything()),
    );
    expect(toast.success).toHaveBeenCalledWith("Decision saved", expect.anything());
    expect(state.verdict).toHaveBeenCalledWith({ scoreId: "s1", passed: false, note: "ok" });

    const [, options] = vi.mocked(toast.success).mock.calls[0]! as unknown as [
      string,
      { action: { label: string; onClick: () => void } },
    ];
    expect(options.action.label).toBe("Undo");
    options.action.onClick();
    expect(state.verdict).toHaveBeenLastCalledWith({ scoreId: "s1", passed: true, note: "ok" });
    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(3));
  });

  it("says why a decision or a review request was refused", async () => {
    state.answer = { scores: [SCORE], total: 1 };
    state.verdict.mockRejectedValue(new Error("Not yours"));
    state.review.mockRejectedValue(new Error("Gone"));
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    await userEvent.click(screen.getByText(SCORE.question));
    await userEvent.click(screen.getByRole("button", { name: "Mark as passed" }));
    if (!screen.queryByRole("dialog"))
      await userEvent.click(
        screen.getByRole("button", {
          name: state.answer.scores
            ? (state.answer.scores as CaseScore[])[0]!.question
            : SCORE.question,
        }),
      );
    await userEvent.click(screen.getByRole("button", { name: "Send to review" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Gone"));
    expect(toast.error).toHaveBeenCalledWith("Not yours");
  });

  it("sends a score to review", async () => {
    state.answer = { scores: [SCORE], total: 1 };
    state.review.mockResolvedValue({ ...SCORE, review_state: "pending" });
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    if (!screen.queryByRole("dialog"))
      await userEvent.click(
        screen.getByRole("button", {
          name: state.answer.scores
            ? (state.answer.scores as CaseScore[])[0]!.question
            : SCORE.question,
        }),
      );
    await userEvent.click(screen.getByRole("button", { name: "Send to review" }));

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Sent to the review queue"));
    expect(state.review).toHaveBeenCalledWith("s1");
  });

  it("says when a newer answer to the case already waits instead", async () => {
    state.answer = { scores: [SCORE], total: 1 };
    state.review.mockResolvedValue({ ...SCORE, review_state: "none" });
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    if (!screen.queryByRole("dialog"))
      await userEvent.click(
        screen.getByRole("button", {
          name: state.answer.scores
            ? (state.answer.scores as CaseScore[])[0]!.question
            : SCORE.question,
        }),
      );
    await userEvent.click(screen.getByRole("button", { name: "Send to review" }));

    await waitFor(() =>
      expect(toast.info).toHaveBeenCalledWith(
        "A newer answer to this case already waits for review, so this one was not sent.",
      ),
    );
    expect(toast.success).not.toHaveBeenCalledWith("Sent to the review queue");
  });

  it("offers no decision to somebody who may not decide", () => {
    state.answer = { scores: [SCORE], total: 1 };
    render(<ReviewPanel dataset={dataset({ can_edit: false })} onClose={onClose} />);

    expect(screen.queryByRole("button", { name: "Mark as passed" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Send to review" })).toBeNull();
  });

  it("offers no decision or new grade on an eval run's answer the reader may not see", async () => {
    const hidden = { answer_hidden: true, answer: null, unscored_reason: "judge_budget" };
    state.answer = {
      scores: [
        caseScore({ id: "a", eval_run_id: "e1", question: "From an eval run", ...hidden }),
        caseScore({ id: "b", eval_run_id: "e1", question: "Another eval run", ...hidden }),
      ],
      total: 2,
    };
    const { unmount } = render(<ReviewPanel dataset={dataset()} onClose={onClose} />);
    expect(screen.queryByRole("button", { name: /ungraded answers again/ })).toBeNull();
    await userEvent.click(screen.getByText("From an eval run"));
    expect(screen.queryByRole("button", { name: "Mark as passed" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Score again" })).toBeNull();
    unmount();

    state.answer = {
      scores: [caseScore({ eval_run_id: null, question: "From a chat", ...hidden })],
      total: 1,
    };
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);
    await userEvent.click(screen.getByText("From a chat"));
    expect(screen.getByRole("button", { name: "Mark as passed" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Score again" })).toBeInTheDocument();
  });

  it("scores an ungraded answer again, and a group's ungraded answers at once", async () => {
    const ungraded = (id: string) =>
      caseScore({
        id,
        eval_run_id: "e1",
        agent_id: "x",
        agent_name: "Support",
        unscored_reason: "judge_output_invalid",
      });
    state.answer = {
      scores: [
        ungraded("a"),
        ungraded("b"),
        caseScore({ id: "c", eval_run_id: "e1", agent_id: "x" }),
      ],
      total: 3,
    };
    state.rescore
      .mockResolvedValueOnce({ rescored: [ungraded("a"), ungraded("b")], kept: [] })
      .mockResolvedValueOnce({ rescored: [], kept: ["a"] })
      .mockRejectedValueOnce(new Error("Gone"));
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    await userEvent.click(screen.getByRole("button", { name: "Score 2 ungraded answers again" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Scored 2 answers again"));
    expect(state.rescore).toHaveBeenCalledWith(["a", "b"]);

    await userEvent.click(screen.getAllByRole("button", { name: SCORE.question })[0]!);
    await userEvent.click(screen.getByRole("button", { name: "Score again" }));
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        "Every scorer had already reached a verdict, so nothing was scored again.",
      ),
    );
    expect(state.rescore).toHaveBeenLastCalledWith(["a"]);

    await userEvent.click(screen.getByRole("button", { name: "Score again" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Gone"));
  });

  it.each([
    ["run this dataset, whatever the role says", { canRun: true, canViewRuns: true }, false],
    // The server answers `can_run: false` to a reader without runs:view, whatever their grants.
    [
      "read the runs it would read the answers back from",
      { canRun: true, canViewRuns: false },
      false,
    ],
  ])("offers no scoring again to somebody who may not %s", async (_who, perms, canRunIt) => {
    Object.assign(state, perms);
    state.answer = {
      scores: [
        caseScore({ id: "a", unscored_reason: "judge_budget" }),
        caseScore({ id: "b", unscored_reason: "judge_budget" }),
      ],
      total: 2,
    };
    render(<ReviewPanel dataset={dataset({ can_run: canRunIt })} onClose={onClose} />);

    await userEvent.click(screen.getAllByRole("button", { name: SCORE.question })[0]!);
    expect(screen.getByText(/budget is spent/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /again/ })).toBeNull();
    expect(screen.queryByText(/Fix the cause/)).toBeNull();
  });

  it("offers scoring again to who may run this dataset by a grant alone", async () => {
    Object.assign(state, { canRun: false, canViewRuns: true });
    state.answer = {
      scores: [caseScore({ id: "a", unscored_reason: "judge_budget" })],
      total: 1,
    };
    render(<ReviewPanel dataset={dataset({ can_run: true })} onClose={onClose} />);

    await userEvent.click(screen.getAllByRole("button", { name: SCORE.question })[0]!);
    expect(screen.getByRole("button", { name: "Score again" })).toBeInTheDocument();
  });

  it("makes a decided score's note a criterion of its case or of every case", async () => {
    const decided = caseScore({ human_passed: false, human_note: "Must cite the policy" });
    state.answer = { scores: [decided], total: 1 };
    state.toCriterion
      .mockResolvedValueOnce(undefined)
      .mockResolvedValueOnce(undefined)
      .mockRejectedValueOnce(new Error("AI assistance is off"));
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);

    if (!screen.queryByRole("dialog"))
      await userEvent.click(
        screen.getByRole("button", {
          name: state.answer.scores
            ? (state.answer.scores as CaseScore[])[0]!.question
            : SCORE.question,
        }),
      );
    await userEvent.click(screen.getByRole("button", { name: "for this case" }));
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        "The note is now a judge criterion of this case, in a new version of the dataset.",
      ),
    );
    expect(state.toCriterion).toHaveBeenCalledWith({ score: decided, target: "case" });
    await userEvent.click(screen.getByRole("button", { name: "for every case" }));
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        "The note is now one of the judge's criteria for every case, and the judge is on.",
      ),
    );
    await userEvent.click(screen.getByRole("button", { name: "for every case" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("AI assistance is off"));
  });

  it("offers no note to turn into a criterion before a decision, or to a reader", () => {
    state.answer = {
      scores: [
        caseScore({ id: "a", human_passed: null, human_note: null }),
        caseScore({ id: "b", human_passed: true, human_note: "Fine" }),
      ],
      total: 2,
    };
    render(<ReviewPanel dataset={dataset({ can_edit: false })} onClose={onClose} />);

    expect(screen.queryByRole("button", { name: "for this case" })).toBeNull();
  });
});

it("turns a reviewed note into a criterion limited to the case's tag", async () => {
  const decided = caseScore({
    human_passed: false,
    human_note: "Must cite the policy",
    case_tags: ["refund"],
  });
  state.answer = { scores: [decided], total: 1 };
  state.toCriterion.mockResolvedValue(undefined);
  render(<ReviewPanel dataset={dataset()} onClose={onClose} />);
  if (!screen.queryByRole("dialog"))
    await userEvent.click(
      screen.getByRole("button", {
        name: state.answer.scores
          ? (state.answer.scores as CaseScore[])[0]!.question
          : SCORE.question,
      }),
    );
  await userEvent.click(screen.getByRole("button", { name: "for cases tagged refund" }));
  await waitFor(() =>
    expect(state.toCriterion).toHaveBeenCalledWith({
      score: decided,
      target: { tags: ["refund"] },
    }),
  );
  expect(toast.success).toHaveBeenCalledWith(
    "The note is now a judge criterion for cases tagged refund.",
  );
});

it("retains a newly decided answer in place, collapsed with its effect and criterion offer", async () => {
  const waiting = caseScore({ review_state: "pending", passed: false, outcome: false });
  state.answer = { scores: [waiting], total: 1 };
  state.verdict.mockResolvedValueOnce({
    ...waiting,
    human_passed: true,
    human_note: "Cite the policy",
    review_state: "done",
    outcome: true,
    reviewed_at: "2026-10-24T12:00:00Z",
  });
  const { rerender } = render(<ReviewPanel dataset={dataset()} onClose={onClose} />);
  expect(screen.queryByRole("button", { name: "Mark as passed" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByText(waiting.question));
  await userEvent.type(screen.getByRole("textbox"), "Cite the policy");
  await userEvent.click(screen.getByRole("button", { name: "Mark as passed" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Counts as passed.");
  state.answer = { scores: [], total: 0 };
  rerender(<ReviewPanel dataset={dataset()} onClose={onClose} />);
  expect(within(screen.getByRole("dialog")).getByText(waiting.question)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "for this case" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "for every case" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Withdraw decision" })).toBeInTheDocument();
  expect(screen.queryByText("Nothing is waiting for a decision")).not.toBeInTheDocument();
  // A later server-side privacy mask must win over the retained local decision.
  state.answer = {
    scores: [
      {
        ...waiting,
        case_masked: true,
        question: "",
        answer_hidden: true,
        answer: null,
        human_note: null,
      },
    ],
    total: 1,
  };
  rerender(<ReviewPanel dataset={dataset()} onClose={onClose} />);
  expect(screen.queryByText(waiting.question)).not.toBeInTheDocument();
  expect(screen.queryByText("Cite the policy")).not.toBeInTheDocument();
});

it("does not restore a decided answer after switching organizations while its request is pending", async () => {
  const waiting = caseScore({ review_state: "pending", passed: false, outcome: false });
  state.answer = { scores: [waiting], total: 1 };
  let finish: (value: CaseScore) => void = () => {};
  state.verdict.mockImplementationOnce(
    () =>
      new Promise<CaseScore>((resolve) => {
        finish = resolve;
      }),
  );
  render(<ReviewPanel dataset={dataset()} onClose={onClose} />);
  await userEvent.click(screen.getByText(waiting.question));
  await userEvent.click(screen.getByRole("button", { name: "Mark as passed" }));
  state.answer = { scores: [], total: 0 };
  await act(async () => {
    useOrgStore.setState({ activeOrgId: "next-org" });
  });
  await act(async () => {
    finish({ ...waiting, human_passed: true, human_note: "Previous organization note" });
  });
  expect(screen.queryByText(waiting.question)).not.toBeInTheDocument();
  expect(screen.queryByText("Previous organization note")).not.toBeInTheDocument();
  expect(screen.queryByText("Counts as passed.")).not.toBeInTheDocument();
});

it("takes a refreshed server decision over a retained local decision without closing its panel", async () => {
  const waiting = caseScore({ review_state: "pending", passed: false, outcome: false });
  state.answer = { scores: [waiting], total: 1 };
  const decided = {
    ...waiting,
    human_passed: true,
    review_state: "done" as const,
    outcome: true,
    human_note: "Local decision",
    reviewed_at: "2026-11-03T01:00:00Z",
  };
  state.verdict.mockResolvedValueOnce(decided);
  const { rerender } = render(<ReviewPanel dataset={dataset()} onClose={onClose} />);
  await userEvent.click(screen.getByText(waiting.question));
  await userEvent.type(screen.getByRole("textbox"), "Local decision");
  await userEvent.click(screen.getByRole("button", { name: "Mark as passed" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Counts as passed.");
  state.answer = {
    scores: [
      {
        ...decided,
        human_passed: false,
        outcome: false,
        human_note: "Another reviewer",
        reviewed_at: "2026-11-03T01:01:00Z",
      },
    ],
    total: 1,
  };
  rerender(<ReviewPanel dataset={dataset()} onClose={onClose} />);
  expect(within(screen.getByRole("dialog")).getByRole("status")).toHaveTextContent(
    "Counts as failed.",
  );
  expect(screen.getByRole("textbox")).toHaveValue("Another reviewer");
});

describe("the end of a review", () => {
  const waiting = caseScore({
    agent_id: "a1",
    review_state: "pending",
    passed: false,
    outcome: false,
  });
  const right = caseScore({ id: "s2", question: "Who pays for shipping?", passed: true });
  const queue = (failed: number) => [
    { dataset_id: "d1", name: "Refunds", failed, unscored: 0, passed: 0, can_edit: true },
  ];
  const giveLastVerdict = async (failed = 1) => {
    state.answer = { scores: [waiting, right], total: 2 };
    state.queued = queue(failed);
    state.verdict.mockResolvedValueOnce({ ...waiting, human_passed: false, review_state: "done" });
    render(<ReviewPanel dataset={dataset()} onClose={onClose} />);
    await userEvent.click(screen.getByText(waiting.question));
    await userEvent.click(screen.getByRole("button", { name: "Mark as failed" }));
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Close" }),
    );
  };

  it("says what it came to once the last answer is put away, and leads to what to fix", async () => {
    await giveLastVerdict();
    const done = await screen.findByRole("status");
    expect(done).toHaveTextContent("1 of 2 answers were good");
    await waitFor(() => expect(done).toHaveTextContent("50%"), { timeout: 10_000 });
    expect(screen.getByTestId("face")).toHaveAttribute("data-mood", "done");
    await userEvent.click(screen.getByRole("button", { name: "Fix 1 question" }));
    expect(listed()).toMatchObject({ outcome: "failed", skip: 0 });
  });

  it("goes back to the questions from there", async () => {
    await giveLastVerdict();
    await userEvent.click(await screen.findByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalled();
  });

  it("keeps the list while more answers wait on another page", async () => {
    await giveLastVerdict(3);
    expect(screen.queryByText(/answers were good/)).toBeNull();
    expect(screen.getByRole("table")).toBeInTheDocument();
  });
});

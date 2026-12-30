import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types/auth";
import type { EvalRun } from "@/types/eval-runs";
import { FLIP, SUMMARY, arm, attempt, comparison, evalCase, evalRun } from "@/test-utils/eval-runs";
import { ApiError } from "@/lib/api-error";
import type { ReactElement } from "react";
import { EvalRunView } from "./eval-run-view";

function renderDetailedResult(view: ReactElement) {
  const result = render(view);
  for (const label of ["Test details", "More actions"]) {
    const summary = screen.queryByText(label, { selector: "summary" });
    if (summary && !summary.closest("details")?.open) fireEvent.click(summary);
  }
  return result;
}

const toastError = vi.fn();
const toastSuccess = vi.fn();
vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));
vi.mock("sonner", () => ({
  toast: {
    error: (...args: unknown[]) => toastError(...args),
    success: (...args: unknown[]) => toastSuccess(...args),
  },
}));

const navigation = vi.hoisted(() => ({ params: new URLSearchParams(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => navigation.params,
  usePathname: () => "/agents/agent-1/evals/run-1",
  useRouter: () => ({ push: vi.fn(), replace: navigation.replace }),
}));

const review = vi.hoisted(() => ({
  canEdit: false,
  canRun: false,
  mutate: vi.fn(),
  rescore: vi.fn(),
}));
const loaded = vi.hoisted(() => ({
  agent: { can_run: true, can_view_configuration: true, can_edit: true } as
    | {
        can_run: boolean;
        can_view_configuration: boolean;
        can_edit: boolean;
        can_publish?: boolean;
        name?: string;
      }
    | undefined,
}));
vi.mock("@/hooks/use-agent-card", () => ({ useAgentCard: () => ({ data: loaded.agent }) }));

const skills = vi.hoisted(() => ({ asked: [] as (string | null)[], readable: true }));
vi.mock("@/hooks/use-skills", () => ({
  useSkill: (id: string | null) => {
    skills.asked.push(id);
    return { skill: id === null || !skills.readable ? undefined : { name: "returns-policy" } };
  },
}));

vi.mock("@/hooks/use-datasets", () => ({
  useDataset: () => ({ dataset: { can_edit: review.canEdit, can_run: review.canRun } }),
}));

const state = vi.hoisted(() => ({
  run: {} as Record<string, unknown>,
  cases: {} as Record<string, unknown>,
  comparison: undefined as unknown,
  casesArgs: [] as unknown[],
  comparisonArgs: [] as unknown[],
  refetchComparison: (() => undefined) as () => unknown,
  refetchCases: (() => undefined) as () => unknown,
  comparisonError: null as Error | null,
}));
vi.mock("@/hooks/use-eval-runs", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-eval-runs")>();
  return {
    ...actual,
    useEvalRun: () => state.run,
    useEvalCases: (...args: unknown[]) => {
      state.casesArgs.push(args);
      return { refetch: state.refetchCases, ...state.cases };
    },
    useSendToReview: () => ({ mutate: review.mutate, isPending: false }),
    useRescoreRun: () => ({ mutate: review.rescore, isPending: false }),
    useEvalComparison: (...args: unknown[]) => {
      state.comparisonArgs.push(args);
      return {
        comparison: state.comparison,
        error: state.comparisonError,
        refetch: state.refetchComparison,
      };
    },
  };
});

const cancel = { mutate: vi.fn() };
const testAgain = vi.hoisted(() => ({ props: [] as unknown[] }));
vi.mock("./start-eval-dialog", () => ({
  StartEvalDialog: (props: { onOpenChange: (open: boolean) => void }) => {
    testAgain.props.push(props);
    return <button onClick={() => props.onOpenChange(false)}>start-dialog</button>;
  },
}));

/** A draft measured against v6 in the same run, which it made worse. */
function worseDraft() {
  state.run = {
    ...state.run,
    run: evalRun({
      arms: [
        arm({ source: "draft", version_number: null, agent_version_id: null }),
        arm({ id: "arm-0", role: "baseline", version_number: 6 }),
      ],
      attempts_total: 6,
    }),
  };
  state.comparison = comparison({
    candidate: { ...comparison().candidate, source: "draft", version_number: null },
    baseline: { ...comparison().candidate, run_id: "run-1", arm_id: "arm-0", version_number: 6 },
    paired: true,
    verdict: "worse",
    regressions_confirmed: 4,
    fixed_unconfirmed: 0,
    candidate_summary: { ...SUMMARY, pass_rate: 0.22 },
    baseline_summary: { ...SUMMARY, pass_rate: 0.67 },
    cases: [FLIP, { ...FLIP, case_id: "case-2", flip: "unchanged" }],
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  review.canEdit = false;
  review.canRun = false;
  review.mutate = vi.fn();
  review.rescore = vi.fn();
  loaded.agent = { can_run: true, can_view_configuration: true, can_edit: true };
  skills.asked = [];
  skills.readable = true;
  navigation.params = new URLSearchParams();
  useAuthStore.setState({ user: null });
  state.comparisonError = null;
  state.casesArgs = [];
  state.comparisonArgs = [];
  state.run = { run: evalRun(), isLoading: false, error: null, refetch: vi.fn(), cancel };
  state.cases = { cases: [evalCase()], total: 1, isLoading: false, error: null };
  state.comparison = comparison();
});

describe("EvalRunView", () => {
  it("says which suite started a run, and on what", () => {
    state.run = {
      ...state.run,
      run: evalRun({ suite: { id: "suite-1", name: "Nightly", trigger: "schedule" } }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    expect(screen.getByText("Started by the suite Nightly on its schedule.")).toBeInTheDocument();
  });

  it("says what the suite a check ran on would have said of it", () => {
    state.run = {
      ...state.run,
      run: evalRun({
        suite_check: {
          suite_id: "suite-1",
          name: "Nightly",
          suite_exists: true,
          status: "failed",
          reasons: [{ code: "pass_rate_below", value: 0.5, limit: 0.9, detail: null }],
        },
      }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Nightly" })).toHaveAttribute(
      "href",
      "/agents/agent-1?tab=evals",
    );
  });

  it("leads with the verdict, then each side, how they compare and every case", async () => {
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    expect(screen.getByText("refunds v3 · v7")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Evaluation result" })).toBeVisible();
    expect(
      screen.getByText(
        /v7 breaks 1 case that passed on Draft, every time it was asked: “How long do I have to return it\?” \(3 of 3\)\./,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Breaks cases")).toBeInTheDocument();
    // Each case as it settled, the first answers alone on hover.
    expect(screen.getByTitle("First answers alone: 75% → 75%")).toHaveTextContent(
      "Pass rate 75% → 75%",
    );
    expect(screen.getByText("4 cases · 4 answers")).toBeInTheDocument();
    expect(
      screen.getByText(/spent \$0.04 of an expected \$0.06, at most \$0.07/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Agents" })).toHaveAttribute(
      "href",
      "/agents/agent-1?tab=evals",
    );
    expect(screen.getByRole("link", { name: "Back to Build" })).toHaveAttribute(
      "href",
      "/agents/agent-1?tab=build",
    );
    // A published version is not what Publish acts on, and the draft was not measured.
    expect(screen.queryByRole("link", { name: "Publish" })).toBeNull();
    expect(screen.queryByRole("link", { name: "See what changed" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Stop" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Details" }));
    await userEvent.click(
      screen.getAllByText("How this was measured", { selector: "summary" }).at(-1)!,
    );
    expect(screen.getByText("How the two compare")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Undecided" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: "Answers" }));
    const caseRow = screen.getByRole("button", { name: /How long do I have to return it/ });
    expect(within(caseRow).getByRole("img", { name: "v7 · gpt-4.1: failed" })).toBeVisible();
    expect(within(caseRow).getByText("Got worse")).toBeInTheDocument();
    // Beside the list the first question is open already; its row closes it.
    expect(caseRow).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("You have 30 days.")).toBeInTheDocument();
    await userEvent.click(caseRow);
    expect(screen.queryByText("You have 30 days.")).not.toBeInTheDocument();
  });

  it("offers what changed in a tested draft only to a reader who may edit the agent", () => {
    worseDraft();
    loaded.agent = {
      can_run: true,
      can_view_configuration: true,
      can_edit: false,
      can_publish: false,
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByRole("link", { name: "See what changed" })).not.toBeInTheDocument();
  });

  it("says a draft made things worse, what changed, and shows the cases that broke", async () => {
    worseDraft();
    loaded.agent = {
      can_run: true,
      can_view_configuration: true,
      can_edit: true,
      can_publish: true,
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    expect(
      screen.getByText(
        /Draft breaks 4 cases that passed on v6, every time it was asked: “How long do I have to return it\?” \(3 of 3\) and 3 more\./,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("22%", { selector: "[data-tour=eval-verdict] p" })).toBeVisible();
    expect(screen.getByText(/4 answers \+ 2 confirming reruns/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See what changed" })).toHaveAttribute(
      "href",
      "/agents/agent-1?tab=history&from=6&run=run-1&arm=arm-1",
    );
    expect(screen.getByRole("link", { name: "Publish" })).toHaveAttribute(
      "href",
      "/agents/agent-1?tab=build&publish=1",
    );

    await userEvent.click(screen.getByRole("button", { name: "Show the 4 cases that broke" }));
    expect(state.casesArgs.at(-1)).toEqual([
      "run-1",
      expect.objectContaining({ caseIds: ["case-1"], skip: 0 }),
    ]);
    expect(screen.getByRole("button", { name: "Got worse 1" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: /How long/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    await userEvent.click(screen.getByRole("button", { name: /^All \d+$/ }));
    expect(state.casesArgs.at(-1)).toEqual(["run-1", expect.objectContaining({ caseIds: null })]);
  });

  it("lists the answers that got better or are still wrong on their own", async () => {
    worseDraft();
    state.comparison = {
      ...(state.comparison as object),
      cases: [
        { ...FLIP, case_id: "worse" },
        { ...FLIP, case_id: "better", flip: "fixed", baseline: false, candidate: true },
        { ...FLIP, case_id: "wrong", flip: "unchanged", baseline: false, candidate: false },
        { ...FLIP, case_id: "right", flip: "unchanged", baseline: true, candidate: true },
      ],
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    await userEvent.click(screen.getByRole("button", { name: "Got better 1" }));
    expect(state.casesArgs.at(-1)).toEqual([
      "run-1",
      expect.objectContaining({ caseIds: ["better"] }),
    ]);
    await userEvent.click(screen.getByRole("button", { name: "Still wrong 1" }));
    expect(state.casesArgs.at(-1)).toEqual([
      "run-1",
      expect.objectContaining({ caseIds: ["wrong"] }),
    ]);
  });

  it("shows the first hundred of many broken cases, as many as one request names", async () => {
    worseDraft();
    state.comparison = {
      ...(state.comparison as object),
      cases: Array.from({ length: 101 }, (_, i) => ({ ...FLIP, case_id: `case-${i}` })),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    await userEvent.click(screen.getByRole("button", { name: /Show the 4 cases that broke/ }));
    const [, query] = state.casesArgs.at(-1) as [string, { caseIds: string[] }];
    expect(query.caseIds).toHaveLength(100);
    expect(screen.getByText("Showing the first 100 of 101 questions.")).toBeVisible();
  });

  it("puts Publish first only when nothing broke for sure", async () => {
    worseDraft();
    state.comparison = {
      ...(state.comparison as object),
      verdict: "better",
      regressions_confirmed: 0,
      fixed_confirmed: 1,
      cases: [
        { ...FLIP, flip: "fixed", baseline: false, candidate: true, candidate_reruns: [true] },
      ],
    };
    loaded.agent = {
      can_run: true,
      can_view_configuration: true,
      can_edit: true,
      can_publish: true,
    };
    const { unmount } = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByText("How this was measured", { selector: "summary" }));
    expect(
      screen.getByText(
        /Draft fixes 1 case that failed on v6, every time it was asked: “How long do I have to return it\?” \(2 of 2\)/,
      ),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "Publish" }).className).toContain("bg-action");
    unmount();

    // A case the draft never finished answering is no reason to publish either.
    const [draft, base] = (state.run.run as EvalRun).arms;
    state.run = {
      ...state.run,
      run: evalRun({ arms: [{ ...draft!, summary: { ...SUMMARY, incomplete: 1 } }, base!] }),
    };
    const unfinished = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByRole("link", { name: "Publish" }).className).not.toContain("bg-action");
    unfinished.unmount();

    // A confirmed regression is a reason not to publish, beside any number of fixes.
    state.comparison = {
      ...(state.comparison as object),
      verdict: "mixed",
      regressions_confirmed: 3,
      cases: [FLIP],
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("Mixed")).toBeInTheDocument();
    expect(screen.getByText(/Mixed: Draft breaks 3 cases and fixes 1 against v6/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Publish" }).className).not.toContain("bg-action");
  });

  it("says which cases a check left out, and leads back to the suggestions it checked", () => {
    state.run = {
      ...(state.run as object),
      run: evalRun({
        excluded_case_ids: ["case-7", "case-8"],
        arms: [arm({ source: "explicit" })],
      }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(
      screen.getByText(
        "2 cases were left out: taken from the conversations the checked change was derived from.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the suggestions" })).toHaveAttribute(
      "href",
      "/agents/agent-1?tab=build",
    );
  });

  it("leads a skill change's check back to Skills, where the change waits", () => {
    state.run = {
      ...(state.run as object),
      run: evalRun({ arms: [arm({ source: "version", skill_ids: ["skill-1"] })] }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByRole("link", { name: "Back to the skill change" })).toHaveAttribute(
      "href",
      "/skills",
    );
    expect(screen.queryByRole("link", { name: "Back to the suggestions" })).toBeNull();
  });

  it("leads a context file change's check back to Context, where the change waits", () => {
    state.run = {
      ...(state.run as object),
      run: evalRun({ arms: [arm({ source: "version", context_ids: ["ctx-1"] })] }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByRole("link", { name: "Back to the context file change" })).toHaveAttribute(
      "href",
      "/context",
    );
  });

  it("says when the verdict could not be read, and reads it again", async () => {
    const refetch = vi.fn();
    state.refetchComparison = refetch;
    state.comparison = undefined;
    state.comparisonError = new Error("boom");
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    expect(screen.getByRole("alert")).toHaveTextContent("The verdict could not be read.");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("says when the confirmed changes make it worse as a whole", async () => {
    worseDraft();
    state.comparison = { ...(state.comparison as object), overall: "worse" };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByText("How this was measured", { selector: "summary" }));
    expect(screen.getByText("Breaks cases").className).toContain("destructive");
    expect(screen.getByText("Worse overall")).toBeInTheDocument();
    expect(
      screen.getByText(/Worse overall: across every confirmed change, Draft does worse than v6\./),
    ).toBeVisible();
  });

  it("keeps a run that breaks a case mixed, however much better it is overall", () => {
    worseDraft();
    state.comparison = {
      ...(state.comparison as object),
      verdict: "mixed",
      regressions_confirmed: 1,
      fixed_confirmed: 10,
      overall: "better",
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("Mixed").className).toContain("warning");
    // A qualifier beside the verdict, never a green one in its place.
    expect(screen.getByText("Better overall").className).not.toContain("success");
  });

  it("says what it sent to review itself, and when its judge graded its own model", () => {
    state.run = {
      ...state.run,
      run: evalRun({ routed_to_review: 3, routed_replacing: 1, judge_model_profile_id: "m1" }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(
      screen.getByText(
        "This run sent 3 answers to review itself: the regressions it confirmed and the answers the judge failed to grade. That replaced 1 older answer of this agent still waiting on the same case.",
      ),
    ).toBeVisible();
    expect(screen.getByText(/The judge graded on gpt-4.1, the model that answered/)).toBeVisible();
  });

  it("names a check's sides by what it adds, and says a check sends nothing to review", () => {
    state.run = {
      ...state.run,
      run: evalRun({
        proposal_check: { kind: "agent", base_version: 2, on_draft: false, suggestions: 1 },
        arms: [
          arm({ source: "explicit", version_number: null }),
          arm({ id: "arm-0", role: "baseline", version_number: 2 }),
        ],
      }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getAllByText(/v2 \+ 1 suggestion/).length).toBeGreaterThan(1);
    expect(
      screen.getByText(
        "A check sends nothing to review by itself: nothing is accepted by checking. Send its failed answers by hand if a person should look at them.",
      ),
    ).toBeVisible();
  });

  it("names a skill's check by its agent, on the skill as it is and as proposed", async () => {
    loaded.agent = {
      can_run: true,
      can_view_configuration: true,
      can_edit: true,
      name: "Online returns desk",
    };
    state.run = {
      ...state.run,
      run: evalRun({
        proposal_check: { kind: "skill", base_version: 3, on_draft: false, suggestions: 0 },
        arms: [
          arm({ source: "explicit", version_number: 3, skill_ids: ["skill-1"] }),
          arm({
            id: "arm-0",
            role: "baseline",
            version_number: 3,
            skill_versions: [{ skill_id: "skill-1", number: 4, fork_name: null }],
          }),
        ],
      }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByRole("tab", { name: "Details" }));
    expect(screen.getAllByText(/Online returns desk · proposed skill/).length).toBeGreaterThan(0);
    expect(
      screen.getAllByText(/Online returns desk · current skill \(v4\)/).length,
    ).toBeGreaterThan(0);
    expect(screen.queryByText(/v3 \+ proposed skill/)).toBeNull();
  });

  it("says a check's stage is one, names its sides by their text and judges it truthfully", async () => {
    loaded.agent = {
      can_run: true,
      can_view_configuration: true,
      can_edit: true,
      name: "Store counter",
    };
    state.run = {
      ...state.run,
      run: evalRun({
        proposal_check: {
          kind: "skill",
          base_version: 3,
          on_draft: false,
          suggestions: 1,
          skill_check_id: "check-9",
          not_asked: 5,
          measurement: {
            train_case_ids: [],
            holdout_case_ids: ["case-1"],
            excluded_case_ids: ["a", "b", "c", "d", "e"],
            gradable_holdout: 1,
            minimum_holdout: 5,
          },
        },
        excluded_case_ids: ["a", "b", "c", "d", "e", "f"],
        arms: [
          arm({ source: "explicit", version_number: 3, skill_ids: ["skill-1"] }),
          arm({
            id: "arm-0",
            role: "baseline",
            version_number: 3,
            skill_versions: [{ skill_id: "skill-1", number: 3, fork_name: null }],
          }),
        ],
      }),
    };
    state.comparison = comparison({
      verdict: "invalid",
      invalid_reason: "Add 4 more held-out test questions to measure a change",
      invalid_reason_code: "too_few_held_out",
      invalid_reason_params: { missing: 4 },
      baseline_summary: null,
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByRole("tab", { name: "Details" }));

    expect(screen.getByText(/Stage of the check of returns-policy on Store counter/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Open the check" })).toHaveAttribute(
      "href",
      "/skills/skill-1?tab=history&check=check-9",
    );
    expect(screen.getByText(/too few held-out questions to judge/)).toBeVisible();
    expect(screen.queryByText(/different judge or rubric/)).toBeNull();
    expect(screen.queryByText(/Add 4 more held-out/)).toBeNull();
    expect(screen.queryByText("Questions used to write the changes")).toBeNull();
    expect(
      screen.getByText(/5 questions of this dataset were not in this stage's sample/),
    ).toBeVisible();
    expect(screen.getByText(/1 case was left out: taken from the conversations/)).toBeVisible();
    expect(screen.getAllByText(/Proposed text/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Current v3/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/of an expected/)).toBeNull();
    expect(screen.queryByRole("link", { name: "Back to Build" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Back to the skill change" })).toBeNull();
  });

  it("names a check stage's sides before the skill and the fork it reads are known", async () => {
    skills.readable = false;
    loaded.agent = {
      can_run: true,
      can_view_configuration: true,
      can_edit: true,
      name: "Store counter",
    };
    state.run = {
      ...state.run,
      run: evalRun({
        proposal_check: {
          kind: "skill",
          base_version: 3,
          on_draft: false,
          suggestions: 1,
          skill_check_id: "check-9",
        },
        arms: [
          arm({ source: "explicit", version_number: 3, skill_ids: ["skill-1"] }),
          arm({
            id: "arm-0",
            role: "baseline",
            version_number: 3,
            skill_versions: [{ skill_id: "skill-1", number: 2, fork_name: "Prints" }],
          }),
        ],
      }),
    };
    state.comparison = comparison({
      verdict: "invalid",
      invalid_reason: "Add 4 more held-out test questions to measure a change",
      invalid_reason_code: "too_few_held_out",
      invalid_reason_params: { missing: 4 },
      baseline_summary: null,
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByRole("tab", { name: "Details" }));

    expect(screen.getAllByText(/Current “Prints” v2/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Stage of the check of a skill on Store counter/)).toBeVisible();
  });

  it("says a run outside a check is too small to compare, not graded differently", () => {
    state.comparison = comparison({
      verdict: "invalid",
      invalid_reason: "Add 4 more held-out test questions to measure a change",
      invalid_reason_code: "too_few_held_out",
      invalid_reason_params: { missing: 4 },
      baseline_summary: null,
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    expect(screen.getByText(/cannot be compared yet: too few held-out/)).toBeVisible();
    expect(
      screen.getByText("Add 4 more held-out test questions to measure a change."),
    ).toBeVisible();
    expect(skills.asked.every((id) => id === null)).toBe(true);
  });

  it("says when it could not send its answers to review, beside the way to send them", () => {
    review.canEdit = true;
    state.run = {
      ...state.run,
      run: evalRun({
        routing_error: { code: "REVIEW_CLOSED", message: "The review queue is closed." },
      }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(
      screen.getByText(
        "This run couldn't send its answers to review itself, so send the failed ones by hand. Why: The review queue is closed.",
      ),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Send the failed case to review" })).toBeVisible();
  });

  it("draws no flip while the run answers, and names the side a case was not graded on", () => {
    state.run = { ...state.run, run: evalRun({ status: "running", first_done: 1 }) };
    const { unmount } = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByText("Got worse")).toBeNull();
    unmount();

    const undecided = (id: string, side: "baseline" | "candidate") => ({
      ...FLIP,
      case_id: id,
      flip: "incomplete" as const,
      confirmed: false,
      [side]: null,
    });
    state.run = { ...state.run, run: evalRun() };
    state.cases = {
      cases: [evalCase(), evalCase({ case_id: "case-2" })],
      total: 2,
      isLoading: false,
      error: null,
    };
    state.comparison = comparison({
      cases: [undecided("case-1", "candidate"), undecided("case-2", "baseline")],
    });
    const again = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("Not graded on v7")).toBeInTheDocument();
    expect(screen.getByText("Not graded on Draft")).toBeInTheDocument();
    again.unmount();

    // With nothing to compare with, the only side there is.
    state.comparison = comparison({ baseline: null, cases: [undecided("case-2", "baseline")] });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("Not graded on v7")).toBeInTheDocument();
  });

  it("says no change held when nothing reproduced", async () => {
    state.comparison = comparison({
      verdict: "no_difference",
      regressions_confirmed: 0,
      regressions_unconfirmed: 1,
      fixed_unconfirmed: 1,
      cases: [],
    });
    const { unmount } = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByText("How this was measured", { selector: "summary" }));
    expect(screen.getByText("No reproducible change")).toBeInTheDocument();
    expect(
      screen.getByText(
        /No change held: 2 cases changed once and came out differently when asked again, so any difference in pass rate between v7 and Draft on refunds is not a reproducible change\./,
      ),
    ).toBeVisible();
    expect(screen.queryByText(/test on a steadier model/)).toBeNull();
    unmount();

    state.comparison = comparison({
      verdict: "no_difference",
      regressions_confirmed: 0,
      regressions_unconfirmed: 0,
      fixed_unconfirmed: 0,
      cases: [],
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByText("How this was measured", { selector: "summary" }));
    expect(screen.getByText(/No change held: v7 does as well as Draft on refunds\./)).toBeVisible();
  });

  it("suggests a steadier model when much changed and nothing held", async () => {
    const unsteady = /Run it again, or test on a steadier model/;
    state.comparison = comparison({
      verdict: "no_difference",
      regressions_unconfirmed: 4,
      fixed_unconfirmed: 2,
      cases: [],
    });
    const many = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByText("How this was measured", { selector: "summary" }));
    expect(screen.getByText(unsteady)).toBeVisible();
    many.unmount();

    // One change, but the pass rate moved by more than a fifth.
    state.comparison = comparison({
      verdict: "no_difference",
      regressions_unconfirmed: 1,
      candidate_summary: { ...SUMMARY, pass_rate: 0.33 },
      baseline_summary: { ...SUMMARY, pass_rate: 0.7 },
      cases: [],
    });
    const far = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByText("How this was measured", { selector: "summary" }));
    expect(screen.getByText(unsteady)).toBeVisible();
    far.unmount();

    // One change and no rates to set apart.
    state.comparison = comparison({
      verdict: "no_difference",
      regressions_unconfirmed: 1,
      candidate_summary: { ...SUMMARY, pass_rate: null },
      baseline_summary: null,
      cases: [],
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByText(unsteady)).toBeNull();
  });

  it("grades again the answers the judge left ungraded, for who may run the dataset", async () => {
    state.run = { ...state.run, run: evalRun({ ungraded_score_ids: ["s1", "s2"] }) };
    const { unmount } = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText(/2 answers were not graded/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Grade again" })).toBeNull();
    unmount();

    review.canRun = true;
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByRole("button", { name: "Grade again" }));
    expect(review.rescore).toHaveBeenCalledWith(["s1", "s2"], expect.any(Object));
    const { onSuccess, onError } = review.rescore.mock.calls[0]![1] as {
      onSuccess: (count: number) => void;
      onError: (failure: Error) => void;
    };
    onSuccess(2);
    expect(toastSuccess).toHaveBeenCalledWith("2 answers graded again");
    onError(new Error("judge down"));
    expect(toastError).toHaveBeenCalled();
  });

  it("opens the case a link names, and every case after", async () => {
    navigation.params = new URLSearchParams("case=case-1");
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(state.casesArgs.at(-1)).toEqual([
      "run-1",
      expect.objectContaining({ caseIds: ["case-1"] }),
    ]);
    expect(screen.getByText("Showing the one case you opened.")).toBeInTheDocument();
    expect(screen.getByText("You have 30 days.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show every case" }));
    expect(state.casesArgs.at(-1)).toEqual(["run-1", expect.objectContaining({ caseIds: null })]);
  });

  it("closes the case beside the list", async () => {
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    const beside = screen.getByRole("complementary");
    await userEvent.click(within(beside).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("complementary")).toBeNull();
  });

  it("shows no verdict for a run with no candidate to give one about", () => {
    state.run = { ...state.run, run: evalRun({ arms: [] }) };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByRole("heading", { name: "Evaluation result" })).toBeVisible();
    expect(screen.queryByRole("link", { name: "Back to Build" })).toBeNull();
  });

  it("names no rerun allowance when a run had none", () => {
    state.run = {
      ...state.run,
      run: evalRun({ rerun_ceiling_usd: "0", expected_usd: "0.050000" }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText(/of an expected \$0.05$/)).toBeInTheDocument();
  });

  it("sends what failed to review, for who may edit the dataset", async () => {
    review.canEdit = true;
    review.mutate = vi.fn((_arm: unknown, options: { onSuccess: (sent: unknown) => void }) =>
      options.onSuccess({ queued: 1, replaced: 0, already: 0 }),
    );
    const { unmount } = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    await userEvent.click(screen.getByRole("button", { name: "Send the failed case to review" }));

    expect(review.mutate).toHaveBeenCalledWith("arm-1", expect.anything());
    expect(toastSuccess).toHaveBeenCalledWith("1 case sent to review.");
    unmount();

    review.mutate = vi.fn((_arm: unknown, options: { onSuccess: (sent: unknown) => void }) =>
      options.onSuccess({ queued: 3, replaced: 2, already: 1 }),
    );
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByRole("button", { name: "Send the failed case to review" }));
    expect(toastSuccess).toHaveBeenLastCalledWith(
      "3 cases sent to review, replacing 2 older ones that were waiting; 1 not sent: already waiting, decided or older than the one waiting.",
    );
  });

  it("says when sending to review was refused", async () => {
    review.canEdit = true;
    review.mutate = vi.fn((_arm: unknown, options: { onError: (e: Error) => void }) =>
      options.onError(new Error("refused")),
    );
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByRole("button", { name: /to review/ }));
    expect(toastError).toHaveBeenCalled();
  });

  it("offers no review to who may not edit the dataset, or when nothing failed", () => {
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByRole("button", { name: /to review/ })).toBeNull();
    cleanup();

    review.canEdit = true;
    state.run = {
      ...state.run,
      run: evalRun({ arms: [arm({ unsent_failed: 0 })] }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByRole("button", { name: /to review/ })).toBeNull();
  });

  it("offers to send what the run did not send itself", () => {
    review.canEdit = true;
    state.run = {
      ...state.run,
      run: evalRun({ routed_to_review: 1, arms: [arm({ unsent_failed: 2 })] }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByRole("button", { name: "Send the other 2 failed cases" })).toBeVisible();
  });

  it("names each side's ungraded cases and keeps Publish from leading over them", () => {
    worseDraft();
    state.comparison = {
      ...(state.comparison as object),
      verdict: "better",
      regressions_confirmed: 0,
      fixed_confirmed: 1,
      cases: [
        { ...FLIP, flip: "fixed", baseline: false, candidate: true, candidate_reruns: [true] },
      ],
    };
    state.run = {
      ...state.run,
      run: evalRun({
        ungraded_score_ids: ["s1", "s2"],
        arms: [
          arm({
            source: "draft",
            version_number: null,
            summary: { ...SUMMARY, incomplete: 2 },
            ungraded_cases: [
              { case_id: "c1", input: "$700 TV, can I return it?" },
              { case_id: "c2", input: "Is shipping free?" },
            ],
          }),
          arm({ id: "arm-0", role: "baseline", version_number: 6 }),
        ],
      }),
    };
    loaded.agent = {
      can_run: true,
      can_view_configuration: true,
      can_edit: true,
      can_publish: true,
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(
      screen.getByText(
        "2 cases of Draft were not graded: “$700 TV, can I return it?” and 1 more. Grade again before deciding.",
      ),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "Publish" }).className).not.toContain("bg-action");
  });

  it("says a run is confirming its flips once every first answer is in", () => {
    state.comparison = undefined;
    state.run = {
      ...state.run,
      run: evalRun({
        status: "running",
        first_done: 4,
        first_total: 4,
        attempts_done: 5,
        attempts_total: 8,
      }),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText(/Confirming the cases that changed: 1 of 4 reruns in/)).toBeVisible();
  });

  it("shows the cases that broke at least once when some did not break again", () => {
    worseDraft();
    state.comparison = { ...(state.comparison as object), regressions_unconfirmed: 1 };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(
      screen.getByRole("button", { name: "Show the 5 cases that broke at least once" }),
    ).toBeVisible();
  });

  it("says a reader without access cannot open the run, rather than that it broke", () => {
    state.run = {
      ...state.run,
      run: undefined,
      error: new ApiError(403, "Insufficient permissions"),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("You can't open this eval run")).toBeVisible();
  });

  it("keeps the run on screen when reading it again fails", () => {
    state.run = {
      ...state.run,
      run: evalRun({ suite: { id: "suite-1", name: "Nightly", trigger: "schedule" } }),
      error: new ApiError(502, "Bad gateway"),
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    expect(screen.getByText("Started by the suite Nightly on its schedule.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("closes a run whose access was taken away while it was open", () => {
    state.run = { ...state.run, error: new ApiError(403, "Insufficient permissions") };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("You can't open this eval run")).toBeVisible();
  });

  it("marks a case a person's review overturned", () => {
    state.cases = {
      cases: [
        evalCase({
          attempts: [
            attempt({
              outcome: true,
              score: { id: "s1", passed: false, human_passed: true, results: [] } as never,
            }),
          ],
        }),
      ],
      total: 1,
      isLoading: false,
      error: null,
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("Corrected by a person")).toBeInTheDocument();
  });

  it("offers to test again, not to publish, once the draft moved on", async () => {
    worseDraft();
    state.run = { ...state.run, run: { ...(state.run.run as object), draft_changed: true } };
    loaded.agent = {
      can_run: true,
      can_view_configuration: true,
      can_edit: true,
      can_publish: true,
    };
    const { unmount } = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    // Testing again starts a run of the draft, which this reader may not.
    expect(screen.getByText("The draft changed after this run.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Test again" })).toBeNull();
    unmount();

    review.canRun = true;
    loaded.agent = undefined;
    const again = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByRole("button", { name: "Test again" })).toBeNull();
    again.unmount();

    loaded.agent = { can_run: true, can_view_configuration: true, can_edit: true };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByRole("link", { name: "Publish" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Test again" }));
    expect(testAgain.props.at(-1)).toEqual(
      expect.objectContaining({ agentId: "agent-1", datasetId: "ds-1", target: "compare" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "start-dialog" }));
    expect(screen.queryByRole("button", { name: "start-dialog" })).toBeNull();
  });

  it("offers no publish to who may not publish", () => {
    worseDraft();
    const { unmount } = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByRole("link", { name: "Publish" })).toBeNull();
    unmount();

    // An editor of this agent who may not publish it - a Member on their own.
    loaded.agent = {
      can_run: true,
      can_view_configuration: true,
      can_edit: true,
      can_publish: false,
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByRole("link", { name: "Publish" })).toBeNull();
  });

  it("calls a run with nothing before it the first result", () => {
    state.comparison = comparison({
      baseline: null,
      verdict: null,
      regressions_confirmed: 0,
      fixed_unconfirmed: 0,
      baseline_summary: null,
      cases: [],
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    expect(
      screen.getByText(
        "This is the first result of v7 on refunds: 75% of the decided cases pass. Later versions are compared with it.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("How the two compare")).toBeNull();
    expect(screen.queryByRole("button", { name: /that broke/ })).toBeNull();
  });

  it("says why two sides cannot be compared", () => {
    state.comparison = comparison({
      verdict: "invalid",
      invalid_reason: "The two sides were graded by a different judge, model or rubric.",
      baseline_summary: null,
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText(/v7 and Draft cannot be compared/)).toBeVisible();
    expect(screen.getByText(/graded by a different judge, model or rubric/)).toBeVisible();
  });

  it("while it answers, says how far it got and holds the comparison back", async () => {
    state.run = {
      ...state.run,
      run: evalRun({
        status: "running",
        paired: true,
        first_done: 1,
        attempts_done: 1,
        error: "A case ran into a budget.",
      }),
    };
    state.cases = {
      cases: [evalCase({ attempts: [attempt({ status: "running", outcome: null })] })],
      total: 1,
      isLoading: false,
      error: null,
    };
    cancel.mutate.mockImplementation((_: unknown, options: { onError: (e: Error) => void }) =>
      options.onError(new Error("Only whoever started this eval can stop it")),
    );
    // Whoever started it may stop it.
    useAuthStore.setState({ user: { id: "u1" } as User });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);

    expect(screen.getByRole("progressbar")).toHaveTextContent("25%");
    expect(screen.getByText("The comparison appears when both sides finish.")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Evaluation result" })).toBeVisible();
    expect(screen.queryByText("How the two compare")).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Details" }));
    expect(screen.getByRole("columnheader", { name: "Pending" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "v7 · gpt-4.1: pending" })).toBeInTheDocument();
    expect(screen.getByText("A case ran into a budget.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(cancel.mutate).toHaveBeenCalled();
    expect(toastError).toHaveBeenCalled();
    // A live run's table and its verdict are read again while it answers.
    expect(state.casesArgs.at(-1)).toEqual(["run-1", expect.objectContaining({ live: true })]);
    expect(state.comparisonArgs.at(-1)).toEqual(["run-1", { arm: "arm-1", live: true }]);
    cleanup();

    // Somebody else may not, unless they may edit this agent - whatever the role.
    useAuthStore.setState({ user: { id: "u2" } as User });
    loaded.agent = { can_run: true, can_view_configuration: true, can_edit: false };
    const other = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
    other.unmount();
    loaded.agent = { can_run: true, can_view_configuration: true, can_edit: true };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByRole("button", { name: "Stop" })).toBeVisible();
  });

  it("reads the verdict and the cases once more when the run ends, after its last reruns", () => {
    const refetch = vi.fn();
    const refetchCases = vi.fn();
    state.refetchComparison = refetch;
    state.refetchCases = refetchCases;
    state.run = { ...state.run, run: evalRun({ status: "running" }) };
    const { rerender } = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    rerender(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(refetch).not.toHaveBeenCalled();

    state.run = { ...state.run, run: evalRun({ status: "completed" }) };
    rerender(<EvalRunView agentId="agent-1" runId="run-1" />);
    rerender(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(refetch).toHaveBeenCalledTimes(1);
    expect(refetchCases).toHaveBeenCalledTimes(1);
  });

  it("compares the model a reader picks when several ran", async () => {
    state.run = {
      ...state.run,
      run: evalRun({ arms: [arm(), arm({ id: "arm-2", model_label: "claude" })] }),
    };
    state.cases = { cases: [evalCase()], total: 60, isLoading: false, error: null };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(state.comparisonArgs.at(-1)).toEqual(["run-1", { arm: "arm-1", live: false }]);
    await userEvent.click(screen.getByRole("button", { name: /next/i }));
    expect(state.casesArgs.at(-1)).toEqual(["run-1", expect.objectContaining({ skip: 25 })]);

    await userEvent.click(screen.getByRole("combobox", { name: "Compare this model" }));
    await userEvent.click(screen.getByRole("option", { name: "v7 · claude" }));
    expect(state.comparisonArgs.at(-1)).toEqual(["run-1", { arm: "arm-2", live: false }]);
    // The outcome filter reads the picked model's answers too, from their first page.
    expect(state.casesArgs.at(-1)).toEqual([
      "run-1",
      expect.objectContaining({ arm: "arm-2", skip: 0 }),
    ]);
  });

  it("moves a run opened under another agent to the agent that ran it", () => {
    navigation.params = new URLSearchParams("case=case-1");
    state.run = { ...state.run, run: evalRun({ agent_id: "agent-2" }) };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(navigation.replace).toHaveBeenCalledWith("/agents/agent-2/evals/run-1?case=case-1");
    expect(screen.queryByRole("link", { name: /back/i })).toBeNull();
  });

  it("moves a run with nothing asked of it to its agent's address alone", () => {
    state.run = { ...state.run, run: evalRun({ agent_id: "agent-2" }) };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(navigation.replace).toHaveBeenCalledWith("/agents/agent-2/evals/run-1");
  });

  it("tells an answer that never finished from one that was not decided", () => {
    state.cases = {
      cases: [
        evalCase({
          attempts: [attempt({ status: "failed", outcome: null, state: "incomplete" })],
        }),
        evalCase({ case_id: "case-2", attempts: [attempt({ outcome: null, state: "ungraded" })] }),
        evalCase({
          case_id: "case-3",
          attempts: [attempt({ status: "failed", outcome: false, state: "failed" })],
        }),
      ],
      total: 3,
      isLoading: false,
      error: null,
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByRole("img", { name: "v7 · gpt-4.1: did not finish" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "v7 · gpt-4.1: undecided" })).toBeInTheDocument();
    expect(screen.getAllByRole("img", { name: "v7 · gpt-4.1: failed" })[0]).toBeInTheDocument();
  });

  it("never shows a pass rate without the cases left undecided, and calls it inconclusive", () => {
    state.run = {
      ...state.run,
      run: evalRun({
        arms: [
          arm({
            summary: { ...SUMMARY, cases: 3, passed: 2, failed: 0, ungraded: 1, pass_rate: 1 },
          }),
          arm({ id: "arm-0", role: "baseline", version_number: 6 }),
        ],
      }),
    };
    state.comparison = comparison({
      verdict: "no_difference",
      regressions_confirmed: 0,
      cases: [],
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("Inconclusive")).toBeInTheDocument();
    expect(screen.queryByText("No reproducible change")).toBeNull();
    expect(screen.getByText(/· 1 of 3 cases undecided$/)).toBeInTheDocument();
    expect(
      screen.getByText("Inconclusive until every case is decided: 1 has nothing that grades it."),
    ).toBeInTheDocument();
  });

  it("keeps a confirmed break ahead of the cases left undecided", () => {
    state.run = {
      ...state.run,
      run: evalRun({ arms: [arm({ summary: { ...SUMMARY, incomplete: 1 } })] }),
    };
    state.comparison = comparison({ verdict: "worse", regressions_confirmed: 1, cases: [FLIP] });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("Breaks cases")).toBeInTheDocument();
    expect(screen.queryByText("Inconclusive")).toBeNull();
    expect(
      screen.getByText(
        "Inconclusive until every case is decided: 1 could not be decided - the provider or a scorer failed on it, or its tries tied.",
      ),
    ).toBeInTheDocument();
  });

  it("says which cases changed since the baseline, and when its flips could not be confirmed", () => {
    state.comparison = comparison({ changed: 2, baseline_rerun: false });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(
      screen.getByText("2 cases changed since the baseline answered, so they are not compared."),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "The baseline was not asked these cases again, so the changes are not confirmed.",
      ),
    ).toBeInTheDocument();
  });

  it.each([null, "1"])("keeps an invalid comparison neutral with broken=%s", (broken) => {
    if (broken !== null) navigation.params.set("broken", broken);
    state.run = {
      ...state.run,
      run: evalRun({ arms: [arm({ summary: { ...SUMMARY, ungraded: 1 } })] }),
    };
    state.comparison = comparison({
      verdict: "invalid",
      regressions_confirmed: 4,
      cases: [FLIP],
      invalid_reason: "The two sides were graded by a different judge, model or rubric.",
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("Not comparable")).toBeInTheDocument();
    expect(screen.queryByText("Confirmed regressions")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Show the .* cases that broke/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Got worse")).not.toBeInTheDocument();
    expect(state.casesArgs.at(-1)).toEqual(["run-1", expect.objectContaining({ caseIds: null })]);
    expect(screen.queryByText("Inconclusive")).toBeNull();
  });

  it("says a side whose every answer failed the same way could not run, not how it compares", () => {
    const error = "The model provider rejected the credentials (HTTP 401).";
    state.run = { ...state.run, run: evalRun({ arms: [arm({ failed_alike: error })] }) };
    state.comparison = comparison({ baseline: null, baseline_summary: null });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("Could not run")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Evaluation result" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "Setup needs attention" })).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent(error);
    expect(screen.queryByText("Run metrics")).toBeNull();
    expect(screen.queryByText("Completed")).toBeNull();
    expect(screen.queryByText("0%")).toBeNull();
    expect(screen.queryByText("Breaks cases")).toBeNull();
  });

  it("names a break the agent crashed into, with its error on hover", () => {
    state.cases = {
      cases: [
        evalCase({ attempts: [attempt({ status: "failed", outcome: false, state: "failed" })] }),
      ],
      total: 1,
      isLoading: false,
      error: null,
    };
    state.comparison = comparison({
      cases: [{ ...FLIP, candidate_error: "The run did not finish (RuntimeError)." }],
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    const badge = screen.getByText("Broke: the agent failed");
    expect(badge).toHaveAttribute("title", "The run did not finish (RuntimeError).");
  });

  it("filters the cases by outcome and tag, back to the first page", async () => {
    state.cases = {
      cases: [
        evalCase({ attempts: [attempt({ outcome: false })] }),
        evalCase({
          case_id: "case-2",
          input: "Lost receipt?",
          tags: [],
          attempts: [attempt({ outcome: null })],
        }),
      ],
      total: 60,
      isLoading: false,
      error: null,
    };
    state.comparison = comparison({
      candidate_summary: { ...SUMMARY, ungraded: 1 },
      cases: [
        { ...FLIP, flip: "fixed", confirmed: false },
        { ...FLIP, case_id: "case-2", flip: "unchanged" },
      ],
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("May have improved")).toBeInTheDocument();
    expect(screen.getAllByRole("img", { name: "v7 · gpt-4.1: failed" })[0]).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "v7 · gpt-4.1: undecided" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /next/i }));
    expect(state.casesArgs.at(-1)).toEqual(["run-1", expect.objectContaining({ skip: 25 })]);

    await userEvent.click(screen.getByRole("combobox", { name: "Outcome" }));
    await userEvent.click(screen.getByRole("option", { name: "Needs review" }));
    expect(state.casesArgs.at(-1)).toEqual([
      "run-1",
      expect.objectContaining({ outcome: "failed", tag: null, skip: 0 }),
    ]);
    await userEvent.click(screen.getByRole("combobox", { name: "Tag" }));
    await userEvent.click(screen.getByRole("option", { name: "#refunds" }));
    expect(state.casesArgs.at(-1)).toEqual([
      "run-1",
      expect.objectContaining({ outcome: "failed", tag: "refunds" }),
    ]);
    await userEvent.click(screen.getByRole("combobox", { name: "Outcome" }));
    await userEvent.click(screen.getByRole("option", { name: "All answers" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Tag" }));
    await userEvent.click(screen.getByRole("option", { name: "All tags" }));
    expect(state.casesArgs.at(-1)).toEqual([
      "run-1",
      expect.objectContaining({ outcome: null, tag: null }),
    ]);
  });

  it("reads the arms, the flips and the cases under the tag a reader picks", async () => {
    state.run = {
      ...state.run,
      run: evalRun({
        arms: [
          arm({ by_tag: { refunds: { ...SUMMARY, pass_rate: 0.5 } } }),
          arm({ id: "arm-0", role: "baseline", version_number: 6, by_tag: {} }),
        ],
      }),
    };
    state.comparison = comparison({
      regressions_confirmed: 1,
      fixed_confirmed: 1,
      fixed_unconfirmed: 0,
      cases: [FLIP, { ...FLIP, case_id: "case-2", flip: "fixed", tags: ["shipping"] }],
    });
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByRole("tab", { name: "Details" }));
    await userEvent.click(
      screen.getAllByText("How this was measured", { selector: "summary" }).at(-1)!,
    );
    const count = (label: string) => screen.getByText(label).nextSibling?.textContent;
    expect(count("Confirmed fixes")).toBe("1");

    await userEvent.click(screen.getByRole("combobox", { name: "Tag" }));
    await userEvent.click(screen.getByRole("option", { name: "#refunds" }));

    expect(screen.getByText("Side by side on #refunds")).toBeInTheDocument();
    const candidate = screen.getByRole("row", { name: /v7 · gpt-4\.1/ });
    const baseline = screen.getByRole("row", { name: /v6 · gpt-4\.1/ });
    expect(within(candidate).getByText("50%")).toBeInTheDocument();
    expect(within(baseline).getAllByText("—").length).toBeGreaterThan(0);
    expect(count("Confirmed regressions")).toBe("1");
    expect(count("Confirmed fixes")).toBe("0");
    expect(screen.getByText(/1 case tagged #refunds compared/)).toBeInTheDocument();
    expect(state.casesArgs.at(-1)).toEqual([
      "run-1",
      expect.objectContaining({ tag: "refunds", skip: 0 }),
    ]);

    await userEvent.click(screen.getByRole("combobox", { name: "Tag" }));
    await userEvent.click(screen.getByRole("option", { name: "All tags" }));
    expect(screen.getByText("Side by side")).toBeInTheDocument();
    expect(count("Confirmed fixes")).toBe("1");
  });

  it("holds placeholders while the cases load, and says when they could not be read", () => {
    state.comparison = undefined;
    state.run = {
      ...state.run,
      run: evalRun({ arms: [arm({ by_tag: {} })], attempts_done: 0, attempts_total: 0 }),
    };
    state.cases = { cases: [], total: 0, isLoading: true, error: null };
    const { rerender } = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByRole("combobox", { name: "Tag" })).not.toBeInTheDocument();
    expect(screen.queryByText("How the two compare")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Evaluation result" })).toBeVisible();

    state.cases = { cases: [], total: 0, isLoading: false, error: new Error("boom") };
    rerender(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("refunds v3 · v7")).toBeInTheDocument();
  });

  it("holds a placeholder while the run loads, and offers a retry when it cannot be read", async () => {
    state.run = { ...state.run, run: undefined, isLoading: true };
    const { rerender } = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByRole("status")).toBeInTheDocument();

    const refetch = vi.fn();
    state.run = { run: undefined, isLoading: false, error: new Error("gone"), refetch, cancel };
    rerender(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });
});

it("does not promise comparisons or reruns while a single version is answering", () => {
  state.run = {
    ...state.run,
    run: evalRun({ status: "running", paired: false, first_done: 2, first_total: 4 }),
  };
  renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
  expect(screen.getByRole("progressbar")).toHaveTextContent("50%");
  expect(screen.queryByText(/The comparison appears/)).not.toBeInTheDocument();
  expect(screen.queryByText(/for confirming reruns/)).not.toBeInTheDocument();
});

it("retries a failed published version without switching to an invalid draft", async () => {
  review.canRun = true;
  state.run = {
    ...state.run,
    run: evalRun({ arms: [arm({ failed_alike: "Workspace setup failed" })], draft_changed: false }),
  };
  state.comparison = comparison({ baseline: null, baseline_summary: null });
  renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
  await userEvent.click(screen.getByRole("button", { name: "Test again" }));
  expect(testAgain.props.at(-1)).toEqual(expect.objectContaining({ target: "version" }));
});

it("opens failed answers from the summary and preserves that filter across result tabs", async () => {
  renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
  await userEvent.click(screen.getByRole("button", { name: /^Review answers/ }));
  expect(state.casesArgs.at(-1)).toEqual(["run-1", expect.objectContaining({ outcome: "failed" })]);
  await userEvent.click(screen.getByRole("tab", { name: "Details" }));
  await userEvent.click(screen.getByRole("tab", { name: "Answers" }));
  expect(state.casesArgs.at(-1)).toEqual(["run-1", expect.objectContaining({ outcome: "failed" })]);
});

it("separates criterion evidence from operational metrics and reports absent family results", async () => {
  state.comparison = comparison({
    families: [
      {
        family: "Returns",
        criteria: ["Return window"],
        cases: 12,
        baseline_passed: 1,
        candidate_passed: 12,
        fixed: 11,
        broken: 0,
        fixed_confirmed: 11,
        broken_confirmed: 0,
        p_value: 0,
        settled: true,
        better: true,
        worse: false,
      },
    ],
  });
  const view = renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
  await userEvent.click(screen.getByRole("tab", { name: "What was checked" }));
  expect(screen.getByRole("row", { name: /Returns/ })).toHaveTextContent("12 of 12");
  expect(screen.getByRole("combobox", { name: "Tag" })).toBeVisible();
  expect(screen.getByRole("region", { name: "Review the answers" })).toBeVisible();
  state.comparison = comparison({ families: [] });
  view.rerender(<EvalRunView agentId="agent-1" runId="run-1" />);
  expect(
    screen.getByText("No criterion-family results are available for this run yet."),
  ).toBeVisible();
});

it("leads with a plain result and keeps measurement and secondary actions optional", async () => {
  render(<EvalRunView agentId="agent-1" runId="run-1" />);
  expect(screen.getByRole("heading", { name: "Some answers got worse" })).toBeVisible();
  expect(
    screen.getByText("Test details", { selector: "summary" }).closest("details"),
  ).not.toHaveAttribute("open");
  expect(
    screen.getByText("More actions", { selector: "summary" }).closest("details"),
  ).not.toHaveAttribute("open");
  await userEvent.click(screen.getByText("More actions", { selector: "summary" }));
  expect(screen.getByRole("link", { name: "Back to Build" })).toBeVisible();
});

it.each([true, false])(
  "offers checking rules for an ungraded test only with dataset edit access: %s",
  (canEdit) => {
    review.canEdit = canEdit;
    state.run = {
      ...state.run,
      run: evalRun({ arms: [arm({ summary: { ...SUMMARY, failed: 0, ungraded: 2 } })] }),
    };
    state.comparison = comparison({ candidate_summary: { ...SUMMARY, failed: 0, ungraded: 2 } });
    render(<EvalRunView agentId="agent-1" runId="run-1" />);
    const link = screen.queryByRole("link", { name: "Set up grading" });
    if (canEdit) expect(link).toHaveAttribute("href", "/datasets/ds-1?tab=settings");
    else expect(link).toBeNull();
  },
);

it.each(["ready", "no_permission", "no_verdict", "invalid", "stale"] as const)(
  "shows Review changes only for a current measured draft: %s",
  (situation) => {
    loaded.agent = {
      can_run: true,
      can_view_configuration: true,
      can_edit: true,
      can_publish: situation !== "no_permission",
    };
    state.run = {
      ...state.run,
      run: evalRun({
        draft_changed: situation === "stale",
        arms: [
          arm({
            source: "draft",
            version_number: null,
            summary: { ...SUMMARY, failed: 0, ungraded: 0, incomplete: 0 },
          }),
        ],
      }),
    };
    state.comparison =
      situation === "no_verdict"
        ? undefined
        : comparison({
            verdict: situation === "invalid" ? "invalid" : "better",
            overall: "better",
            regressions_confirmed: 0,
            candidate_summary: { ...SUMMARY, failed: 0, ungraded: 0, incomplete: 0 },
          });
    render(<EvalRunView agentId="agent-1" runId="run-1" />);
    if (situation === "ready")
      expect(screen.getByRole("link", { name: "Review changes" })).toHaveAttribute(
        "href",
        "/agents/agent-1?tab=build",
      );
    else expect(screen.queryByRole("link", { name: "Review changes" })).toBeNull();
  },
);

describe("evaluation result configuration boundaries", () => {
  function publishedComparison() {
    state.run = {
      ...state.run,
      run: evalRun({ arms: [arm(), arm({ id: "arm-0", role: "baseline", version_number: 6 })] }),
    };
    state.comparison = comparison({
      baseline: {
        ...comparison().candidate,
        run_id: "run-1",
        arm_id: "arm-0",
        version_number: 6,
        source: "version",
      },
      paired: true,
    });
  }

  it.each([false, true])(
    "keeps published results readable without configuration links, edit=%s",
    (canEdit) => {
      publishedComparison();
      loaded.agent = {
        can_run: true,
        can_edit: canEdit,
        can_publish: true,
        can_view_configuration: false,
      };
      renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
      expect(screen.getByRole("heading", { name: "Evaluation result" })).toBeVisible();
      expect(screen.getByText(/spent \$0.04 of an expected \$0.06/)).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "See what changed" })).not.toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Back to Build" })).not.toBeInTheDocument();
    },
  );

  it("allows a configuration reader to compare published versions without edit authority", () => {
    publishedComparison();
    loaded.agent = { can_run: true, can_edit: false, can_view_configuration: true };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByRole("link", { name: "See what changed" })).toHaveAttribute(
      "href",
      "/agents/agent-1?tab=history&from=6&to=7",
    );
  });

  it("does not offer stored draft configuration to a custom editor without configuration access", () => {
    worseDraft();
    loaded.agent = {
      can_run: true,
      can_edit: true,
      can_publish: true,
      can_view_configuration: false,
    };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.queryByRole("link", { name: "See what changed" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Back to Build" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Publish" })).not.toBeInTheDocument();
  });

  it("does not offer to rerun the stored draft to a custom editor without configuration access", () => {
    worseDraft();
    review.canRun = true;
    state.run = { ...state.run, run: { ...(state.run.run as object), draft_changed: true } };
    loaded.agent = { can_run: true, can_edit: true, can_view_configuration: false };
    const dialogsBefore = testAgain.props.length;
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    expect(screen.getByText("The draft changed after this run.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Test again" })).not.toBeInTheDocument();
    expect(testAgain.props).toHaveLength(dialogsBefore);
  });

  it("keeps stopping one's own live evaluation operational without configuration access", async () => {
    useAuthStore.setState({ user: { id: "u1" } as User });
    state.run = { ...state.run, run: evalRun({ status: "running" }) };
    loaded.agent = { can_run: true, can_edit: false, can_view_configuration: false };
    renderDetailedResult(<EvalRunView agentId="agent-1" runId="run-1" />);
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(cancel.mutate).toHaveBeenCalledExactlyOnceWith(undefined, expect.any(Object));
  });
});

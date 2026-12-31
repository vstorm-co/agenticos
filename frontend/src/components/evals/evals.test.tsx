import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  CANDIDATE_ESTIMATE,
  ESTIMATE,
  SUMMARY,
  arm,
  attempt,
  comparison,
  evalRun,
} from "@/test-utils/eval-runs";
import { caseScore } from "@/test-utils/scores";
import { ArmsTable } from "./arms-table";
import { CaseDetail } from "./case-detail";
import { ComparisonCard } from "./comparison-card";
import { EstimateSummary } from "./estimate-summary";
import { EvalStatusBadge } from "./eval-status-badge";
import { EvalsPanel } from "./evals-panel";
import { RunsTable } from "./runs-table";
import { VerdictChip } from "./run-row";
import { sideName } from "./names";
import { limitValue, percent, seconds } from "./format";

const evalRuns = vi.hoisted(() => ({
  value: {} as Record<string, unknown>,
  asked: [] as unknown[],
}));
vi.mock("@/hooks/use-eval-runs", () => ({
  useEvalRuns: (...args: unknown[]) => {
    evalRuns.asked.push(args);
    return evalRuns.value;
  },
}));
const datasets = vi.hoisted(() => ({
  items: [] as unknown[],
  isLoading: false,
  error: null as Error | null,
  refetch: (() => undefined) as () => unknown,
}));
vi.mock("@/hooks/use-datasets", () => ({
  useDatasets: () => ({
    datasets: datasets.items,
    isLoading: datasets.isLoading,
    error: datasets.error,
    refetch: datasets.refetch,
  }),
}));
vi.mock("./start-eval-dialog", () => ({
  StartEvalDialog: ({ onOpenChange }: { onOpenChange: (open: boolean) => void }) => (
    <button onClick={() => onOpenChange(false)}>start-dialog</button>
  ),
}));

beforeEach(() => {
  datasets.items = [];
  datasets.isLoading = false;
  datasets.error = null;
  evalRuns.value = { runs: [], isLoading: false, error: null, refetch: vi.fn() };
});

describe("format", () => {
  it("reads money, shares and durations, and a dash for nothing", () => {
    expect(limitValue(" 0,92 ")).toBe("0.92");
    expect(percent(0.75, "en")).toBe("75%");
    expect(percent(null, "en")).toBe("—");
    expect(seconds(1500, "en")).toBe("1.5s");
    expect(seconds(null, "en")).toBe("—");
  });
});

describe("EvalStatusBadge", () => {
  it("names where the run is", () => {
    render(<EvalStatusBadge status="budget_exceeded" />);
    expect(screen.getByText("Out of budget")).toBeInTheDocument();
  });
});

describe("sideName", () => {
  const t = (key: string, values?: { version?: number }) =>
    values ? `${key}:${values.version}` : key;

  it("names a version by its number, a draft and a proposal by what they are", () => {
    expect(sideName(arm(), t)).toBe("version:7");
    expect(sideName(arm({ source: "draft", version_number: null }), t)).toBe("draft");
    expect(sideName(arm({ source: "explicit", version_number: null }), t)).toBe("proposed");
  });
});

/** A finished run of v7 against v6 on refunds that made things worse. */
function worse(overrides: Parameters<typeof evalRun>[0] = {}) {
  return evalRun({
    arms: [arm(), arm({ id: "arm-2", model_label: "claude" })],
    outcome: {
      candidate_arm_id: "arm-1",
      verdict: "worse",
      baseline: { ...comparison().candidate, run_id: "run-0", version_number: 6 },
      regressions_confirmed: 4,
      fixed_confirmed: 0,
      candidate_pass_rate: 0.75,
      baseline_pass_rate: 1,
      overall: null,
      candidate_first_pass_rate: null,
      baseline_first_pass_rate: null,
      candidate_undecided: 0,
      candidate_crashed: 0,
    },
    ...overrides,
  });
}

describe("RunsTable", () => {
  it("says a run could not run rather than giving it a pass rate", () => {
    render(
      <RunsTable runs={[evalRun({ arms: [arm({ failed_alike: "Workspace unavailable" })] })]} />,
    );
    expect(screen.getByText("Could not run")).toBeInTheDocument();
    expect(screen.queryByText("0%")).toBeNull();
    expect(screen.queryByText(/of .* passed/)).toBeNull();
  });
});

describe("EvalsPanel", () => {
  it("pages through runs past the hundred one page reads", async () => {
    evalRuns.value = { ...evalRuns.value, runs: [evalRun()], total: 150 };
    render(<EvalsPanel agentId="agent-1" canStart />);
    expect(evalRuns.asked.at(-1)).toEqual(["agent-1", { skip: 0, limit: 100 }]);

    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(evalRuns.asked.at(-1)).toEqual(["agent-1", { skip: 100, limit: 100 }]);
  });

  it("lists all runs with their comparison and model rates", async () => {
    evalRuns.value = {
      ...evalRuns.value,
      runs: [
        evalRun({
          id: "run-3",
          dataset_id: "ds-2",
          dataset_name: "shipping",
          status: "running",
          arms: [
            arm({ source: "draft", version_number: null }),
            arm({ id: "b", role: "baseline" }),
          ],
        }),
        worse(),
        evalRun({
          id: "run-0",
          created_at: "2026-10-13T10:00:00Z",
          outcome: { ...worse().outcome!, verdict: null, baseline: null },
        }),
        evalRun({ id: "run-00", created_at: "2026-10-12T10:00:00Z" }),
      ],
    };
    render(<EvalsPanel agentId="agent-1" canStart />);

    expect(screen.getByRole("table")).toBeInTheDocument();
    const compared = screen.getByRole("link", { name: /v7 vs v6/ });
    expect(compared).toHaveAttribute("href", "/agents/agent-1/evals/run-1");
    const row = compared.closest("tr");
    if (!row) throw new Error("An evaluation has no table row");
    expect(within(row).getAllByText("Breaks 4").length).toBeGreaterThan(0);
    expect(within(row).getAllByText("gpt-4.1").length).toBeGreaterThan(0);
    expect(within(row).getAllByText("75%")).toHaveLength(2);
    expect(within(row).getAllByText("claude").length).toBeGreaterThan(0);
    expect(
      screen
        .getAllByRole("link")
        .some((link) => link.getAttribute("href") === "/agents/agent-1/evals/run-0"),
    ).toBe(true);
    const live = screen.getByRole("link", { name: /Draft vs v7/ });
    expect(within(live).getByText("Running")).toBeInTheDocument();
    expect(within(live).queryByText("Pending")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Run evals" }));
    await userEvent.click(screen.getByText("start-dialog"));
    expect(screen.queryByText("start-dialog")).not.toBeInTheDocument();
  });

  it("draws versions as steps, the newest run of each, and none for a single version", () => {
    const v6 = [arm({ version_number: 6, summary: { ...SUMMARY, pass_rate: 0.5 } })];
    evalRuns.value = {
      ...evalRuns.value,
      runs: [
        evalRun(),
        evalRun({ id: "run-7a", created_at: "2026-10-13T10:00:00Z" }),
        evalRun({ id: "run-6", created_at: "2026-10-12T10:00:00Z", arms: v6 }),
        evalRun({
          id: "other",
          created_at: "2026-10-11T10:00:00Z",
          dataset_id: "ds-2",
          arms: [arm({ version_number: 5 })],
        }),
        evalRun({
          id: "setup",
          created_at: "2026-10-10T10:00:00Z",
          arms: [arm({ version_number: 4, failed_alike: "Workspace unavailable" })],
        }),
      ],
    };
    const { rerender } = render(<EvalsPanel agentId="agent-1" canStart />);
    const steps = within(screen.getByRole("region", { name: "Version by version" }));
    expect(steps.getByText("refunds")).toBeInTheDocument();
    expect(
      steps.getAllByRole("link").map((step) => [step.textContent, step.getAttribute("href")]),
    ).toEqual([
      ["50%v6", "/agents/agent-1/evals/run-6"],
      ["75%v7", "/agents/agent-1/evals/run-1"],
    ]);

    evalRuns.value = {
      ...evalRuns.value,
      runs: [evalRun(), evalRun({ id: "b", status: "queued" })],
    };
    rerender(<EvalsPanel agentId="agent-1" canStart />);
    expect(screen.queryByRole("region", { name: "Version by version" })).toBeNull();
  });

  it("shows unresolved cases separately from a model's pass rate", () => {
    evalRuns.value = {
      ...evalRuns.value,
      runs: [
        evalRun({ arms: [arm({ summary: { ...arm().summary, incomplete: 1, ungraded: 1 } })] }),
      ],
    };
    render(<EvalsPanel agentId="agent-1" canStart />);
    expect(screen.getByText("2 undecided")).toBeInTheDocument();
  });

  it("lists a run that has no candidate side without naming one", () => {
    evalRuns.value = { ...evalRuns.value, runs: [evalRun({ arms: [], status: "failed" })] };
    render(<EvalsPanel agentId="agent-1" canStart />);
    expect(screen.getByRole("link", { name: /Failed/ })).toHaveAttribute(
      "href",
      "/agents/agent-1/evals/run-1",
    );
  });

  it("sends an agent with no dataset to create one first", () => {
    render(<EvalsPanel agentId="agent-1" canStart />);
    expect(screen.getByText("Create a dataset first")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to datasets" })).toHaveAttribute(
      "href",
      "/datasets",
    );
  });

  it("decides between the empty states only once the datasets are read", async () => {
    datasets.isLoading = true;
    const { rerender } = render(<EvalsPanel agentId="agent-1" canStart />);
    expect(screen.queryByText("Create a dataset first")).toBeNull();

    datasets.isLoading = false;
    datasets.error = new Error("boom");
    datasets.refetch = vi.fn();
    rerender(<EvalsPanel agentId="agent-1" canStart />);
    expect(screen.queryByText("Create a dataset first")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(datasets.refetch).toHaveBeenCalled();
  });

  it("offers the first run once a dataset exists, and only to who may start one", async () => {
    datasets.items = [{ id: "ds-1" }];
    const { rerender } = render(<EvalsPanel agentId="agent-1" canStart={false} />);
    expect(screen.queryByRole("button", { name: "Run evals" })).not.toBeInTheDocument();

    rerender(<EvalsPanel agentId="agent-1" canStart />);
    expect(screen.getByText("No evals yet")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Run evals" }));
    expect(screen.getByText("start-dialog")).toBeInTheDocument();
  });

  it("says when the runs could not be read, and retries", async () => {
    const refetch = vi.fn();
    evalRuns.value = { runs: [], isLoading: false, error: new Error("boom"), refetch };
    render(<EvalsPanel agentId="agent-1" canStart />);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("holds a placeholder while the runs load", () => {
    evalRuns.value = { ...evalRuns.value, isLoading: true };
    render(<EvalsPanel agentId="agent-1" canStart={false} />);
    expect(screen.getByRole("status")).toBeInTheDocument();
  });
});

describe("EstimateSummary", () => {
  it.each([
    { agent: "-0.12", org: "98", exceeded: "$0.12" },
    { agent: "2", org: "-0.30", exceeded: "$0.30" },
    { agent: "0", org: "0", exceeded: null },
  ])(
    "distinguishes remaining funds from exceeding a budget: $agent / $org",
    ({ agent, org, exceeded }) => {
      render(
        <EstimateSummary
          agentId="agent-1"
          judgeName={null}
          scoring={null}
          estimate={{ ...ESTIMATE, agent_after_usd: agent, org_after_usd: org }}
        />,
      );
      expect(screen.getByText("Agent budget after this run")).toBeInTheDocument();
      expect(screen.getByText("Organization budget after this run")).toBeInTheDocument();
      if (exceeded) {
        expect(screen.getByText(`Over by ${exceeded}`)).toHaveClass("text-destructive-ink");
        expect(screen.queryByText(`-${exceeded}`)).not.toBeInTheDocument();
      } else {
        expect(screen.queryByText(/Over by/)).not.toBeInTheDocument();
      }
    },
  );

  it("warns when the judge would grade on the model it grades", () => {
    const { unmount } = render(
      <EstimateSummary agentId="agent-1" judgeName={null} estimate={ESTIMATE} scoring={null} />,
    );
    expect(screen.queryByText(/the model being tested/)).toBeNull();
    unmount();
    render(
      <EstimateSummary
        agentId="agent-1"
        judgeName={null}
        estimate={{ ...ESTIMATE, judge_model_profile_id: "m1" }}
        scoring={null}
      />,
    );
    expect(screen.getByText(/The judge grades on gpt-4.1, the model being tested/)).toBeVisible();
  });

  it("names a check's sides, before it starts, by what the suggestions add", () => {
    render(
      <EstimateSummary
        agentId="agent-1"
        judgeName={null}
        estimate={{
          ...ESTIMATE,
          arms: [
            { ...CANDIDATE_ESTIMATE, source: "explicit" },
            { ...CANDIDATE_ESTIMATE, role: "baseline", source: "draft" },
          ],
          proposal_check: { kind: "agent", base_version: 6, on_draft: true, suggestions: 2 },
        }}
        scoring={null}
      />,
    );
    expect(screen.getByText(/Draft \+ 2 suggestions · gpt-4.1/)).toBeVisible();
    expect(screen.getByText(/^Draft · gpt-4.1/)).toBeVisible();
  });

  it("shows each arm, the judge, the total and what the budgets keep after it", () => {
    render(
      <EstimateSummary
        agentId="agent-1"
        judgeName={null}
        estimate={ESTIMATE}
        scoring={{
          checks: { enabled: false, required: false, defaults: [] },
          trajectory: { enabled: true, required: false },
          reference: { enabled: true, required: false },
          judge: {
            enabled: true,
            agent_id: null,
            model_profile_id: null,
            scale_max: 5,
            pass_at: 4,
            criteria: [
              { name: "Policy", description: "", required: true },
              { name: "Tone", description: "", required: false },
            ],
          },
          review: { select: "none" },
        }}
      />,
    );
    expect(screen.getByText("Draft · gpt-4.1")).toBeInTheDocument();
    expect(screen.getByText(/v6 · gpt-4.1/)).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /answers from the run of .*, same model/ }),
    ).toHaveAttribute("href", "/agents/agent-1/evals/run-0");
    expect(screen.getByText("Eval judge")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Graded by expected tool calls, the reference answer, and Eval judge on Policy and Tone.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("20 cases, most likely")).toBeInTheDocument();
    expect(screen.getByText(/would cost at most \$0.90/)).toBeInTheDocument();
    expect(screen.getByText("$9.80")).toBeInTheDocument();
    expect(screen.getByText("$99.70")).toBeInTheDocument();
    expect(screen.queryByText(/more than a budget has left/)).not.toBeInTheDocument();
  });

  it("says when there is no cap, and when the run does not fit", () => {
    render(
      <EstimateSummary
        agentId="agent-1"
        scoring={null}
        judgeName="Policy judge"
        estimate={{
          ...ESTIMATE,
          arms: [
            { ...CANDIDATE_ESTIMATE, basis: "fallback" },
            { ...ESTIMATE.arms[1]!, cached_at: null },
          ],
          judge_usd: "0",
          agent_after_usd: null,
          org_after_usd: null,
          affordable: false,
        }}
      />,
    );
    expect(screen.getByText(/no history on this model/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "reused from a recent run" })).toBeInTheDocument();
    expect(screen.queryByText("Eval judge")).not.toBeInTheDocument();
    expect(screen.queryByText(/Graded by/)).not.toBeInTheDocument();
    expect(screen.getAllByText("no cap")).toHaveLength(2);
    expect(screen.getByText(/more than a budget has left/)).toBeInTheDocument();
  });
});

describe("ComparisonCard", () => {
  it("does not claim confirmed changes for an invalid comparison", () => {
    const { container } = render(
      <ComparisonCard
        agentId="agent-1"
        comparison={comparison({ verdict: "invalid" })}
        tag={null}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("tables each family of criteria over the whole run, and none under a tag", () => {
    const move = {
      family: "price break",
      criteria: ["Points out 1,000"],
      cases: 28,
      baseline_passed: 3,
      candidate_passed: 28,
      fixed: 25,
      broken: 0,
      fixed_confirmed: 0,
      broken_confirmed: 0,
      p_value: 0,
      settled: true,
      better: true,
      worse: false,
    };
    const { rerender } = render(
      <ComparisonCard agentId="agent-1" comparison={comparison({ families: [move] })} tag={null} />,
    );

    const row = screen.getByText("price break").closest("tr")!;
    expect(row).toHaveTextContent("3 of 28");
    expect(row).toHaveTextContent("28 of 28");
    expect(row).toHaveTextContent("+25 fixed");
    rerender(
      <ComparisonCard
        agentId="agent-1"
        comparison={comparison({ families: [move] })}
        tag="refunds"
      />,
    );
    expect(screen.queryByText("price break")).toBeNull();
  });

  it("shows both sides, the changes with what confirmed means, and the efficiency axis", () => {
    render(<ComparisonCard agentId="agent-1" comparison={comparison()} tag={null} />);
    expect(screen.getByText("How the two compare")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /v7 · gpt-4.1 · dataset v3/ })).toHaveAttribute(
      "href",
      "/agents/agent-1/evals/run-1",
    );
    expect(screen.getByRole("link", { name: /Draft · gpt-4.1 · dataset v3 · not finished/ }));
    expect(screen.getByText("Compared with, an earlier run")).toBeInTheDocument();
    const confirmed = screen.getByText("Confirmed regressions");
    expect(confirmed.nextSibling).toHaveTextContent("1");
    expect(confirmed.parentElement).toHaveAttribute(
      "title",
      "Confirmed: the change held on every rerun.",
    );
    expect(screen.getByText("Unconfirmed fixes").parentElement).toHaveAttribute(
      "title",
      "Unconfirmed: on a rerun it came out one way, then the other.",
    );
    expect(screen.getByText("Cost per passed case: worse")).toBeInTheDocument();
    expect(screen.getByText(/4 cases compared, 0 answered on one side only/)).toBeInTheDocument();
  });

  it("names a baseline in the same run, and leaves out what it could not measure", () => {
    render(
      <ComparisonCard
        tag={null}
        agentId="agent-1"
        comparison={comparison({ paired: true, efficiency: null })}
      />,
    );
    expect(screen.getByText("Compared with, in the same run")).toBeInTheDocument();
    expect(screen.queryByText(/Cost per passed case/)).not.toBeInTheDocument();
  });

  it("renders nothing when there is nothing to compare with", () => {
    const { container } = render(
      <ComparisonCard
        tag={null}
        agentId="agent-1"
        comparison={comparison({ baseline: null, verdict: null })}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("names a proposed change by what it is", () => {
    render(
      <ComparisonCard
        tag={null}
        agentId="agent-1"
        comparison={comparison({
          candidate: { ...comparison().candidate, source: "explicit", version_number: null },
        })}
      />,
    );
    expect(screen.getByRole("link", { name: /Proposed changes · gpt-4.1/ })).toBeVisible();
  });
});

describe("ArmsTable", () => {
  it("puts every side next to the other and links a reused result to its run", () => {
    render(
      <ArmsTable
        agentId="agent-1"
        tag={null}
        live={false}
        baseline={{ ...comparison().candidate, run_id: "run-0", version_number: 6 }}
        baselineSummary={SUMMARY}
        arms={[
          arm(),
          arm({
            id: "arm-2",
            role: "baseline",
            version_number: 6,
            reused_from_arm_id: "arm-0",
            summary: { ...SUMMARY, avg_tokens: null, pass_rate: null },
          }),
        ]}
      />,
    );
    const candidate = within(screen.getByRole("row", { name: /v7 · gpt-4.1/ }));
    const baseline = within(screen.getByRole("row", { name: /v6 · gpt-4.1/ }));
    expect(candidate.getByText("120")).toBeInTheDocument();
    expect(candidate.getByText("0.5s / 1.5s")).toBeInTheDocument();
    expect(baseline.getByRole("link", { name: /result from the run of/ })).toHaveAttribute(
      "href",
      "/agents/agent-1/evals/run-0",
    );
    // No pass rate, no criteria, no cost per pass on a side with nothing decided.
    expect(baseline.getAllByText("—")).toHaveLength(3);
  });

  it("shows each side's criteria passed beside its pass rate", () => {
    const candidate = arm({ summary: { ...SUMMARY, pass_rate: 0.25, partial_credit: 0.875 } });
    render(
      <ArmsTable
        agentId="agent-1"
        tag={null}
        live={false}
        baseline={null}
        baselineSummary={null}
        arms={[candidate, arm({ id: "arm-2", role: "baseline", version_number: 6 })]}
      />,
    );

    expect(screen.getByRole("columnheader", { name: "Criteria passed" })).toBeInTheDocument();
    expect(screen.getByText("88%")).toBeInTheDocument();
  });

  it("says a reused result was reused when its run has not finished", () => {
    render(
      <ArmsTable
        agentId="agent-1"
        tag={null}
        live
        baseline={{ ...comparison().candidate, run_id: "run-0", finished_at: null }}
        baselineSummary={null}
        arms={[arm({ id: "arm-2", role: "baseline", reused_from_arm_id: "arm-0" })]}
      />,
    );
    expect(screen.getByRole("link", { name: "reused" })).toBeVisible();
    expect(screen.getByText("Pending")).toBeVisible();
    expect(screen.getByText("Run metrics")).toBeVisible();
  });

  it("shows the earlier run an older run was measured against beside it", () => {
    render(
      <ArmsTable
        agentId="agent-1"
        tag={null}
        live={false}
        baseline={{ ...comparison().candidate, run_id: "run-0", version_number: 6 }}
        baselineSummary={{ ...SUMMARY, pass_rate: 0.47 }}
        arms={[arm()]}
      />,
    );
    const earlier = within(screen.getByRole("row", { name: /v6 · gpt-4.1/ }));
    expect(earlier.getByText("47%")).toBeInTheDocument();
    expect(earlier.getByRole("link", { name: /result from the run of/ })).toHaveAttribute(
      "href",
      "/agents/agent-1/evals/run-0",
    );
  });
});

describe("VerdictChip", () => {
  it("says which way a run moved as a whole when the confirmed flips can tell", () => {
    const overall = (direction: "worse" | "better") =>
      worse({ outcome: { ...worse().outcome!, overall: direction, fixed_confirmed: 1 } });
    const { unmount } = render(<VerdictChip run={overall("worse")} />);
    expect(screen.getByText("Worse overall · 4 broke, 1 fixed")).toBeInTheDocument();
    unmount();
    render(<VerdictChip run={overall("better")} />);
    expect(screen.getByText("Better overall · 4 broke, 1 fixed")).toBeInTheDocument();
  });

  it("calls a run with a case left undecided inconclusive unless something broke", () => {
    const run = worse();
    const undecided = (verdict: "better" | "worse" | null) => ({
      ...run,
      outcome: { ...run.outcome!, verdict, regressions_confirmed: 0, candidate_undecided: 3 },
    });
    const { rerender } = render(<VerdictChip run={undecided("better")} />);
    expect(screen.getByText("Inconclusive")).toBeInTheDocument();
    expect(screen.queryByText(/Fixes/)).toBeNull();

    rerender(<VerdictChip run={undecided(null)} />);
    expect(screen.getByText("Inconclusive")).toBeInTheDocument();

    rerender(<VerdictChip run={undecided("worse")} />);
    expect(screen.queryByText("Inconclusive")).toBeNull();
  });
});

describe("CaseDetail", () => {
  it.each([
    ["external", "not executed (would have reached outside)"],
    ["needs_approval", "not executed (needs approval)"],
    ["writes", "not executed (would have written data)"],
    [null, "not executed (would have written data)"],
  ] as const)("names the actual %s reason a call was held", (reason, label) => {
    render(
      <CaseDetail
        arms={[arm()]}
        attempts={[
          attempt({
            calls: [{ tool: "lookup", args: { query: "kept" }, outcome: "blocked", reason }],
          }),
        ]}
        expectation={null}
        datasetId="ds-1"
        caseId="case-1"
      />,
    );
    expect(screen.getByText(label)).toBeVisible();
    if (reason === "external" || reason === "needs_approval")
      expect(screen.queryByText("not executed (would have written data)")).not.toBeInTheDocument();
    expect(screen.getByText('lookup({"query":"kept"})')).toBeVisible();
  });
  it("shows each arm's answers, calls and scorer reasons side by side", () => {
    render(
      <CaseDetail
        arms={[arm(), arm({ id: "arm-2", role: "baseline", version_number: 6 })]}
        attempts={[
          attempt({
            calls: [
              { tool: "send_email", args: { to: "a@b.c" }, outcome: "blocked", reason: "writes" },
              { tool: "lookup", args: {}, outcome: "executed", reason: null },
            ],
            score: {
              results: [
                {
                  scorer: "check",
                  name: "contains 30 days",
                  required: true,
                  status: "pass",
                  score: 1,
                  reason: "found",
                  reason_code: null,
                  judge_run_id: null,
                  knowledge: [],
                },
                {
                  scorer: "judge",
                  name: "Tone",
                  required: true,
                  status: "pass",
                  score: 1,
                  reason: "polite",
                  reason_code: null,
                  judge_run_id: null,
                  knowledge: [{ source: "returns.md", quote: "Returns close after 30 days." }],
                  rule: "A refusal names the policy",
                  unverified: true,
                },
              ],
            } as never,
          }),
          attempt({ id: "attempt-2", attempt: 1, outcome: false, answer: null, error: "boom" }),
          attempt({ id: "attempt-3", arm_id: "arm-2", outcome: null, agent_run_id: null }),
          attempt({
            id: "attempt-4",
            attempt: 2,
            outcome: null,
            score: caseScore({ passed: null, unscored_reason: "judge_run_failed" }),
          }),
          attempt({
            id: "attempt-5",
            attempt: 3,
            outcome: null,
            score: caseScore({ passed: null, unscored_reason: "judge_new_reason" }),
          }),
        ]}
        expectation={null}
        datasetId="ds-1"
        caseId="case-1"
      />,
    );
    expect(screen.getByText("v7 · gpt-4.1")).toBeInTheDocument();
    expect(screen.getByText("v6 · gpt-4.1")).toBeInTheDocument();
    expect(screen.getByText("not executed (would have written data)")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "See what the model saw" })[0]).toHaveAttribute(
      "href",
      "/runs?run=r1&view=input",
    );
    expect(screen.queryByText("What the case expects")).toBeNull();
    expect(screen.getByText('send_email({"to":"a@b.c"})')).toBeInTheDocument();
    expect(screen.getByText("contains 30 days")).toBeInTheDocument();
    expect(screen.getByText("Rerun 1")).toBeInTheDocument();
    expect(screen.getByText("boom")).toBeInTheDocument();
    expect(screen.getByText("undecided")).toHaveClass("bg-secondary");
    expect(screen.getAllByText("pass")[0]).toHaveClass("bg-success/12");
    expect(screen.getByText("not graded: The judge's run did not finish.")).toHaveClass(
      "whitespace-normal",
    );
    // The judge's rule, what it found in the knowledge base and an unverified top
    // grade read as they do in Review.
    expect(screen.getByText("Rule: A refusal names the policy")).toBeInTheDocument();
    expect(screen.getByText("Found in the knowledge base")).toBeInTheDocument();
    expect(screen.getByText("returns.md")).toBeInTheDocument();
    expect(screen.getByText("Returns close after 30 days.")).toBeInTheDocument();
    expect(
      screen.getByText(/Unverified: nothing quoted from the answer backs this grade/),
    ).toBeInTheDocument();
    // Not graded is not undecided: the judge failed, and says why.
    expect(screen.getByText("not graded: The judge's run did not finish.")).toBeInTheDocument();
    expect(screen.getByText("not graded: judge_new_reason")).toBeInTheDocument();
  });

  it("lists the calls a code-mode script made under the script", () => {
    render(
      <CaseDetail
        arms={[arm()]}
        attempts={[
          attempt({
            calls: [
              {
                tool: "run_code",
                args: { code: "await lookup()" },
                outcome: "executed",
                reason: null,
                script: true,
              },
              {
                tool: "lookup",
                args: { q: "returns" },
                outcome: "executed",
                reason: null,
                parent: "c1",
              },
              {
                tool: "web_fetch",
                args: { url: "u" },
                outcome: "blocked",
                reason: "external",
                parent: "c1",
              },
              { tool: "answer", args: {}, outcome: "executed", reason: null },
            ],
          }),
        ]}
        expectation={null}
        datasetId="ds-1"
        caseId="case-1"
      />,
    );

    const script = screen.getByText('run_code({"code":"await lookup()"})').closest("li")!;
    expect(within(script).getByText('lookup({"q":"returns"})')).toBeInTheDocument();
    expect(within(script).getByText('web_fetch({"url":"u"})')).toBeInTheDocument();
    expect(within(script).queryByText("answer({})")).toBeNull();
    expect(screen.getByText("answer({})")).toBeInTheDocument();
  });

  it("heads a skill check's answers with the agent and which skill each side read", () => {
    render(
      <CaseDetail
        arms={[
          arm({ version_number: 1, source: "explicit" }),
          arm({ id: "arm-2", role: "baseline", version_number: 1 }),
        ]}
        attempts={[attempt(), attempt({ id: "att-2", arm_id: "arm-2" })]}
        check={{
          kind: "skill",
          base_version: 1,
          on_draft: false,
          suggestions: 0,
          agent: "Online returns desk",
          current: { number: 3, fork_name: null },
        }}
        datasetId="ds-1"
        caseId="case-1"
        expectation={null}
      />,
    );

    expect(screen.getByText(/Online returns desk · proposed skill/)).toBeInTheDocument();
    expect(screen.getByText(/Online returns desk · current skill \(v3\)/)).toBeInTheDocument();
  });

  it("puts what the case expects above the answers, and the way to its dataset", () => {
    render(
      <CaseDetail
        arms={[arm()]}
        attempts={[attempt()]}
        datasetId="ds-1"
        caseId="case-1"
        expectation={{
          input: "How long do I have?",
          history: [],
          reference_answer: "30 days.",
          counter_example: "90 days.",
          expected_tool_calls: [{ tool: "lookup_policy", args: { topic: "returns" } }],
          order_mode: "in_order",
          checks: [{ type: "contains", value: "30 days" }],
          tags: [],
          note: null,
        }}
      />,
    );
    expect(screen.getByText("What the case expects")).toBeInTheDocument();
    expect(screen.getByText("30 days.")).toBeInTheDocument();
    expect(screen.getByText("90 days.")).toBeInTheDocument();
    expect(screen.getByText("Expected calls, In this order:")).toBeInTheDocument();
    expect(screen.getByText('lookup_policy({"topic":"returns"})')).toBeInTheDocument();
    expect(screen.getByText("Mentions “30 days” (any case)")).toHaveAttribute(
      "title",
      "contains 30 days",
    );
    expect(screen.getByRole("link", { name: "Open this case in its dataset" })).toHaveAttribute(
      "href",
      "/datasets/ds-1?tab=cases&case=case-1",
    );
  });

  it("leaves out what a case does not expect", () => {
    render(
      <CaseDetail
        arms={[arm()]}
        attempts={[attempt()]}
        datasetId="ds-1"
        caseId="case-1"
        expectation={{
          input: "Hi",
          history: [],
          reference_answer: null,
          counter_example: null,
          expected_tool_calls: [],
          order_mode: "any",
          checks: [],
          tags: [],
          note: null,
        }}
      />,
    );
    expect(screen.getByText("What the case expects")).toBeInTheDocument();
    expect(screen.queryByText(/Reference/)).toBeNull();
    expect(screen.queryByText(/Expected calls/)).toBeNull();
    expect(screen.queryByText("Checks:")).toBeNull();
  });
});

it("keeps scorers in the order the dataset configures them, folds evidence, and warns once per case", () => {
  const result = {
    scorer: "judge" as const,
    name: "Tone",
    required: true,
    status: "pass" as const,
    score: 1,
    reason: "Polite response",
    reason_code: null,
    unverified_quotes: [],
    rule: null,
    unverified: true,
    judge_said: null,
    judge_run_id: null,
    knowledge: [],
  };
  const score = caseScore({
    results: [
      result,
      { ...result, name: "Accuracy", status: "fail", score: 0.25, reason: "Wrong policy" },
    ],
  });
  render(
    <CaseDetail
      arms={[arm()]}
      attempts={[attempt({ score }), attempt({ id: "second", attempt: 1, score })]}
      expectation={null}
      datasetId="ds-1"
      caseId="case-1"
    />,
  );
  const summaries = document.querySelectorAll("details > summary");
  expect(summaries[0]).toHaveTextContent("Tone");
  expect(summaries[1]).toHaveTextContent("Accuracy");
  expect(summaries[1]).toHaveTextContent("25%");
  expect(document.querySelector("details")).not.toHaveAttribute("open");
  expect(screen.getAllByText(/Unverified: nothing quoted/)).toHaveLength(1);
});

it.each([
  { verdict: null, count: 1, label: "The agent's run failed on 1 case" },
  { verdict: "no_difference" as const, count: 2, label: "The agent's run failed on 2 cases" },
])(
  "shows a red crash chip before a neutral or undecided verdict: $count",
  ({ verdict, count, label }) => {
    render(
      <VerdictChip
        run={evalRun({
          outcome: {
            ...worse().outcome!,
            verdict,
            candidate_crashed: count,
            candidate_undecided: 1,
          },
        })}
      />,
    );
    expect(screen.getByText(label)).toHaveClass("bg-destructive/12");
    expect(screen.queryByText("First result")).not.toBeInTheDocument();
    expect(screen.queryByText("Inconclusive")).not.toBeInTheDocument();
  },
);

it("does not show numeric quality metrics when the entire execution failed", () => {
  const { container } = render(
    <ArmsTable
      agentId="agent-1"
      arms={[arm({ failed_alike: "Workspace unavailable" })]}
      tag={null}
      live={false}
      baseline={null}
      baselineSummary={null}
    />,
  );
  expect(container).toBeEmptyDOMElement();
});

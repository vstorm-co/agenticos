import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api-error";
import { stillApplies, type HousekeepingFinding } from "@/lib/housekeeping-api";
import { evalSuite, suiteResult, suiteSummary } from "@/test-utils/eval-suites";
import type { EvalSuite, EvalSuiteResult } from "@/types/eval-suites";
import { Perm, type Permission } from "@/types/permissions";
import { EvalSuitesCard } from "./eval-suites-card";
import { formFor, inputFor } from "./suite-form-dialog";

interface Mutation {
  data?: unknown;
  error: unknown;
  isPending: boolean;
  mutate: ReturnType<typeof vi.fn>;
  mutateAsync: ReturnType<typeof vi.fn>;
}

function mutation(overrides: Partial<Mutation> = {}): Mutation {
  return {
    data: undefined,
    error: null,
    isPending: false,
    mutate: vi.fn(),
    mutateAsync: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
}

const hooks = vi.hoisted(() => ({
  suites: [] as unknown[],
  isPending: false,
  error: null as unknown,
  refetch: (() => undefined) as () => unknown,
  create: undefined as unknown,
  update: undefined as unknown,
  setActive: undefined as unknown,
  runNow: undefined as unknown,
  remove: undefined as unknown,
  movePin: undefined as unknown,
  estimate: undefined as unknown,
  runOnChange: undefined as unknown,
  reviewPause: undefined as unknown,
  findings: [] as HousekeepingFinding[],
  results: [] as unknown[],
  resultsLoading: false,
  resultsError: null as unknown,
  total: 0,
}));
vi.mock("@/hooks/use-eval-suites", () => ({
  useEvalSuites: () => ({
    suites: hooks.suites,
    isPending: hooks.isPending,
    error: hooks.error,
    refetch: hooks.refetch,
    create: hooks.create,
    update: hooks.update,
    setActive: hooks.setActive,
    runNow: hooks.runNow,
    remove: hooks.remove,
    movePin: hooks.movePin,
    estimate: hooks.estimate,
  }),
  useSuiteReview: () => ({ runOnChange: hooks.runOnChange, pause: hooks.reviewPause }),
  useEvalSuiteResults: () => ({
    results: hooks.results,
    total: hooks.total,
    isLoading: hooks.resultsLoading,
    error: hooks.resultsError,
  }),
}));
vi.mock("@/hooks/use-housekeeping-findings", () => ({
  useRowFindings:
    (types: readonly string[]) => (type: string, row: { id: string; is_active: boolean }) => {
      const finding = hooks.findings.find(
        (item) =>
          types.includes(type) && item.resource_type === type && item.resource_id === row.id,
      );
      return finding && stillApplies(finding, { active: row.is_active, archived: false })
        ? finding
        : undefined;
    },
  useHousekeepingDecisions: () => ({ keep: {}, revoke: {}, snooze: {} }),
}));
vi.mock("@/components/housekeeping/usage-card", () => ({
  UsageCard: ({
    resourceId,
    review,
  }: {
    resourceId: string;
    review?: { finding: { reason_key: string }; actions: { label: string }[] };
  }) => (
    <p>
      Usage of {resourceId}
      {review && ` reviewing ${review.finding.reason_key}: ${review.actions.map((a) => a.label)}`}
    </p>
  ),
}));
vi.mock("@/hooks/use-eval-runs", () => ({
  useEveryDataset: () => ({
    datasets: [
      { id: "dataset-1", name: "refunds", case_count: 4 },
      { id: "dataset-2", name: "empty", case_count: 0 },
    ],
  }),
}));
vi.mock("@/hooks/use-agent-environments", () => ({
  useAgentEnvironments: () => ({ environments: [{ id: "env-1", name: "staging", version: 7 }] }),
}));
const access = vi.hoisted(() => ({ allowed: new Set<string>(), org: "org-1" as string | null }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (permission: Permission) => access.allowed.has(permission) }),
}));
vi.mock("@/stores/org-store", () => ({
  useOrgStore: (select: (state: { activeOrgId: string | null }) => unknown) =>
    select({ activeOrgId: access.org }),
}));

const ESTIMATE = {
  cases: 4,
  arms: [],
  judge_usd: "0",
  judge_model_profile_id: null,
  total_usd: "0.20",
  rerun_ceiling_usd: "0.10",
  expected_usd: "0.25",
  agent_remaining_usd: null,
  org_remaining_usd: null,
  agent_after_usd: null,
  org_after_usd: null,
  affordable: true,
};

beforeEach(() => {
  hooks.suites = [];
  hooks.isPending = false;
  hooks.error = null;
  hooks.refetch = vi.fn();
  hooks.create = mutation();
  hooks.update = mutation();
  hooks.setActive = mutation();
  hooks.runNow = mutation();
  hooks.remove = mutation();
  hooks.movePin = mutation();
  hooks.estimate = mutation();
  hooks.runOnChange = mutation();
  hooks.reviewPause = mutation();
  hooks.findings = [];
  hooks.results = [];
  hooks.resultsLoading = false;
  hooks.resultsError = null;
  hooks.total = 0;
  access.allowed = new Set();
  access.org = "org-1";
});

function card(suites: EvalSuite[], canManage = true) {
  hooks.suites = suites;
  return render(<EvalSuitesCard agentId="agent-1" canManage={canManage} />);
}

describe("EvalSuitesCard", () => {
  it("says in one line that there is none, and offers one to whoever may", async () => {
    card([]);
    expect(screen.getByText(/^No suites yet/)).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "New suite" })).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "New suite" }));
    expect(screen.getByRole("dialog", { name: "New suite" })).toBeInTheDocument();
  });

  it("offers no suite to whoever may not save one", () => {
    card([], false);
    expect(screen.getByText(/^No suites yet/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New suite" })).toBeNull();
  });

  it("offers nothing to change to whoever may not", () => {
    card([evalSuite()], false);
    expect(screen.queryByRole("button", { name: "New suite" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Run now" })).toBeNull();
  });

  it("holds a skeleton until the suites are read, and says when they could not be", async () => {
    hooks.isPending = true;
    const { rerender } = card([]);
    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.queryByText(/^No suites yet/)).toBeNull();

    hooks.isPending = false;
    hooks.error = new Error("boom");
    rerender(<EvalSuitesCard agentId="agent-1" canManage />);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(hooks.refetch).toHaveBeenCalled();
  });

  it("shows each suite's dataset, when it runs and how it last came out", () => {
    card([
      evalSuite(),
      evalSuite({
        id: "suite-2",
        name: "On publish",
        dataset_name: null,
        environment_name: "staging · serves v7",
        schedule: null,
        on_publish: false,
        is_active: false,
        paused_reason: "owner_inactive",
        last_result: suiteResult({ status: "skipped", reason: "budget" }),
      }),
      evalSuite({
        id: "suite-3",
        name: "Weekly",
        dataset_name: "faq",
        on_dependency_change: true,
        is_active: false,
        last_result: null,
        open_result: suiteResult({ status: "running", settled_at: null }),
      }),
    ]);
    expect(screen.getByText("refunds · current published version")).toBeInTheDocument();
    expect(screen.getByText("Daily at 06:00 (Europe/Warsaw) · On publish")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Daily at 06:00 (Europe/Warsaw) · On publish · When a skill, knowledge base or context file changes",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Passed · 100%")).toBeInTheDocument();
    expect(screen.getByText("a dataset you cannot see · staging · serves v7")).toBeInTheDocument();
    expect(screen.getByText("Only when run by hand")).toBeInTheDocument();
    expect(screen.getByText("Did not run")).toBeInTheDocument();
    expect(screen.getByText("Paused: its owner left")).toBeInTheDocument();
    expect(screen.getByText("Paused")).toBeInTheDocument();
    expect(screen.getByText("Running")).toBeInTheDocument();
    expect(screen.getByText(/^Next /)).toBeInTheDocument();
  });

  it("shows what each suite's results must meet", () => {
    card([
      evalSuite({
        threshold: {
          min_pass_rate: 0.7,
          max_confirmed_regressions: 0,
          max_cost_per_pass_rise: null,
          max_p95_rise: null,
        },
      }),
      evalSuite({ id: "suite-2", name: "Lenient" }),
    ]);
    expect(screen.getByText("≥70% · 0 regressions")).toHaveAttribute("title", "Threshold");
    expect(screen.getByText("0 regressions")).toBeInTheDocument();
  });

  it("runs, pauses, resumes and deletes a suite from its row", async () => {
    const runNow = mutation({
      mutate: vi.fn((_id: string, options?: { onSuccess?: () => void }) => options?.onSuccess?.()),
    });
    hooks.runNow = runNow;
    card([evalSuite(), evalSuite({ id: "suite-2", name: "Paused", is_active: false })]);
    const [first, second] = screen.getAllByRole("button", { name: "Run now" });

    await userEvent.click(first!);
    expect(runNow.mutate).toHaveBeenCalledWith("suite-1", expect.anything());
    expect(
      screen.getByText("No results yet. A result appears when the suite next runs."),
    ).toBeInTheDocument();
    expect(second).toBeDisabled();

    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getAllByRole("button", { name: "Pause" })[0]!);
    expect((hooks.setActive as Mutation).mutate).toHaveBeenCalledWith({
      suiteId: "suite-1",
      isActive: false,
    });
    await userEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect((hooks.setActive as Mutation).mutate).toHaveBeenCalledWith({
      suiteId: "suite-2",
      isActive: true,
    });

    await userEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]!);
    const confirm = screen.getByRole("dialog", { name: "Delete this suite?" });
    await userEvent.click(within(confirm).getByRole("button", { name: "Delete" }));
    expect((hooks.remove as Mutation).mutate).toHaveBeenCalledWith("suite-1");
  });
});

describe("a suite housekeeping suggests running on change only", () => {
  const scheduled = { cron: "0 6 * * *", timezone: "UTC" };
  const suggestion: HousekeepingFinding = {
    id: "finding-1",
    resource_type: "eval_suite",
    resource_id: "suite-1",
    resource_name: "Nightly",
    rule: "eval_schedule_unchanged",
    reason_key: "schedule_unchanged",
    params: { runs: 30, changed: 2, unchanged: 28, days: 30, agent_id: "agent-1" },
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-10T00:00:00Z",
    snoozed_until: null,
  };

  it("says why on its row and runs it on change only, or pauses it", async () => {
    hooks.findings = [suggestion];
    card([evalSuite({ schedule: scheduled })]);

    expect(screen.getByText("Ran 30 times, 2 after a change")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Run on change only" }));
    expect((hooks.runOnChange as Mutation).mutate).toHaveBeenCalledWith({
      agentId: "agent-1",
      suiteId: "suite-1",
    });

    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Pause" }));
    expect((hooks.reviewPause as Mutation).mutate).toHaveBeenCalledWith({
      agentId: "agent-1",
      suiteId: "suite-1",
    });
  });

  it("puts the chip by the suite's name and Review first among its actions", () => {
    hooks.findings = [suggestion];
    card([evalSuite({ schedule: scheduled })]);

    const chip = screen.getByText("Ran 30 times, 2 after a change");
    expect(chip.closest("button")).toHaveAccessibleName(/Results of/);
    const actions = screen.getByRole("button", { name: "Run now" }).parentElement!;
    expect(within(actions).getAllByRole("button")[0]).toHaveAccessibleName("Review");
  });

  it("drops the suggestion once the suite is off its schedule or paused", () => {
    hooks.findings = [suggestion, { ...suggestion, id: "finding-2", resource_id: "suite-2" }];
    card([
      evalSuite({ schedule: null }),
      evalSuite({ id: "suite-2", name: "Paused", is_active: false, schedule: scheduled }),
    ]);

    expect(screen.queryByText("Ran 30 times, 2 after a change")).toBeNull();
  });

  it("shows no suggestion to whoever may not change the suite", () => {
    hooks.findings = [suggestion];
    card([evalSuite({ schedule: scheduled })], false);

    expect(screen.queryByText("Ran 30 times, 2 after a change")).toBeNull();
  });

  it("shows the suite's usage in its results to whoever may change it", async () => {
    card([evalSuite()]);
    await userEvent.click(screen.getByRole("button", { name: "Results of Nightly" }));
    expect(screen.getByText("Usage of suite-1")).toBeInTheDocument();
  });

  it("carries the suite's suggestion and Review menu into its results", async () => {
    hooks.findings = [suggestion];
    card([evalSuite({ schedule: scheduled })]);
    await userEvent.click(screen.getByRole("button", { name: "Results of Nightly" }));
    expect(
      screen.getByText("Usage of suite-1 reviewing schedule_unchanged: Run on change only,Pause"),
    ).toBeInTheDocument();
  });

  it("shows no usage in its results to whoever may not change it", async () => {
    card([evalSuite()], false);
    await userEvent.click(screen.getByRole("button", { name: "Results of Nightly" }));
    expect(screen.queryByText("Usage of suite-1")).toBeNull();
  });
});

describe("SuiteResultsSheet", () => {
  async function open(results: EvalSuiteResult[], suite: EvalSuite = evalSuite()) {
    hooks.results = results;
    hooks.total = results.length;
    card([suite]);
    await userEvent.click(screen.getByRole("button", { name: "Results of Nightly" }));
  }

  it("says what a guard is pinned to and moves it on for whoever may override", async () => {
    access.allowed = new Set([Perm.promotionsOverride]);
    await open(
      [],
      evalSuite({
        pin: { dataset_version: 7, latest_dataset_version: 9, scoring_current: false },
      }),
    );

    expect(screen.getAllByText("Pinned to v7").length).toBeGreaterThan(0);
    const sheet = screen.getByRole("dialog");
    expect(
      within(sheet).getByText("Pinned to dataset v7. The dataset is now at v9."),
    ).toBeInTheDocument();
    expect(within(sheet).getByText("Its grading has changed since.")).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "Move the pin to v9" }));
    expect((hooks.movePin as Mutation).mutate).toHaveBeenCalledWith("suite-1");
  });

  it("offers an audited pin move when only the judge publication changed", async () => {
    access.allowed = new Set([Perm.promotionsOverride]);
    await open(
      [],
      evalSuite({
        pin: {
          dataset_version: 7,
          latest_dataset_version: 7,
          scoring_current: true,
          judge_current: false,
        },
      }),
    );
    const sheet = screen.getByRole("dialog");
    expect(within(sheet).getByText(/The judge has a newer publication/)).toBeVisible();
    await userEvent.click(within(sheet).getByRole("button", { name: "Move the pin to v7" }));
    expect((hooks.movePin as Mutation).mutate).toHaveBeenCalledWith("suite-1");
  });

  it("shows a pin it may not move as disabled, saying why", async () => {
    await open(
      [],
      evalSuite({ pin: { dataset_version: 7, latest_dataset_version: 9, scoring_current: true } }),
    );

    const sheet = screen.getByRole("dialog");
    expect(within(sheet).getByRole("button", { name: "Move the pin to v9" })).toBeDisabled();
    expect(
      within(sheet).getByText("Moving the pin needs permission to override promotions."),
    ).toBeInTheDocument();
  });

  it("says only which version a guard is pinned to when the reader cannot see its dataset", async () => {
    access.allowed = new Set([Perm.promotionsOverride]);
    await open(
      [],
      evalSuite({
        pin: { dataset_version: 7, latest_dataset_version: null, scoring_current: null },
      }),
    );

    const sheet = screen.getByRole("dialog");
    expect(within(sheet).getByText("Pinned to dataset v7.")).toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: /Move the pin/ })).toBeNull();
  });

  it("says a guard is not pinned yet and pins it for whoever may override", async () => {
    access.allowed = new Set([Perm.promotionsOverride]);
    await open(
      [],
      evalSuite({
        pin: { dataset_version: null, latest_dataset_version: 2, scoring_current: null },
      }),
    );

    expect(screen.getAllByText("Not pinned").length).toBeGreaterThan(0);
    const sheet = screen.getByRole("dialog");
    expect(
      within(sheet).getByText(
        "Not pinned to a dataset version yet, so it holds every promotion back until it is pinned.",
      ),
    ).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "Move the pin to v2" }));
    expect((hooks.movePin as Mutation).mutate).toHaveBeenCalledWith("suite-1");
  });

  it("offers no pin while a guard's dataset has no version to pin it to", async () => {
    access.allowed = new Set([Perm.promotionsOverride]);
    await open(
      [],
      evalSuite({
        pin: { dataset_version: null, latest_dataset_version: 0, scoring_current: null },
      }),
    );

    expect(
      within(screen.getByRole("dialog")).queryByRole("button", { name: /Move the pin/ }),
    ).toBeNull();
  });

  it("offers no move when the guard checks the dataset as it is", async () => {
    access.allowed = new Set([Perm.promotionsOverride]);
    await open(
      [],
      evalSuite({ pin: { dataset_version: 9, latest_dataset_version: 9, scoring_current: true } }),
    );

    const sheet = screen.getByRole("dialog");
    expect(within(sheet).getByText("Guards on dataset v9, as it is now.")).toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: /Move the pin/ })).toBeNull();
  });

  it("lists each result: how it came out, why, which cases broke, and its run", async () => {
    access.allowed = new Set([Perm.orgSettings]);
    await open([
      suiteResult({
        id: "r1",
        status: "failed",
        summary: suiteSummary({
          pass_rate: 0.5,
          regressions_confirmed: 1,
          reasons: [{ code: "regressions", value: 1, limit: 0, detail: null }],
          failing_cases: [
            { case_id: "c1", input: "Can I return it?", kind: "regression" },
            { case_id: "c2", input: "Where is it?", kind: "failed" },
            { case_id: "c3", input: "Who decides?", kind: "ungraded" },
            { case_id: "c4", input: "Is it late?", kind: "incomplete" },
          ],
        }),
      }),
      suiteResult({
        id: "r2",
        status: "skipped",
        reason: "ai_assistance_off",
        eval_run_id: null,
        summary: null,
        trigger: "publish",
      }),
      suiteResult({ id: "r3", status: "error", reason: null, summary: null, settled_at: null }),
      suiteResult({ id: "r4", status: "running", summary: null, version_number: null }),
      suiteResult({ id: "r5", status: "inconclusive", summary: null }),
      suiteResult({ id: "r6", status: "inconclusive", reason: "cancelled", summary: null }),
    ]);

    const sheet = screen.getByRole("dialog");
    expect(within(sheet).getByText("Failed")).toBeInTheDocument();
    expect(
      within(sheet).getByText("1 case breaks reproducibly; the suite allows 0."),
    ).toBeInTheDocument();
    expect(within(sheet).getByText("Breaks reproducibly: Can I return it?")).toBeInTheDocument();
    expect(within(sheet).getByText("Failed: Where is it?")).toBeInTheDocument();
    expect(within(sheet).getByText("Not graded: Who decides?")).toBeInTheDocument();
    expect(within(sheet).getByText("Could not be decided: Is it late?")).toBeInTheDocument();
    expect(
      within(sheet).getByText(/Pass rate 50% over 4 cases · 1 confirmed regression/),
    ).toBeInTheDocument();
    expect(
      within(sheet).getByText("Only the judge could grade these cases, and AI assistance is off."),
    ).toBeInTheDocument();
    expect(within(sheet).getByText("Its eval run was stopped.")).toBeInTheDocument();
    expect(within(sheet).getByRole("link", { name: "Turn on AI assistance" })).toHaveAttribute(
      "href",
      "/orgs/org-1/members",
    );
    expect(within(sheet).getAllByRole("link", { name: /Open run/ })[0]).toHaveAttribute(
      "href",
      "/agents/agent-1/evals/run-1",
    );

    expect(within(sheet).getAllByText(/ · v3 · /).length).toBeGreaterThan(0);
    expect(within(sheet).queryByText(/v0/)).toBeNull();

    await userEvent.click(within(sheet).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("waits, says when the results could not be read, and when there are none", async () => {
    hooks.resultsLoading = true;
    await open([]);
    expect(screen.queryByText(/No results yet/)).toBeNull();
    await userEvent.keyboard("{Escape}");

    hooks.resultsLoading = false;
    hooks.resultsError = new Error("boom");
    await userEvent.click(screen.getByRole("button", { name: "Results of Nightly" }));
    expect(screen.getByText("The results could not be read.")).toBeInTheDocument();
  });

  it("shows a baseline-only result and explains why it cannot promote", async () => {
    await open([suiteResult({ status: "baseline_set" })]);
    expect(screen.getByText("Baseline set")).toBeVisible();
    expect(screen.getByText(/it does not pass or promote a version/)).toBeVisible();
  });
});

describe("SuiteFormDialog", () => {
  async function openNew() {
    card([]);
    await userEvent.click(screen.getByRole("button", { name: "New suite" }));
    return screen.getByRole("dialog", { name: "New suite" });
  }

  it("prices the suite once a dataset is chosen, and saves it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    hooks.estimate = mutation({
      data: {
        run: { ...ESTIMATE, ungraded_cases: 2 },
        paired_run: ESTIMATE,
        fires_per_month: 30,
        monthly_usd: "9.00",
      },
    });
    const dialog = await openNew();
    expect(within(dialog).getByRole("button", { name: "Create suite" })).toBeDisabled();

    await userEvent.type(within(dialog).getByLabelText("Name"), "Nightly");
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Dataset" }));
    await userEvent.click(screen.getByRole("option", { name: "refunds · 4 cases" }));
    await userEvent.click(within(dialog).getByLabelText("On a schedule"));
    await act(() => vi.advanceTimersByTimeAsync(500));

    expect((hooks.estimate as Mutation).mutate).toHaveBeenCalledWith({
      dataset_id: "dataset-1",
      environment_id: null,
      schedule: { cron: "0 6 * * *", timezone: expect.any(String) },
    });
    expect(within(dialog).getByText("One run: about $0.30 for 4 cases.")).toBeInTheDocument();
    expect(within(dialog).getByText(/previous version runs beside it/)).toBeInTheDocument();
    expect(
      within(dialog).getByText(
        "2 cases have nothing to grade them. The result will be inconclusive.",
      ),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText("The schedule: 30 runs in 30 days, about $9.00."),
    ).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "Create suite" }));
    expect((hooks.create as Mutation).mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ name: "Nightly", dataset_id: "dataset-1", on_publish: true }),
    );
    vi.useRealTimers();
  });

  it("offers a weekday, a custom cron and the folded efficiency settings", async () => {
    const dialog = await openNew();
    await userEvent.click(within(dialog).getByLabelText("On a schedule"));
    await userEvent.clear(within(dialog).getByLabelText("At"));
    await userEvent.type(within(dialog).getByLabelText("At"), "07:30");
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Repeats" }));
    await userEvent.click(screen.getByRole("option", { name: "Once a week" }));
    await userEvent.click(within(dialog).getByRole("combobox", { name: "On" }));
    await userEvent.click(screen.getByRole("option", { name: "Wed" }));
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Repeats" }));
    await userEvent.click(screen.getByRole("option", { name: "Custom (cron)" }));
    await userEvent.clear(within(dialog).getByLabelText("Cron expression"));
    await userEvent.type(within(dialog).getByLabelText("Cron expression"), "0 7 1 * *");
    await userEvent.clear(within(dialog).getByLabelText("Time zone"));
    await userEvent.type(within(dialog).getByLabelText("Time zone"), "UTC");
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Environment" }));
    await userEvent.click(screen.getByRole("option", { name: "staging · serves v7" }));
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Environment" }));
    await userEvent.click(screen.getByRole("option", { name: "Every new version" }));
    for (const label of [
      "On every publish",
      "On promotion",
      "When a skill, knowledge base or context file changes",
    ]) {
      await userEvent.click(within(dialog).getByLabelText(label));
    }
    await userEvent.clear(within(dialog).getByLabelText("Confirmed regressions allowed"));
    await userEvent.type(within(dialog).getByLabelText("Confirmed regressions allowed"), "1");
    await userEvent.type(within(dialog).getByLabelText("Minimum pass rate (%)"), "80");
    await userEvent.click(within(dialog).getByRole("button", { name: "Efficiency and spend" }));
    await userEvent.type(
      within(dialog).getByLabelText("Cost per passed case may rise by (%)"),
      "20",
    );
    await userEvent.type(within(dialog).getByLabelText("p95 latency may rise by (%)"), "50");
    await userEvent.type(
      within(dialog).getByLabelText("Skip a run whose full estimate is above (USD)"),
      "2",
    );
    await userEvent.type(within(dialog).getByLabelText("Note"), "Checked weekly");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Weekly");
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Dataset" }));
    await userEvent.click(screen.getByRole("option", { name: "refunds · 4 cases" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Create suite" }));

    expect((hooks.create as Mutation).mutateAsync).toHaveBeenCalledWith({
      name: "Weekly",
      description: "Checked weekly",
      dataset_id: "dataset-1",
      environment_id: null,
      threshold: {
        min_pass_rate: 0.8,
        max_confirmed_regressions: 1,
        max_cost_per_pass_rise: 0.2,
        max_p95_rise: 0.5,
      },
      on_publish: false,
      on_promotion: true,
      on_dependency_change: true,
      schedule: { cron: "0 7 1 * *", timezone: "UTC" },
      max_run_usd: "2",
      monetary_inputs: { max_run_usd: { amount: "2", currency: "USD" } },
    });
  });

  it("edits a suite as it is, saves it, and shows a refusal with where to fix it", async () => {
    access.allowed = new Set([Perm.orgSettings]);
    hooks.update = mutation({
      error: new ApiError(400, "off", {
        error: { code: "BAD_REQUEST", message: "off", details: { reason: "ai_assistance_off" } },
      }),
    });
    card([evalSuite({ schedule: { cron: "0 6 * * 2", timezone: "UTC" } })]);
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const dialog = screen.getByRole("dialog", { name: "Edit suite" });

    expect(within(dialog).getByLabelText("Name")).toHaveValue("Nightly");
    expect(within(dialog).getByRole("link", { name: "Turn on AI assistance" })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect((hooks.update as Mutation).mutateAsync).toHaveBeenCalledWith({
      suiteId: "suite-1",
      input: expect.objectContaining({ schedule: { cron: "0 6 * * 2", timezone: "UTC" } }),
    });

    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog", { name: "Edit suite" })).toBeNull();
  });

  it("keeps the dialog open when saving is refused", async () => {
    hooks.create = mutation({ mutateAsync: vi.fn().mockRejectedValue(new Error("taken")) });
    const dialog = await openNew();
    await userEvent.type(within(dialog).getByLabelText("Name"), "Nightly");
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Dataset" }));
    await userEvent.click(screen.getByRole("option", { name: "refunds · 4 cases" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Create suite" }));

    expect(screen.getByRole("dialog", { name: "New suite" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog", { name: "New suite" })).toBeNull();
  });
});

describe("formFor and inputFor", () => {
  it("round-trip a suite's settings", () => {
    const suite = evalSuite({
      description: "Nightly",
      threshold: {
        min_pass_rate: 0.8,
        max_confirmed_regressions: 2,
        max_cost_per_pass_rise: 0.25,
        max_p95_rise: 1,
      },
      max_run_usd: "1.50",
    });
    expect(inputFor(formFor(suite))).toEqual({
      name: "Nightly",
      description: "Nightly",
      dataset_id: "dataset-1",
      environment_id: null,
      threshold: suite.threshold,
      on_publish: true,
      on_promotion: false,
      on_dependency_change: false,
      schedule: { cron: "0 6 * * *", timezone: "Europe/Warsaw" },
      max_run_usd: "1.50",
    });
  });

  it("start a new suite on publish, unscheduled, in the reader's zone", () => {
    const form = formFor(undefined);
    expect(form).toMatchObject({ onPublish: true, scheduled: false, maxRegressions: "0" });
    expect(form.timezone).not.toBe("");
    expect(inputFor({ ...form, maxRegressions: "" }).threshold.max_confirmed_regressions).toBe(0);
  });
});

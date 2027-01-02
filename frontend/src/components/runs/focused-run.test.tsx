import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { FocusedRun } from "./focused-run";
import { ApiError } from "@/lib/api-client";
import type { AgentRun } from "@/types/runs";

/**
 * Stepping through a conversation, and the two things that make it readable.
 *
 * **What is on screen is the answer being held.** Each run is a query key of its
 * own, so the detail view keeps the previous row while the next is in flight
 * rather than dropping to a skeleton on every arrow press. That has one
 * consequence worth a test each: nothing may *navigate* from a held row - its
 * neighbours are its own, so an arrow pressed twice quickly would walk back to
 * where it started - and a failure for the run in the URL must not be drawn as
 * the run that is still on screen.
 *
 * The arrow keys do what the arrow buttons do, because reading a bad afternoon
 * is a sequence of runs and reaching for the mouse between each of them is the
 * friction this view exists to remove.
 */

const card = vi.hoisted(() => ({ data: undefined as object | undefined }));
vi.mock("@/hooks/use-agent-card", () => ({ useAgentCard: () => card }));

const useRunMock = vi.fn();
const prefetched = vi.fn();
const refetch = vi.fn();
const useResumeRunMock = vi.fn();
vi.mock("@/hooks", () => ({
  useRun: (runId: string) => useRunMock(runId),
  useDelegatedRuns: () => ({ runs: [], total: 0, isLoading: false }),
  usePermissions: () => ({ can: () => true, isLoading: false }),
  usePrefetchRuns: (ids: unknown[]) => prefetched(ids),
  useResumeRun: (options?: unknown) => useResumeRunMock(options),
}));
vi.mock("@/components/runs/run-timeline", () => ({
  RunTimeline: ({ runId }: { runId: string }) => <div data-testid="timeline">{runId}</div>,
}));
// The second tab reads the manifest, which is `run-manifest-panel`'s subject
// rather than this file's - and a tab that renders is a tab whose queries run,
// which the arrow-key tests reach by moving focus along the strip.
vi.mock("@/components/runs/run-manifest", () => ({
  RunManifest: () => <div data-testid="manifest" />,
}));
vi.mock("@/components/runs/run-waits-for", () => ({
  RunWaitsFor: ({ runId }: { runId: string }) => <div data-testid="waits-for">{runId}</div>,
}));
vi.mock("@/stores", () => ({ useAuthStore: () => null }));
const datasets = vi.hoisted(() => ({ runnable: false }));
vi.mock("@/hooks/use-eval-runs", () => ({
  useRunsADataset: () => datasets.runnable,
}));

function run(overrides: Partial<AgentRun> = {}): AgentRun {
  return {
    id: "run-2",
    agent_id: "agent-1",
    agent_version_id: null,
    user_id: null,
    surface: "web",
    surface_name: overrides.surface ?? "web",
    status: "completed",
    model_label: "claude-sonnet-4-5",
    provider: "anthropic",
    input_tokens: 1200,
    output_tokens: 340,
    cost_usd: "0.0182",
    cost_is_partial: false,
    logfire_trace_id: null,
    prev_run_id: "run-1",
    next_run_id: "run-3",
    error: null,
    down_rated: false,
    conversation_id: "conv-1",
    started_at: "2026-08-14T09:00:00Z",
    ended_at: "2026-08-14T09:00:04Z",
    parent_run_id: null,
    subagent_task_id: null,
    modality: "text",
    voice_chain: null,
    ...overrides,
  };
}

function serve(answer: { run?: AgentRun; isLoading?: boolean; error?: unknown }) {
  useRunMock.mockReturnValue({
    run: answer.run,
    isLoading: answer.isLoading ?? false,
    error: answer.error ?? null,
    refetch,
  });
}

function renderRun(runId = "run-2", onFocusRun = vi.fn()) {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <FocusedRun runId={runId} onFocusRun={onFocusRun} />
    </NextIntlClientProvider>,
  );
  return onFocusRun;
}

beforeEach(() => {
  useRunMock.mockReset();
  card.data = undefined;
  prefetched.mockReset();
  datasets.runnable = false;
  useResumeRunMock.mockReset();
  useResumeRunMock.mockReturnValue({ mutate: vi.fn(), isPending: false });
});

describe("the agent of an open run", () => {
  it("is drawn in the colour chosen for it", () => {
    card.data = { name: "Support", slug: "support", has_avatar: false, avatar_color: 4 };
    serve({ run: run() });
    renderRun();

    expect(document.querySelector('[data-agent-avatar="agent-1"] g.mo-root path')).toHaveStyle({
      fill: "var(--avatar-4)",
    });
  });
});

describe("stepping to a neighbour", () => {
  it("tells the resume a run outside any chat does not continue in one", () => {
    serve({ run: run() });
    renderRun();
    expect(useResumeRunMock).toHaveBeenCalledWith({ continuesInChat: false });
  });

  it("passes whether the run continues in its chat to the resume", () => {
    serve({ run: run({ continues_in_chat: true }) });
    renderRun();
    expect(useResumeRunMock).toHaveBeenCalledWith({ continuesInChat: true });
  });

  it("says when the run repaired malformed tool arguments, and only then (#2105)", () => {
    serve({ run: run({ tool_args_repaired: 2 }) });
    renderRun();
    expect(
      screen.getByText("Repaired 2 tool calls' malformed arguments instead of retrying them"),
    ).toBeInTheDocument();
  });

  it("names the skills the run used, each at its version and linked to the skill", () => {
    serve({
      run: run({
        skills_used: [
          { skill_id: "k1", name: "returns", version: 2, fork: null, loaded: true },
          { skill_id: "k2", name: "prints", version: 1, fork: "Shop", loaded: true },
          { skill_id: "k3", name: "legacy", version: null, fork: null, loaded: false },
        ],
      }),
    });
    renderRun();

    expect(screen.getByText("Skills used:")).toBeVisible();
    expect(screen.getByRole("link", { name: "returns · v2" })).toHaveAttribute(
      "href",
      "/skills/k1",
    );
    expect(screen.getByRole("link", { name: "prints · Shop v1" })).toBeVisible();
    expect(screen.getByRole("link", { name: "legacy" })).toBeVisible();
  });

  it("lists what came of the run, reported after it ended (#3959)", () => {
    serve({
      run: run({
        outcomes: [
          {
            id: "o1",
            run_id: "run-2",
            agent_id: "a1",
            label: "deal_lost",
            verdict: "bad",
            value: null,
            note: "Too expensive",
            source: "api",
            reported_by_user_id: null,
            observed_at: "2026-12-09T10:00:00Z",
            created_at: "2026-12-09T10:00:00Z",
          },
        ],
      }),
    });
    renderRun();

    const outcomes = screen.getByRole("region", { name: "Outcomes" });
    expect(outcomes).toHaveTextContent("deal_lost");
    expect(outcomes).toHaveTextContent("bad");
    expect(outcomes).toHaveTextContent("Too expensive");
  });

  it("shows no outcomes for a run nobody reported on", () => {
    serve({ run: run() });
    renderRun();

    expect(screen.queryByRole("region", { name: "Outcomes" })).toBeNull();
  });

  it("says nothing about repairs for a run that needed none", () => {
    serve({ run: run() });
    renderRun();
    expect(screen.queryByText(/malformed arguments/)).toBeNull();
  });

  it("says why an answer was not delivered (#2076)", () => {
    serve({ run: run({ undelivered_reason: "window_no_template" }) });
    renderRun();
    expect(
      screen.getByText(
        "Not delivered: outside WhatsApp's 24-hour window and no late-answer template is set.",
      ),
    ).toBeInTheDocument();
  });

  it("says why a late template failed", () => {
    serve({ run: run({ undelivered_reason: "window_template_failed" }) });
    renderRun();
    expect(screen.getByText(/the late-answer template could not be sent/i)).toBeInTheDocument();
  });

  it("falls back to a general line for a reason added later", () => {
    serve({ run: run({ undelivered_reason: "something_new" }) });
    renderRun();
    expect(screen.getByText(/answer was not delivered/i)).toBeInTheDocument();
  });

  it("says nothing for a delivered run", () => {
    serve({ run: run({ undelivered_reason: null }) });
    renderRun();
    expect(screen.queryByText(/not delivered/i)).toBeNull();
  });

  it("says how much of the input the cache served, when it did (#2170)", () => {
    serve({ run: run({ cache_read_tokens: 900, cache_write_tokens: 100 }) });
    renderRun();
    expect(
      screen.getByText(/900 read from the provider's cache and 100 written to it/),
    ).toBeVisible();
  });

  it("shows the tokens a run used, and no 0 → 0 for one that never reached the model", () => {
    serve({ run: run() });
    renderRun();
    expect(screen.getByText("Tokens")).toBeVisible();
    cleanup();

    serve({ run: run({ input_tokens: 0, output_tokens: 0 }) });
    renderRun();
    expect(screen.queryByText("Tokens")).toBeNull();
    expect(screen.getByText("Cost")).toBeVisible();
  });

  it("warms both neighbours on arrival, so the step is a cache hit", () => {
    serve({ run: run() });

    renderRun();

    expect(prefetched).toHaveBeenCalledWith(["run-1", "run-3"]);
  });

  it("steps with the arrow keys, not only with the buttons", async () => {
    serve({ run: run() });
    const onFocusRun = renderRun();

    await userEvent.keyboard("{ArrowRight}");
    expect(onFocusRun).toHaveBeenCalledWith("run-3");

    await userEvent.keyboard("{ArrowLeft}");
    expect(onFocusRun).toHaveBeenCalledWith("run-1");
  });

  it("leaves a modified arrow to the browser", async () => {
    serve({ run: run() });
    const onFocusRun = renderRun();

    await userEvent.keyboard("{Meta>}{ArrowLeft}{/Meta}");

    expect(onFocusRun).not.toHaveBeenCalled();
  });

  it("does not step while somebody is typing", async () => {
    serve({ run: run() });
    const onFocusRun = renderRun();
    render(<input aria-label="filter" />);

    await userEvent.click(screen.getByLabelText("filter"));
    await userEvent.keyboard("{ArrowLeft}");

    expect(onFocusRun).not.toHaveBeenCalled();
  });

  it("leaves the tab strip's own arrows to the tab strip", async () => {
    // ArrowLeft and ArrowRight are how Radix moves between Timeline and Input, and
    // a window listener sits above them - so moving between tabs also stepped
    // between runs, which took the tab strip with it.
    serve({ run: run() });
    const onFocusRun = renderRun();

    await userEvent.click(screen.getByRole("tab", { name: "Timeline" }));
    await userEvent.keyboard("{ArrowRight}");

    expect(onFocusRun).not.toHaveBeenCalled();
  });

  it("leaves an arrow a focused control already answered", async () => {
    // `defaultPrevented` is the general form of the rule above: a component that
    // has handled the key has handled it, whatever the component is.
    serve({ run: run() });
    const onFocusRun = renderRun();
    render(
      <div
        aria-label="slider"
        role="slider"
        aria-valuenow={1}
        tabIndex={0}
        onKeyDown={(event) => event.preventDefault()}
      />,
    );

    await userEvent.click(screen.getByLabelText("slider"));
    await userEvent.keyboard("{ArrowLeft}");

    expect(onFocusRun).not.toHaveBeenCalled();
  });

  it("offers a way out only to a surface that has one", async () => {
    // The panel passes a dismissal; a page that *is* the run detail does not,
    // and a close button that closes nothing is worse than none.
    serve({ run: run() });
    renderRun();
    expect(screen.queryByLabelText("Close the run detail")).toBeNull();

    const closed = vi.fn();
    render(
      <NextIntlClientProvider locale="en" messages={messages}>
        <FocusedRun runId="run-2" onFocusRun={vi.fn()} onClose={closed} />
      </NextIntlClientProvider>,
    );
    await userEvent.click(screen.getByLabelText("Close the run detail"));

    expect(closed).toHaveBeenCalled();
  });

  it("disables both arrows at the edges of the thread", () => {
    serve({ run: run({ prev_run_id: null, next_run_id: null }) });

    renderRun();

    expect(screen.getByLabelText("Previous run")).toBeDisabled();
    expect(screen.getByLabelText("Next run")).toBeDisabled();
  });
});

describe("the row being held while the next one loads", () => {
  it("refuses to navigate from a neighbour it is only holding", async () => {
    // The answer on screen is `run-2`; the URL already says `run-3`. Its
    // `prev_run_id` points back at where the reader just came from, so acting on
    // it would undo the step somebody just made.
    serve({ run: run() });
    const onFocusRun = renderRun("run-3");

    expect(screen.getByLabelText("Previous run")).toBeDisabled();
    expect(screen.getByLabelText("Next run")).toBeDisabled();
    await userEvent.keyboard("{ArrowLeft}");
    expect(onFocusRun).not.toHaveBeenCalled();
    // And says so, rather than presenting a stale row as the answer.
    expect(screen.getByTestId("timeline").closest("[aria-busy]")).toHaveAttribute(
      "aria-busy",
      "true",
    );
  });

  it("draws the refusal for the run asked for, not the row still on screen", () => {
    serve({ run: run(), error: new ApiError(404, "gone", undefined) });

    renderRun("run-3");

    expect(screen.getByText("No such run")).toBeVisible();
    expect(screen.queryByText("claude-sonnet-4-5")).toBeNull();
  });

  it("separates a run that is gone from a request that failed", () => {
    serve({ error: new Error("502") });

    renderRun();

    expect(screen.getByText("That run could not be read")).toBeVisible();
  });

  it("names the missing permission, and offers no retry that cannot help", () => {
    serve({ error: new ApiError(403, "Insufficient permissions", undefined) });

    renderRun();

    expect(screen.getByText("No access to run activity")).toBeVisible();
    expect(screen.getByText(/takes the runs:view permission/)).toBeVisible();
    expect(screen.queryByText("That run could not be read")).toBeNull();
    expect(screen.queryByRole("button", { name: /try again|retry/i })).toBeNull();
  });

  it("waits with a skeleton only when it is holding nothing at all", () => {
    serve({ isLoading: true });

    renderRun();

    expect(screen.queryByTestId("timeline")).toBeNull();
  });
});

describe("an eval run", () => {
  it("names the case it answered and opens the eval run, not an empty transcript", () => {
    serve({
      run: run({
        surface: "eval",
        eval_case: {
          eval_run_id: "eval-1",
          agent_id: "agent-9",
          case_id: "case-1",
          dataset_name: "refunds",
          case_input: "Can I return it?",
          graded: false,
        },
      }),
    });
    renderRun();
    expect(
      screen.getByRole("link", { name: "Eval case: refunds · Can I return it?" }),
    ).toHaveAttribute("href", "/agents/agent-9/evals/eval-1?case=case-1");
    expect(screen.getByText("A case from an eval run")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the eval run" })).toHaveAttribute(
      "href",
      "/agents/agent-9/evals/eval-1?case=case-1",
    );
    expect(screen.queryByTestId("timeline")).toBeNull();
  });

  it("says a judge's run graded an eval case, and opens the eval run", () => {
    serve({
      run: run({
        surface: "eval",
        eval_case: {
          eval_run_id: "eval-1",
          agent_id: "agent-9",
          case_id: "case-1",
          dataset_name: "refunds",
          case_input: "Can I return it?",
          graded: true,
        },
      }),
    });
    renderRun();
    expect(
      screen.getByRole("link", { name: "Grading an eval case: refunds · Can I return it?" }),
    ).toHaveAttribute("href", "/agents/agent-9/evals/eval-1?case=case-1");
    expect(screen.getByText("The judge grading a case of an eval run")).toBeInTheDocument();
  });

  it("links no eval run it cannot name - a judge has no evals of its own to point at", () => {
    serve({ run: run({ surface: "eval" }) });
    renderRun();
    expect(screen.queryByRole("link", { name: /eval/i })).toBeNull();
  });
});

describe("a voice call in focus", () => {
  it("says it was a call beside its surface", () => {
    serve({ run: run({ modality: "voice" }) });
    renderRun();
    expect(screen.getByText("Voice call")).toHaveClass("sr-only");
  });
});

describe("the header a run opens on", () => {
  it("steps up to the run a delegation came from, and out to its trace", async () => {
    serve({
      run: run({
        parent_run_id: "run-0",
        logfire_url: "https://logfire.example/trace/abc",
      } as Partial<AgentRun>),
    });
    const onFocusRun = renderRun();

    expect(screen.getByRole("link", { name: /Logfire/ })).toHaveAttribute(
      "href",
      "https://logfire.example/trace/abc",
    );
    await userEvent.click(screen.getByRole("button", { name: /run it came from/i }));

    expect(onFocusRun).toHaveBeenCalledWith("run-0");
  });

  it("says of a watch's check that it found nothing, and of no other run", () => {
    serve({ run: run({ surface: "proactive", surface_name: "watch_check", found_nothing: true }) });
    renderRun();
    expect(screen.getByText("Watch check")).toBeVisible();
    expect(screen.getByText("Nothing new")).toBeVisible();

    cleanup();
    serve({ run: run() });
    renderRun();
    expect(screen.queryByText("Nothing new")).toBeNull();
  });

  it("is named for the platform's role when the run is its work, not for the agent", () => {
    card.data = { slug: "helper", name: "Helper", has_avatar: false, avatar_color: null };
    serve({ run: run({ system_role: "daily_briefing" }) });
    renderRun();
    expect(screen.getByText("Daily briefing (system)")).toBeVisible();
    expect(screen.queryByText("Helper")).toBeNull();

    cleanup();
    serve({ run: run({ system_role: null }) });
    renderRun();
    expect(screen.getByText("Helper")).toBeVisible();
    expect(screen.queryByText("Daily briefing (system)")).toBeNull();
  });

  it("says what it does not know rather than inventing it", () => {
    // A run with no model resolved and no start recorded: a dash for the model,
    // no age, and a cost marked as partial.
    serve({
      run: run({ provider: null, model_label: null, started_at: null, cost_is_partial: true }),
    });
    renderRun();

    expect(screen.getAllByText("-").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /no price/i })).toHaveTextContent("+");
    expect(screen.queryByText(/ago$/)).toBeNull();
  });
});

describe("scoring a run against a case", () => {
  it("is offered to who may run a dataset, whatever the role says", () => {
    datasets.runnable = true;
    serve({ run: run() });
    renderRun();

    expect(screen.getByRole("button", { name: "More actions for this run" })).toBeInTheDocument();
  });

  it("is not offered to who may run no dataset", () => {
    datasets.runnable = false;
    serve({ run: run() });
    renderRun();
    expect(screen.queryByRole("button", { name: "More actions for this run" })).toBeNull();
  });

  it("is not offered for a run with no transcript to score", () => {
    datasets.runnable = true;
    serve({ run: run({ conversation_id: null }) });
    renderRun();
    expect(screen.queryByRole("button", { name: "More actions for this run" })).toBeNull();
  });
});

it.each(["loading", "error", "gone"] as const)(
  "keeps a visible close action for %s run details",
  async (state) => {
    serve(
      state === "loading"
        ? { isLoading: true }
        : { error: state === "gone" ? new ApiError(404, "gone") : new Error("down") },
    );
    const close = vi.fn();
    render(
      <NextIntlClientProvider locale="en" messages={messages}>
        <FocusedRun runId="run-2" onFocusRun={vi.fn()} onClose={close} />
      </NextIntlClientProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Close the run detail" }));
    expect(close).toHaveBeenCalledOnce();
  },
);
it("retries a run read without leaving the inspector", async () => {
  serve({ error: new Error("down") });
  renderRun();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(refetch).toHaveBeenCalled();
});

it("shows the recorded reason a run stopped before its timeline", () => {
  serve({ run: run({ status: "failed", error: "Provider refused this model" }) });
  renderRun();
  const failure = screen.getByRole("region", { name: "Why this run stopped" });
  expect(failure).toHaveTextContent("Provider refused this model");
  expect(
    failure.compareDocumentPosition(screen.getByTestId("timeline")) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
});

it("does not invent a failure reason for a completed run", () => {
  serve({ run: run() });
  renderRun();
  expect(screen.queryByRole("region", { name: "Why this run stopped" })).not.toBeInTheDocument();
});

describe("a run parked on an approval", () => {
  it("says what it waits for, and a finished run does not", () => {
    serve({ run: run({ status: "awaiting_approval" }) });
    renderRun();
    expect(screen.getByTestId("waits-for")).toHaveTextContent("run-2");
    cleanup();

    serve({ run: run() });
    renderRun();
    expect(screen.queryByTestId("waits-for")).toBeNull();
  });
});

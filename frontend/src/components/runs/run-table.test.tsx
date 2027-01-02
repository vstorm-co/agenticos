import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { RunTable } from "./run-table";
import { useAuthStore } from "@/stores";
import type { RagCall } from "@/types/rag-activity";
import type { AgentRun } from "@/types/runs";

/**
 * What a row says about itself.
 *
 * The delegation badge is the point: a delegated run's cost is already inside
 * the run it came from, so two rows that look identical invite a sum that
 * double-counts every delegation. The rest of the cells are here because each
 * one has an absent case - no model, no start time, a price that is only a floor
 * - and a run history that renders `undefined` in a column is worse than one
 * that admits it does not know.
 */

function run(overrides: Partial<AgentRun> = {}): AgentRun {
  return {
    id: "run-1",
    agent_id: "agent-1",
    agent_version_id: "version-1",
    user_id: "user-1",
    surface: "web",
    surface_name: overrides.surface ?? "web",
    status: "completed",
    model_label: "openai · gpt-5",
    input_tokens: 1000,
    output_tokens: 100,
    cost_usd: "1.000000",
    cost_is_partial: false,
    logfire_trace_id: null,
    error: null,
    down_rated: false,
    conversation_id: null,
    provider: null,
    started_at: "2026-08-04T09:00:00Z",
    ended_at: "2026-08-04T09:00:30Z",
    parent_run_id: null,
    subagent_task_id: null,
    modality: "text",
    voice_chain: null,
    ...overrides,
  };
}

/** The one data row, so a cell is read inside it rather than anywhere on screen. */
function row() {
  return within(screen.getByRole("table")).getAllByRole("row")[1] as HTMLElement;
}

/** The token count waits in the columns menu. */
async function showTokens() {
  await userEvent.click(screen.getByRole("button", { name: "Columns" }));
  await userEvent.click(screen.getByRole("menuitemcheckbox", { name: "Tokens" }));
  await userEvent.keyboard("{Escape}");
}

describe("a completed run that wrapped up partway", () => {
  it("is marked Partial beside its status, with the reason on hover", () => {
    render(<RunTable runs={[run({ partial_reason: "request_limit" })]} />);

    const badge = within(row()).getByText("Partial");
    expect(badge.closest("[title]")).toHaveAttribute("title", expect.stringContaining("request"));
    expect(within(row()).getByText("Completed")).toBeVisible();
  });

  it("carries no mark when the answer is whole", () => {
    render(<RunTable runs={[run({ partial_reason: null })]} />);

    expect(within(row()).queryByText("Partial")).toBeNull();
  });

  it("carries no mark on a run that did not complete", () => {
    render(<RunTable runs={[run({ status: "failed", partial_reason: "goal_unmet" })]} />);

    expect(within(row()).queryByText("Partial")).toBeNull();
  });
});

describe("a watch's check", () => {
  it("says that it found nothing, beside its status", () => {
    render(<RunTable runs={[run({ surface_name: "watch_check", found_nothing: true })]} />);

    expect(within(row()).getAllByText("Watch check")).toHaveLength(2);
    expect(within(row()).getByText("Nothing new")).toBeVisible();
    expect(within(row()).getByText("Completed")).toBeVisible();
  });

  it("carries no mark when it found something", () => {
    render(<RunTable runs={[run({ surface_name: "watch_check", found_nothing: false })]} />);

    expect(within(row()).queryByText("Nothing new")).toBeNull();
  });
});

describe("a run history row", () => {
  it("keeps the tokens back until somebody asks for them", async () => {
    render(<RunTable runs={[run()]} />);
    expect(screen.getByRole("columnheader", { name: "Model" })).toBeVisible();
    expect(screen.queryByRole("columnheader", { name: "Tokens" })).toBeNull();
    await showTokens();
    expect(screen.getByRole("columnheader", { name: "Tokens" })).toBeVisible();
  });

  it("counts a model call's tokens, and leaves out the count of one that reported none", async () => {
    const call: RagCall = {
      id: "call-1",
      document_name: null,
      document_id: null,
      knowledge_base_id: null,
      run_id: null,
      started_at: "2026-08-04T09:00:05Z",
      duration_ms: 240,
      operation: "search_embedding",
      provider: "openai",
      model: "text-embedding-3-small",
      input_count: 1,
      input_tokens: 1200,
      output_tokens: null,
      cost_usd: null,
      error: null,
      truncated: false,
    };
    const view = render(<RunTable runs={[call]} />);
    await showTokens();
    expect(within(row()).getByText("1,200")).toBeVisible();
    view.rerender(<RunTable runs={[{ ...call, input_tokens: null }]} />);
    expect(within(row()).queryByText("1,200")).toBeNull();
  });

  it("names the small channel decision model separately from the full agent", () => {
    render(<RunTable runs={[run({ system_role: "channel_decision" })]} />);
    expect(screen.getByText("Channel participation decision (system)")).toBeInTheDocument();
  });

  it("says what each run was asked, and what a judge's run graded", () => {
    const link = {
      eval_run_id: "eval-1",
      agent_id: "agent-1",
      case_id: "case-1",
      dataset_name: "refunds",
      case_input: "Can I return it?",
    };
    render(
      <RunTable
        runs={[
          run({ id: "chat", preview: "Where is my order?" }),
          run({
            id: "answer",
            surface: "eval",
            preview: "Can I return it?",
            eval_case: { ...link, graded: false },
          }),
          run({
            id: "grade",
            surface: "eval",
            preview: "Can I return it?",
            eval_case: { ...link, graded: true },
          }),
          run({ id: "api", preview: null }),
        ]}
      />,
    );

    const [chat, answer, grade, api] = screen.getAllByRole("row").slice(1);
    for (const [result, request] of [
      [chat!, "Where is my order?"],
      [answer!, "Can I return it?"],
      [grade!, "Grading: Can I return it?"],
    ] as const) {
      const [compact, desktop] = within(result).getAllByText(request);
      expect(compact?.closest("td")).toBe(within(result).getAllByRole("cell")[0]);
      expect(desktop?.closest("td")).not.toBe(compact?.closest("td"));
    }
    expect(within(api!).queryByText(/\?/)).toBeNull();
  });

  it("names a platform agent no agent list holds, and says what it worked on", () => {
    render(
      <RunTable
        runs={[
          run({
            surface: "eval",
            agent_id: "improver-1",
            origin: { kind: "improve", agent_name: "Improver", agent_id: "agent-1" },
          }),
        ]}
        agentsById={new Map()}
      />,
    );

    expect(within(row()).getAllByText("Improver").length).toBeGreaterThan(0);
    expect(within(row()).getByText("Improve")).toBeInTheDocument();
    expect(within(row()).getByRole("link", { name: "Open the agent" })).toHaveAttribute(
      "href",
      "/agents/agent-1",
    );
  });

  it("names the platform role that did the work, not the agent it is recorded under", () => {
    render(<RunTable runs={[run({ system_role: "memory_maintenance" })]} />);

    expect(within(row()).getByText("Memory maintenance (system)")).toBeVisible();
  });

  it("names the daily briefing role the same way", () => {
    render(<RunTable runs={[run({ system_role: "daily_briefing" })]} />);

    expect(within(row()).getByText("Daily briefing (system)")).toBeVisible();
  });

  it("says nothing about delegation for a run somebody started", () => {
    render(<RunTable runs={[run()]} />);

    expect(within(row()).queryByText(/Delegated/)).toBeNull();
  });

  it("marks a delegated run with the delegation that produced it", () => {
    // The task id is what makes this row and a panel in a transcript visibly one
    // delegation rather than two things about the same agent.
    render(<RunTable runs={[run({ parent_run_id: "run-0", subagent_task_id: "4f2a1b8c" })]} />);

    expect(within(row()).getByText("Delegated · 4f2a1b8c")).toBeVisible();
  });

  it("still marks an orphaned delegation, without a handle it cannot honour", () => {
    // Deleting the parent nulls the handle - the transcript it named went with
    // the parent - but the row is still a delegation and still must not be read
    // as a run somebody started.
    render(<RunTable runs={[run({ parent_run_id: "run-0", subagent_task_id: null })]} />);

    const badge = within(row()).getByText("Delegated");
    expect(badge).toBeVisible();
    expect(badge).not.toHaveTextContent("·");
  });

  it("adds both halves of the token count, which is what a run cost in tokens", async () => {
    render(<RunTable runs={[run({ input_tokens: 1000, output_tokens: 100 })]} />);
    await showTokens();

    expect(within(row()).getByText("1,100")).toBeVisible();
  });

  it("draws the vendor's mark beside the model it ran", () => {
    // The same presentation the Builder's current-model row uses: the brand
    // mark keyed on `provider`, never parsed out of the display label.
    render(<RunTable runs={[run({ provider: "openai" })]} />);

    // Beside the label rather than inside it: the label truncates on one line,
    // so it is a span of its own with the mark next to it.
    expect(within(row()).getByText("gpt-5").closest("td")?.querySelector("svg")).not.toBeNull();
  });

  it("draws no vendor mark for a run recorded before the vendor was tracked", () => {
    render(<RunTable runs={[run({ provider: null })]} />);

    expect(within(row()).getByText("gpt-5").closest("td")?.querySelector("svg")).toBeNull();
  });

  it("marks a cost that is only a floor rather than presenting it as the price", () => {
    // A model with no entry in the price table contributed nothing to the total,
    // so the number is a lower bound and a reader deciding on a budget needs to
    // know which kind of number they are looking at.
    render(<RunTable runs={[run({ cost_is_partial: true })]} />);

    expect(within(row()).getByRole("button", { name: /had no price/ })).toHaveTextContent("+");
  });

  it("admits a model it does not know, and a run that never started or finished", () => {
    // Four absences in one row: whose run it was, the model, the start time, and
    // the duration - a run with no start has no measurable duration either, and each reads "-"
    // rather than an invented value.
    render(<RunTable runs={[run({ model_label: null, started_at: null })]} />);

    expect(within(row()).getAllByText("-")).toHaveLength(4);
  });

  it("writes a status out only where it is worth stopping at, and still reads out the rest", () => {
    const { rerender } = render(<RunTable runs={[run({ status: "completed" })]} />);
    expect(within(row()).getByText("Completed")).toHaveClass("sr-only");
    rerender(<RunTable runs={[run({ status: "failed" })]} />);
    expect(within(row()).getByText("Failed")).not.toHaveClass("sr-only");
    rerender(<RunTable runs={[run({ status: "awaiting_approval" })]} />);
    expect(within(row()).getAllByText(/approval/i)).toHaveLength(1);
  });

  it("says how long a finished run took", () => {
    render(
      <RunTable
        runs={[run({ started_at: "2026-08-04T09:00:00Z", ended_at: "2026-08-04T09:00:30Z" })]}
      />,
    );

    expect(within(row()).getByText("30 s")).toBeVisible();
  });
});

describe("a sortable run table", () => {
  it("offers no order when the caller hands it none", async () => {
    // A delegations table and a focused run render rows whose order came from the
    // one query that asked for them; there is nothing on this page to re-sort.
    render(<RunTable runs={[run()]} />);

    await userEvent.click(screen.getByRole("button", { name: "Took" }));

    expect(screen.queryByRole("menuitemcheckbox")).toBeNull();
  });

  it.each([
    ["Took", "Longest first", { by: "duration", dir: "desc" }],
    ["Took", "Shortest first", { by: "duration", dir: "asc" }],
    ["Started", "Newest first", { by: "started_at", dir: "desc" }],
    ["Tokens", "Highest first", { by: "tokens", dir: "desc" }],
  ])("asks for %s, %s", async (heading, order, expected) => {
    const onSort = vi.fn();
    render(<RunTable runs={[run()]} sort={{ by: "cost", dir: "desc" }} onSort={onSort} />);
    await showTokens();

    await userEvent.click(screen.getByRole("button", { name: heading }));
    await userEvent.click(screen.getByRole("menuitemcheckbox", { name: order }));

    expect(onSort).toHaveBeenCalledWith(expected);
  });

  it("marks a run somebody rated down, and says nothing on one nobody did", () => {
    // The reason to read this list top to bottom: an answer somebody said was
    // wrong. A marker on the row, with the comment behind the run detail.
    render(<RunTable runs={[run({ down_rated: true })]} />);

    expect(within(row()).getByRole("img", { name: "Rated down" })).toBeVisible();
  });

  it("shows no rated-down marker on a run nobody rated down", () => {
    render(<RunTable runs={[run({ down_rated: false })]} />);

    expect(within(row()).queryByRole("img", { name: "Rated down" })).toBeNull();
  });
});

describe("opening a run from its row", () => {
  it("hands the clicked run to the caller", async () => {
    const onOpen = vi.fn();
    render(<RunTable runs={[run()]} onOpen={onOpen} />);

    await userEvent.click(within(row()).getByText("gpt-5"));

    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(onOpen.mock.calls[0]?.[0]).toMatchObject({ id: "run-1" });
  });

  it("does not open the run under the chat link's navigation", async () => {
    // The chat link leaves the page; a row click firing beneath it would open
    // the run detail under the navigation.
    useAuthStore.setState({ user: { id: "user-1" } as never });
    const onOpen = vi.fn();
    render(<RunTable runs={[run({ conversation_id: "conv-9" })]} onOpen={onOpen} />);

    await userEvent.click(
      within(row()).getByRole("link", { name: "Open the chat this run happened in" }),
    );

    expect(onOpen).not.toHaveBeenCalled();
  });
});

describe("when a run started", () => {
  it("reads relative on the row with the absolute instant on hover", () => {
    // Recent, so the relative branch renders rather than the past-a-week date
    // fallback - the test must not age into a different branch.
    const startedAt = new Date(Date.now() - 2 * 3600 * 1000).toISOString();
    render(<RunTable runs={[run({ started_at: startedAt })]} />);

    const times = within(row()).getAllByText("2h ago");
    expect(times).toHaveLength(2);
    for (const time of times) {
      expect(time).toHaveAttribute(
        "title",
        expect.stringContaining(String(new Date().getFullYear())),
      );
    }
  });
});

describe("the chat behind a run", () => {
  const CHAT_LINK = "Open the chat this run happened in";

  it("links the reader's own run to its conversation", () => {
    useAuthStore.setState({ user: { id: "user-1" } as never });
    render(<RunTable runs={[run({ conversation_id: "conv-9" })]} />);

    expect(within(row()).getByRole("link", { name: CHAT_LINK })).toHaveAttribute(
      "href",
      "/chat?id=conv-9",
    );
  });

  it("offers nothing for a run with no conversation behind it", () => {
    // An API call has a run and no thread - a link would land on nothing.
    useAuthStore.setState({ user: { id: "user-1" } as never });
    render(<RunTable runs={[run({ conversation_id: null })]} />);

    expect(within(row()).queryByRole("link", { name: CHAT_LINK })).toBeNull();
  });

  it("offers nothing on somebody else's run", () => {
    // The chat page lists its owner's threads: anybody else's link would land
    // on an empty sidebar dressed as the conversation.
    useAuthStore.setState({ user: { id: "user-2" } as never });
    render(<RunTable runs={[run({ conversation_id: "conv-9" })]} />);

    expect(within(row()).queryByRole("link", { name: CHAT_LINK })).toBeNull();
  });
});

describe("who ran it, and which agent", () => {
  it("names the agent and the person when the lookups are given", () => {
    render(
      <RunTable
        runs={[run()]}
        agentsById={new Map([["agent-1", { name: "Support agent", slug: "support-agent" }]])}
        membersById={
          new Map([["user-1", { user_id: "user-1", email: "kim@acme.test", full_name: "Kim" }]])
        }
      />,
    );

    expect(within(row()).getByText("Support agent")).toBeVisible();
    expect(within(row()).getByText("Kim")).toBeVisible();
  });

  it("admits an id the lookups cannot name", () => {
    // A deleted agent or a member no longer in the organization reads "-",
    // never a guess.
    render(
      <RunTable
        runs={[run({ agent_id: "agent-gone", user_id: "user-gone" })]}
        agentsById={new Map()}
        membersById={new Map()}
      />,
    );

    expect(within(row()).getAllByText("-").length).toBeGreaterThanOrEqual(2);
  });

  it("withholds the Agent column entirely when the names cannot be resolved", () => {
    // No agents:view means no agent list - a column of dashes would read as
    // data missing rather than a permission withheld.
    render(<RunTable runs={[run()]} />);

    expect(screen.queryByText("Support agent")).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Agent" })).toBeNull();
  });
});

describe("the run the panel beside the table is showing", () => {
  it("marks that row and no other", () => {
    render(
      <RunTable
        runs={[run({ id: "run-1" }), run({ id: "run-2" })]}
        onOpen={() => {}}
        openRunId="run-2"
      />,
    );

    const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1);
    expect(rows[0]).not.toHaveAttribute("aria-selected", "true");
    expect(rows[1]).toHaveAttribute("aria-selected", "true");
  });

  it("marks nothing when no run is open", () => {
    // A delegations table and the focused run's own table pass none: the detail
    // is already on screen, so there is nothing for a row to point at.
    render(<RunTable runs={[run()]} />);

    expect(within(screen.getByRole("table")).getAllByRole("row")[1]).not.toHaveAttribute(
      "aria-selected",
    );
  });

  it("keeps test runs in the list without a second status badge", () => {
    render(<RunTable runs={[run({ is_test: true })]} />);

    expect(within(row()).queryByText("test")).toBeNull();
  });
});

describe("a voice call's row", () => {
  it("wears a microphone and counts the whole call, every connection", () => {
    render(
      <RunTable
        runs={[
          run({
            modality: "voice",
            cost_usd: "0.100000",
            voice_chain: { connections: 3, seconds: 545, cost_usd: "0.420000" },
          }),
        ]}
      />,
    );
    const labels = within(row()).getAllByText("Voice call");
    expect(labels).toHaveLength(2);
    for (const label of labels) expect(label).toHaveClass("sr-only");
    expect(within(row()).getByText("9:05")).toBeInTheDocument();
    expect(within(row()).getByText(/\$0\.42/)).toBeInTheDocument();
    expect(within(row()).getByText("Reconnected 2 times")).toBeInTheDocument();
  });

  it("says nothing of reconnects for a call that never dropped", () => {
    render(
      <RunTable
        runs={[
          run({
            modality: "voice",
            voice_chain: { connections: 1, seconds: 30, cost_usd: "0.010000" },
          }),
        ]}
      />,
    );
    expect(within(row()).getByText("0:30")).toBeInTheDocument();
    expect(within(row()).queryByText(/Reconnected/)).toBeNull();
  });

  it("falls back to the run's own figures where the list sent no chain", () => {
    render(<RunTable runs={[run({ modality: "voice" })]} />);
    expect(within(row()).getAllByText("Voice call")).toHaveLength(2);
    expect(within(row()).getByText("30 s")).toBeInTheDocument();
  });
});

it.each([null, "•••• 1234"])(
  "names the unlinked sender and optional handle on desktop and mobile: %s",
  (handle) => {
    render(
      <RunTable
        runs={[
          run({
            user_id: "publisher",
            surface: "mattermost",
            initiated_by_publisher_fallback: true,
            asked_in_chat: {
              platform: "mattermost",
              name: "@participant",
              bot_name: "Sales bot",
              handle,
            },
          }),
        ]}
        membersById={
          new Map([
            [
              "publisher",
              {
                user_id: "publisher",
                email: "publisher@example.test",
                full_name: "Publisher Person",
              },
            ],
          ])
        }
      />,
    );
    expect(within(row()).getAllByText("@participant")).toHaveLength(2);
    expect(within(row()).getAllByText("Unverified")).toHaveLength(2);
    expect(within(row()).queryByText("Publisher Person")).toBeNull();
    expect(
      within(row()).getAllByTitle(
        `Asked in Mattermost by @participant (unverified${handle ? `, ${handle}` : ""}), through Sales bot`,
      ),
    ).toHaveLength(2);
  },
);

it("can show an unverified chat account without a member-directory lookup", () => {
  render(
    <RunTable
      runs={[
        run({
          initiated_by_publisher_fallback: true,
          asked_in_chat: { platform: "mattermost", name: "@participant", bot_name: null },
        }),
      ]}
    />,
  );
  expect(within(row()).getAllByText("@participant")).toHaveLength(2);
});

it("does not name a publisher when an external sender has no remaining chat identity", () => {
  render(<RunTable runs={[run({ initiated_by_publisher_fallback: true })]} />);
  expect(within(row()).getAllByText("Anonymous participant")).toHaveLength(2);
});

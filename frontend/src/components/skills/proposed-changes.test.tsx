import type { ReactElement } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ProposedChanges } from "./proposed-changes";
import type { SkillChangeRecord } from "@/lib/skill-changes-api";

const state = vi.hoisted(() => ({
  runsView: true,
  changes: [] as SkillChangeRecord[],
  scan: undefined as SkillChangeRecord["scan"],
  scanOpened: [] as boolean[],
  baselineResources: [] as { name: string }[],
  error: null as string | null,
  apply: vi.fn(),
  discard: vi.fn(),
}));

vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => state.runsView }),
}));

vi.mock("@/hooks/use-skill-proposal-baseline", () => ({
  useSkillProposalBaseline: () => ({
    data: {
      id: "v1",
      description: "Old description.",
      content: "Original instructions.",
      resources: state.baselineResources,
    },
    isLoading: false,
    error: null,
  }),
  useSkillVersionFile: () => ({ data: undefined, isLoading: false, error: null }),
}));
vi.mock("./skill-check-dialog", () => ({
  SkillCheckDialog: ({
    change,
    forkId,
  }: {
    change: { proposalId: string };
    forkId: string | null;
  }) => <p>{`checking ${change.proposalId} on ${forkId ?? "main"}`}</p>,
}));

vi.mock("@/hooks", () => ({
  useSkillChanges: () => ({
    changes: state.changes,
    isLoading: false,
    error: state.error,
    apply: state.apply,
    discard: state.discard,
    isDeciding: false,
  }),
  useSkillChangeScan: (_id: string, _revision: number, opened: boolean) => {
    state.scanOpened.push(opened);
    return opened ? state.scan : undefined;
  },
}));

function change(overrides: Partial<SkillChangeRecord> = {}): SkillChangeRecord {
  return {
    id: "p-1",
    skill_id: "s-1",
    agent_id: "a-1",
    conversation_id: "c-1",
    name: "refunds",
    description: "How refunds work now.",
    content: "Ask for the receipt before anything else.",
    resources: {},
    status: "pending",
    decided_by_user_id: null,
    decided_at: null,
    created_at: "2026-08-03T00:00:00Z",
    updated_at: null,
    revision: 1,
    reaches: [],
    reaches_hidden: 0,
    fork_id: null,
    ...overrides,
  };
}

/** The panel is one line until somebody opens it; these read what it holds. */
const renderOpen = (ui: ReactElement) => {
  const view = render(ui);
  for (const panel of view.container.querySelectorAll("details")) panel.open = true;
  return view;
};

beforeEach(() => {
  vi.clearAllMocks();
  state.runsView = true;
  state.changes = [change()];
  state.error = null;
  state.baselineResources = [];
  state.scan = undefined;
  state.scanOpened = [];
});

describe("ProposedChanges", () => {
  it("says nothing at all to somebody who may not decide", () => {
    state.runsView = false;
    const { container } = render(<ProposedChanges />);

    expect(container).toBeEmptyDOMElement();
  });

  it("is absent when nothing is waiting", () => {
    // Which is the normal state. A permanent empty box above the skills list
    // would be a permanent reminder of a rarely used feature.
    state.changes = [];
    const { container } = render(<ProposedChanges />);

    expect(container).toBeEmptyDOMElement();
  });

  it("says why the list is empty when the request failed", () => {
    // An empty list and a failed request are otherwise the same pixels.
    state.changes = [];
    state.error = "403 Forbidden";
    renderOpen(<ProposedChanges />);

    expect(screen.getByText("403 Forbidden")).toBeVisible();
  });

  it("names the skill and whether this creates one or edits one", () => {
    // The difference decides what accepting does, and it is not recoverable
    // from the body.
    state.changes = [change(), change({ id: "p-2", skill_id: null, name: "escalation" })];
    renderOpen(<ProposedChanges />);

    expect(screen.getByText("refunds")).toBeVisible();
    expect(screen.getByText("Edit")).toBeVisible();
    expect(screen.getByText("New skill")).toBeVisible();
    expect(screen.getByText(/2 updates ready to review/)).toBeVisible();
  });

  it("says when the update reaches its agents without requiring evaluation", async () => {
    const reached = {
      id: "a-1",
      name: "Refund desk",
      environments: ["production"],
      runs_now: [],
      runs_now_count: 0,
      at_promotion: [],
      at_promotion_count: 0,
    };
    state.changes = [
      change({ reaches: [reached] }),
      change({ id: "p-2", skill_id: null, name: "new-one" }),
    ];
    renderOpen(<ProposedChanges />);

    expect(screen.getByText("1 affected agent")).toBeVisible();
    await userEvent.click(screen.getAllByRole("button", { name: /Show what changed/ })[0]!);
    expect(screen.getByText("Used by Refund desk")).toBeVisible();
    expect(document.querySelector('[data-agent-avatar="a-1"]')).not.toBeNull();
    expect(screen.queryByRole("button", { name: "Side by side" })).toBeNull();
    expect(screen.queryByText(/Goes live now/)).toBeNull();
    expect(screen.getByText("0 affected agents")).toBeInTheDocument();
  });

  it("counts one change in the singular", () => {
    renderOpen(<ProposedChanges />);

    expect(screen.getByText(/1 update ready to review/)).toBeVisible();
  });

  it("keeps the body behind a click, and shows it on one", async () => {
    // Six waiting need to be six rows; the body is what the decision is about.
    renderOpen(<ProposedChanges />);

    expect(screen.queryByText(/Ask for the receipt/)).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: /Show what changed in refunds/ }));

    expect(screen.getByRole("tabpanel")).toHaveTextContent("Ask for the receipt");
  });

  it("lists the files a change brings with it", async () => {
    // A skill whose script did not come with it is a skill that stopped working.
    state.changes = [change({ resources: { "reconcile.py": "print(1)" } })];
    renderOpen(<ProposedChanges />);

    await userEvent.click(screen.getByRole("button", { name: /Show what changed in refunds/ }));

    expect(screen.getByText("reconcile.py")).toBeVisible();
  });

  it("hides the body again on a second click", async () => {
    renderOpen(<ProposedChanges />);
    const toggle = screen.getByRole("button", { name: /Show what changed in refunds/ });

    await userEvent.click(toggle);
    await userEvent.click(screen.getByRole("button", { name: "Close" }));

    expect(screen.queryByText(/Ask for the receipt/)).toBeNull();
  });

  it("points at the conversation the change came from", () => {
    // Most of what makes the decision possible: the same edit means different
    // things asked by a lead and inferred from one complaint.
    renderOpen(<ProposedChanges />);

    expect(screen.getByRole("link", { name: /Read the conversation/ })).toHaveAttribute(
      "href",
      "/chat?c=c-1",
    );
  });

  it("offers no conversation link for a change that has none", () => {
    state.changes = [change({ conversation_id: null })];
    renderOpen(<ProposedChanges />);

    expect(screen.queryByRole("link", { name: /Read the conversation/ })).toBeNull();
  });

  it("prompts for a description the agent left empty", () => {
    // It is what every other agent reads before loading the skill at all.
    state.changes = [change({ description: "" })];
    renderOpen(<ProposedChanges />);

    expect(screen.getByText(/worth adding one before accepting/)).toBeVisible();
  });

  it("shows why the assistant proposed a change, what it expects and what it rests on", async () => {
    state.changes = [
      change({
        base_version: 3,
        authoring_request_id: "request-1",
        rationale: "Readers corrected the window.",
        expected_effect: "Answers say 30 days.",
        evidence: [{ run_id: "run-12345678", quote: "It is 30 days" }],
        evidence_dropped: 1,
      }),
    ];
    renderOpen(<ProposedChanges />);
    await userEvent.click(screen.getByRole("button", { name: /Show what changed in refunds/ }));
    expect(screen.getByText("Readers corrected the window.")).toBeInTheDocument();
    expect(screen.getByText("Answers say 30 days.")).toBeInTheDocument();
    expect(screen.getByText("It is 30 days")).toBeInTheDocument();
  });

  it("shows a rationale that came without evidence", async () => {
    state.changes = [change({ rationale: "Shorter is clearer." })];
    renderOpen(<ProposedChanges />);
    await userEvent.click(screen.getByRole("button", { name: /Show what changed in refunds/ }));
    expect(screen.getByText("Shorter is clearer.")).toBeInTheDocument();
  });

  it("says an assistant's change cited nothing it could check", async () => {
    state.changes = [change({ base_version: 2, authoring_request_id: "request-1" })];
    renderOpen(<ProposedChanges />);
    await userEvent.click(screen.getByRole("button", { name: /Show what changed in refunds/ }));
    expect(screen.getByText("No evidence that could be checked.")).toBeInTheDocument();
  });

  it("shows no evidence for a change an agent's workspace wrote", async () => {
    state.changes = [change({ base_version: 4, authoring_request_id: null })];
    renderOpen(<ProposedChanges />);
    await userEvent.click(screen.getByRole("button", { name: /Show what changed in refunds/ }));
    expect(screen.queryByText("No evidence that could be checked.")).toBeNull();
  });

  it.each([null, "s-1"])(
    "applies a reviewed proposal for skill %s without evaluations",
    async (skillId) => {
      state.changes = [change({ skill_id: skillId })];
      renderOpen(<ProposedChanges />);
      await userEvent.click(screen.getByRole("button", { name: /Show what changed/ }));
      await userEvent.click(screen.getByRole("button", { name: "Apply update" }));
      expect(state.apply).toHaveBeenCalledWith(expect.objectContaining({ id: "p-1", revision: 1 }));
      expect(screen.queryByText(/checking p-1/)).toBeNull();
    },
  );

  it("keeps testing available as an optional action on the proposal's line", async () => {
    state.changes = [change({ fork_id: "fork-1" })];
    renderOpen(<ProposedChanges />);
    await userEvent.click(screen.getByRole("button", { name: /Show what changed/ }));
    await userEvent.click(screen.getByRole("button", { name: "Test before applying (optional)" }));
    expect(screen.getByText("checking p-1 on fork-1")).toBeInTheDocument();
    expect(state.apply).not.toHaveBeenCalled();
  });

  it("will neither apply nor test a change quoting a credential, and says why", async () => {
    state.changes = [change({ skill_id: "s-1", contains_credential: true })];
    renderOpen(<ProposedChanges />);
    expect(screen.getByText(/quotes a credential, so it can't be applied or tested/)).toBeVisible();
    expect(screen.getByRole("button", { name: /Discard the change/ })).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: /Show what changed/ }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/quotes a credential/)).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Apply update" })).toBeDisabled();
    expect(
      within(dialog).getByRole("button", { name: "Test before applying (optional)" }),
    ).toBeDisabled();
  });

  it("warns the reviewer of flagged text once the change is opened and still lets it apply", async () => {
    state.scan = {
      findings: [
        {
          location: "SKILL.md",
          threat: "role_override",
          pattern: "new_identity",
          excerpt: "you are now the greeter",
        },
      ],
      complete: false,
    };
    renderOpen(<ProposedChanges />);
    expect(state.scanOpened).not.toContain(true);
    await userEvent.click(screen.getByRole("button", { name: /Show what changed/ }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByText("One passage matches an attack pattern"));
    expect(within(dialog).getByText("Gives the model a new role")).toBeVisible();
    expect(within(dialog).getByText(/Only part of the text was checked/)).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Apply update" })).toBeEnabled();
  });

  it("keeps the review open when applying fails", async () => {
    state.apply.mockRejectedValueOnce(new Error("Version changed"));
    renderOpen(<ProposedChanges />);
    await userEvent.click(screen.getByRole("button", { name: /Show what changed/ }));
    await userEvent.click(screen.getByRole("button", { name: "Apply update" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("discards a proposal through its own action", async () => {
    renderOpen(<ProposedChanges />);
    await userEvent.click(screen.getByRole("button", { name: /Discard the change/ }));
    expect(state.discard).toHaveBeenCalledWith(expect.objectContaining({ id: "p-1", revision: 1 }));
  });
});

it("hides cached proposal text after permission to read runs is removed", () => {
  state.runsView = false;
  state.changes = [change()];
  const { container } = render(<ProposedChanges />);
  expect(container).toBeEmptyDOMElement();
});

it("identifies library updates and keeps long audience lists in the review dialog", async () => {
  state.changes = [
    change({ source: "library", resources: { "examples/report.html": "<h1>Report</h1>" } }),
  ];
  renderOpen(<ProposedChanges />);
  expect(screen.getByText("Library update")).toBeVisible();
  expect(screen.getByText("1 reference file")).toBeVisible();
  expect(screen.queryByRole("dialog")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /Show what changed/ }));
  expect(screen.getByRole("dialog")).toHaveTextContent("Proposed instructions");
  expect(screen.getByText("report.html", { exact: true })).toBeVisible();
  await userEvent.click(screen.getByText("report.html", { exact: true }));
  expect(screen.getByRole("tabpanel")).toHaveTextContent("<h1>Report</h1>");
});

it("offers the current instruction comparison without mixing it with the proposed preview", async () => {
  renderOpen(<ProposedChanges />);
  await userEvent.click(screen.getByRole("button", { name: /Show what changed/ }));
  await userEvent.click(screen.getByRole("tab", { name: "Compare with current skill" }));
  expect(screen.getByRole("tabpanel")).toHaveTextContent("Original instructions.");
});

it("keeps baseline files navigable and returns to instructions from desktop and mobile controls", async () => {
  state.baselineResources = [{ name: "reference.md" }];
  renderOpen(<ProposedChanges />);
  await userEvent.click(screen.getByRole("button", { name: /Show what changed/ }));
  await userEvent.click(screen.getByText("reference.md", { exact: true }));
  expect(screen.getByRole("tabpanel")).not.toHaveTextContent("Original instructions.");
  await userEvent.click(screen.getByRole("button", { name: "Proposed instructions" }));
  expect(screen.getByRole("tabpanel")).toHaveTextContent("Original instructions.");
  await userEvent.click(screen.getByRole("combobox"));
  await userEvent.click(screen.getByRole("option", { name: "reference.md" }));
  expect(screen.getByRole("tabpanel")).not.toHaveTextContent("Original instructions.");
  await userEvent.click(screen.getByRole("combobox"));
  await userEvent.click(screen.getByRole("option", { name: "Proposed instructions" }));
  expect(screen.getByRole("tabpanel")).toHaveTextContent("Original instructions.");
});

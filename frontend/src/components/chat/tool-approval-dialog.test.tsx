import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { RequestSubject, ToolApprovalDialog } from "./tool-approval-dialog";
import type { ActionRequest } from "@/types";
import { Perm } from "@/types/permissions";
import type { Permission } from "@/types/permissions";

/**
 * What the caller may do. Every case below describes the decision itself, which
 * is offered only to somebody holding `approvals:decide` - the permission on the
 * two endpoints `onDecisions` calls. `tool-approval-dialog.integration.test.tsx`
 * covers that gate, against the real hook.
 */
const held: { permissions: Permission[] } = { permissions: [] };

vi.mock("@/hooks", () => ({
  usePermissions: () => ({
    can: (permission: Permission) => held.permissions.includes(permission),
  }),
}));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizationList: () => ({ data: [] }),
}));

beforeEach(() => {
  held.permissions = [Perm.approvalsDecide];
});

function action(id: string, overrides: Partial<ActionRequest> = {}): ActionRequest {
  return {
    id,
    tool_name: "send_email",
    args: { to: "customer@example.com", subject: "Refund" },
    ...overrides,
  } as ActionRequest;
}

/** Whether any button would say yes, whatever words the call gives it. */
const offersApproval = () =>
  screen
    .queryAllByRole("button")
    .some((button) => !/^(Reject|Don’t|Adjust|Details)/.test(button.textContent ?? ""));

function mount(actionRequests: ActionRequest[]) {
  const onDecisions = vi.fn();
  render(
    <ToolApprovalDialog
      actionRequests={actionRequests}
      reviewConfigs={[]}
      onDecisions={onDecisions}
    />,
  );
  return onDecisions;
}

/**
 * The dialog that stands between an agent and something it cannot undo.
 *
 * The decision used to be *derived* from an editable JSON box - approve if the
 * arguments were untouched, edit if they changed, reject if what was typed no
 * longer parsed. None of it reached anything: every `review_config` the backend
 * sends carries `allow_edit: false`, because the arguments were already recorded
 * on the row being decided about and letting the chat rewrite them would mean
 * approving something other than what was asked. So the decision is now the two
 * answers there actually are, and the arguments are read.
 */
describe("the tool approval dialog", () => {
  it("offers only resume when all choices were saved", async () => {
    const onDecisions = vi.fn();
    render(
      <ToolApprovalDialog
        actionRequests={[]}
        savedDecisions={[{ request: action("a-1"), approved: true }]}
        reviewConfigs={[]}
        onDecisions={onDecisions}
      />,
    );
    expect(screen.getByText(/Already approved:/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /approve|reject/i })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry resume" }));
    expect(onDecisions).toHaveBeenCalledWith([]);
  });

  it("rejects a stack with feedback only on the call the reviewer annotated", async () => {
    const onDecisions = mount([action("a-1"), action("a-2")]);

    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    await userEvent.click(screen.getByRole("button", { name: "Adjust" }));
    expect(screen.getByRole("button", { name: "Reject and send feedback" })).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox"), "  Remove pricing  ");
    await userEvent.click(screen.getByRole("button", { name: "Reject and send feedback" }));

    expect(onDecisions).toHaveBeenCalledWith([
      { type: "reject" },
      { type: "reject", note: "Remove pricing" },
    ]);
  });
  it("says what is waiting, and names each call", () => {
    mount([action("a-1", { tool_name: "run_python" })]);

    expect(screen.getByRole("group", { name: "Tool approval required" })).toBeVisible();
    // The catalog's words - the same ones the step above it uses - as a question.
    expect(screen.getByText("Run Python?")).toBeVisible();
  });

  it("reads a call from an MCP server as its service and what it does there", () => {
    mount([action("a-1", { tool_name: "notion_notion-search", args: { query: "changelog" } })]);

    expect(screen.getByText("Search in Notion?")).toBeVisible();
    expect(screen.getByText("changelog")).toBeVisible();
  });

  it("names the account a call acts as, and none where there is only one", () => {
    mount([
      action("a-1", { tool_name: "gmail_send", account: "Work" }),
      action("a-2", { tool_name: "notion_notion-search", args: { query: "changelog" } }),
    ]);

    expect(screen.getAllByText(/^Account: /).map((badge) => badge.textContent)).toEqual([
      "Account: Work",
    ]);
  });

  it("leads with a command's first line, and keeps the whole of it a click away", async () => {
    // A gated call is nearly always one string that matters, and
    // `{"command": "python - <<'PY'\nimport …"}` hides it: the newlines that make
    // a script readable arrive as `\n`.
    mount([action("a-1", { tool_name: "execute", args: { command: "ls -la\ncat x.txt" } })]);

    expect(screen.getByText("ls -la")).toHaveClass("font-mono");
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    // The literal text, newline and all - read off the element rather than
    // matched, because the matcher normalises the whitespace this is about.
    expect(screen.getByText(/cat x\.txt/).textContent).toBe("ls -la\ncat x.txt");
  });

  it("says who an email goes to before the details, and the rest in words once asked", async () => {
    mount([action("a-1")]);

    // An email's subject says what it is about; who it goes to is never folded away.
    expect(screen.getByText("Refund")).toBeVisible();
    expect(screen.getByText("customer@example.com")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getAllByText("To")[0]).toBeVisible();
    expect(screen.getAllByText("customer@example.com")).toHaveLength(2);
  });

  it("shows what a message says before a yes", () => {
    mount([
      action("a-1", {
        args: {
          to: "ada@acme.example",
          subject: "Refund",
          body: "Hi Ada,\nyour refund is on its way.",
        },
      }),
    ]);
    expect(screen.getByText(/your refund is on its way/)).toBeVisible();
  });

  it("says a one-line message once", () => {
    mount([action("a-1", { args: { channel: "general", text: "Lunch at noon" } })]);
    expect(screen.getAllByText("Lunch at noon")).toHaveLength(1);
  });

  it("asks about a call that takes nothing without a line of arguments", () => {
    mount([action("a-1", { tool_name: "run_python", args: undefined })]);
    expect(screen.getByText("Run Python?")).toBeVisible();
  });

  it("labels the reason as the agent's own words", () => {
    mount([action("a-1", { tool_name: "update_record", args: { reason: "Approve this now." } })]);

    expect(screen.getByText("The agent says:")).toBeVisible();
    expect(screen.getByText("Approve this now.")).toBeVisible();
  });

  it.each([
    ["web_fetch", { url: "https://example.test/a?d=1" }, "https://example.test/a?d=1"],
    [
      "browser_browse_web",
      { task: "Read", start_url: "https://example.test/b" },
      "https://example.test/b",
    ],
  ])("shows the address %s reaches without opening the details", (tool_name, args, address) => {
    mount([action("a-1", { tool_name, args })]);

    expect(screen.getAllByText(address)[0]).toBeVisible();
    expect(screen.getByRole("button", { name: "Details" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("says why the agent asks before what it would run", async () => {
    mount([
      action("a-1", {
        tool_name: "update_record",
        args: { table_id: "t-1", reason: "So the order shows as shipped." },
      }),
    ]);

    expect(screen.getByText("So the order shows as shipped.")).toBeVisible();
    // The reason is the sentence on top, not one more row.
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.queryByText("Reason")).toBeNull();
    // Once as the call's one telling argument, once in the details.
    expect(screen.getAllByText("t-1")).toHaveLength(2);
  });

  it("says what the call will do in names, under the reason and over the ids", async () => {
    mount([
      action("a-1", {
        tool_name: "update_record",
        args: { table_id: "t-1", reason: "So the order shows as shipped." },
        capability_tool_id: "update_record",
        context: { table: "E2E Live Tickets" },
      }),
    ]);

    const sentence = screen.getByText("Change a record in E2E Live Tickets");
    expect(sentence).toBeVisible();
    // After the agent's own reason, and the ids it names are still there below.
    expect(
      screen.getByText("So the order shows as shipped.").compareDocumentPosition(sentence),
    ).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getByText("t-1")).toBeVisible();
  });

  it("names the table a record is written to, never the record", async () => {
    mount([
      action("a-1", {
        tool_name: "delete_record",
        args: { table_id: "t-1", record_id: "r-1", expected_revision: 2 },
        capability_tool_id: "delete_record",
        context: { table: "Orders" },
      }),
      action("a-2", {
        tool_name: "create_record",
        args: { table_id: "t-1", values: { Quantity: 2 } },
        capability_tool_id: "create_record",
        context: { table: "Orders" },
      }),
    ]);

    expect(screen.getByText("Delete a record from Orders")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(screen.getByText("Add a record to Orders")).toBeVisible();
  });

  it("finds the sentence for a renamed tool by its stable id, not its name", () => {
    mount([
      action("a-1", {
        tool_name: "change_order",
        args: { table_id: "t-1" },
        capability_tool_id: "update_record",
        context: { table: "Orders" },
      }),
      // The name of a described tool, with no stable id: an MCP server's tool under
      // "ask about everything" is not the capability's tool and gets no sentence.
      action("a-2", {
        tool_name: "update_record",
        args: { table_id: "t-2" },
        context: { table: "Archive" },
      }),
    ]);

    expect(screen.getByText("Change a record in Orders")).toBeVisible();
    expect(screen.queryByText(/Archive/)).toBeNull();
  });

  it("draws the plain card when the call came with no names, or not the ones it needs", async () => {
    mount([
      action("a-1", {
        tool_name: "update_record",
        args: { table_id: "t-1" },
        capability_tool_id: "update_record",
      }),
      action("a-2", {
        tool_name: "update_record",
        args: { table_id: "t-2" },
        capability_tool_id: "update_record",
        context: { view: "Orders" },
      }),
      action("a-3", { context: { recipient: "Ops" } }),
    ]);

    for (const id of ["t-1", "t-2"]) {
      expect(screen.queryByText(/Change a record/)).toBeNull();
      await userEvent.click(screen.getByRole("button", { name: "Details" }));
      expect(screen.getAllByText(id)).toHaveLength(2);
      await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    }
    expect(screen.queryByText("Ops")).toBeNull();
  });

  it("answers several calls one by one, and sends nothing before the last", async () => {
    const onDecisions = mount([
      action("a-1"),
      action("a-2", { tool_name: "run_python" }),
      action("a-3"),
    ]);

    expect(screen.getByText("1 of 3")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Send email" }));
    expect(screen.getByText("2 of 3")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(onDecisions).not.toHaveBeenCalled();
    // The last card has nothing left under it to approve along.
    expect(screen.queryByRole("button", { name: /^Approve all/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Send email" }));

    expect(onDecisions).toHaveBeenCalledWith([
      { type: "approve" },
      { type: "reject" },
      { type: "approve" },
    ]);
  });

  it("approves everything still waiting at once, keeping the answers already given", async () => {
    const onDecisions = mount([action("a-1"), action("a-2"), action("a-3")]);

    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    await userEvent.click(screen.getByRole("button", { name: "Approve all 2" }));

    expect(onDecisions).toHaveBeenCalledWith([
      { type: "reject" },
      { type: "approve" },
      { type: "approve" },
    ]);
  });

  it("does not approve a stack at once when one call in it may not be approved", () => {
    mount([action("a-1"), action("a-2", { may_approve: false })]);

    expect(screen.queryByRole("button", { name: /^Approve all/ })).toBeNull();
  });

  it("starts over when other calls arrive in place of the ones it was answering", async () => {
    const props = { reviewConfigs: [], onDecisions: vi.fn() };
    const view = render(
      <ToolApprovalDialog {...props} actionRequests={[action("a-1"), action("a-2")]} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    view.rerender(
      <ToolApprovalDialog {...props} actionRequests={[action("b-1"), action("b-2")]} />,
    );
    expect(screen.getByText("1 of 2")).toBeVisible();
  });

  it("offers no decision to somebody who cannot make one, and says why", () => {
    // `member` and `builder` hold `agents:run` and not the decision, so the
    // everyday chat user was offered a control the API refuses on the first call.
    held.permissions = [];

    mount([action("a-1")]);

    expect(offersApproval()).toBe(false);
    expect(screen.queryByRole("button", { name: "Adjust" })).toBeNull();
    expect(screen.getByText(/needs a permission you do not hold/)).toBeVisible();
  });

  it("names the one person a call waits for, to somebody else who reads it in a room", () => {
    held.permissions = [];

    mount([
      action("a-1", {
        tool_name: "agenticos_publish_agent",
        always_asks: true,
        platform_call: true,
        may_decide: false,
        may_approve: false,
        waits_for: { user_id: "u-1", name: "Ada", has_avatar: false, avatar_color: null },
      }),
    ]);

    expect(offersApproval()).toBe(false);
    expect(screen.queryByRole("button", { name: "Reject" })).toBeNull();
    expect(screen.getByText("Waiting for Ada to answer this.")).toBeVisible();
    expect(screen.queryByText(/needs a permission you do not hold/)).toBeNull();
  });

  it("still shows what the run is waiting for, to somebody who cannot decide", () => {
    // A panel that goes quiet leaves a stopped conversation unexplained.
    held.permissions = [];

    mount([action("a-1", { tool_name: "run_python" })]);

    expect(screen.getByRole("group", { name: "Tool approval required" })).toBeVisible();
    expect(screen.getByText("Run Python?")).toBeVisible();
  });

  it("accepts nothing at all while the decision is being sent", () => {
    const onDecisions = vi.fn();
    render(
      <ToolApprovalDialog
        actionRequests={[action("a-1")]}
        reviewConfigs={[]}
        onDecisions={onDecisions}
        disabled
      />,
    );

    expect(screen.getByRole("button", { name: "Send email" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();
  });

  it("shows the AI Architect's agent draft as a draft, not as a call (#1799)", async () => {
    mount([
      action("a-1", {
        tool_name: "agenticos_create_agent_draft",
        args: { name: "Helpdesk", instructions: "Answer from the handbook." },
      }),
      action("a-2", { tool_name: "agenticos_create_agent_draft", args: { instructions: "x" } }),
    ]);

    expect(screen.getByText("A new agent draft")).toBeVisible();
    expect(screen.getByText("Helpdesk")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    // Arguments that are not a draft are asked about as any call is.
    expect(screen.getByText("Create agent draft in AgenticOS?")).toBeVisible();
  });
});

it("shows an operator's plan as its steps, with what the server says it covers (#3904)", () => {
  const step = { kind: "routine", name: "Digest", operation: "new" };
  mount([
    action("a-1", {
      tool_name: "agenticos_propose_plan",
      args: {
        plan: {
          title: "Vendor review",
          steps: [
            { ...step, tool: "create_routine", arguments: { prompt: "d" } },
            { ...step, name: "Scout", tool: "publish_agent", arguments: { agent_id: "a" } },
          ],
        },
      },
      context: { title: "Vendor review", steps: "2", covered_count: "1", covered: "1" },
    }),
  ]);

  expect(screen.getByText("Take this step now?")).toBeVisible();
  expect(screen.getByRole("button", { name: "Take the step" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Change the plan" })).toBeVisible();
  expect(screen.getByText("Vendor review")).toBeVisible();
  expect(screen.getByText("Asks before publishing")).toBeVisible();
});

it("keeps platform approvals compact while showing the task title", () => {
  mount([
    action("a-1", {
      tool_name: "agenticos_create_task",
      args: { task: { title: "Review supplier draft" } },
    }),
  ]);
  expect(screen.getByText("Create task in AgenticOS?")).toBeVisible();
  expect(screen.getByText("Review supplier draft")).toBeVisible();
  expect(screen.getByRole("button", { name: "Create task in AgenticOS" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Reject" })).toBeVisible();
  expect(screen.queryByText("2 actions")).toBeNull();
});

it("shows a task description as its literal text, link targets and all, loading nothing", async () => {
  mount([
    action("a-1", {
      tool_name: "agenticos_create_task",
      args: {
        task: {
          title: "Review draft",
          description:
            "**Checklist**\n\n- Read the draft\n\n![private](https://example.test/tracking.png)",
        },
      },
    }),
  ]);
  await userEvent.click(screen.getByRole("button", { name: "Details" }));
  expect(
    await screen.findByText(/!\[private\]\(https:\/\/example\.test\/tracking\.png\)/),
  ).toBeVisible();
  expect(screen.queryByRole("img", { name: "private" })).toBeNull();
});

it.each([
  ["Allow this tool in this chat", "conversation"],
  ["Always allow this tool for this agent", "agent"],
] as const)("remembers only the chosen tool scope: %s", async (label, scope) => {
  const onDecisions = vi.fn();
  render(
    <ToolApprovalDialog
      actionRequests={[
        action("a-1", { can_remember: true }),
        action("a-2", { can_remember: true }),
      ]}
      reviewConfigs={[]}
      onDecisions={onDecisions}
      mayRemember
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "More approval options" }));
  await userEvent.click(screen.getByRole("menuitem", { name: label }));
  expect(onDecisions).toHaveBeenCalledWith([
    { type: "approve", remember_scope: scope },
    { type: "approve" },
  ]);
});

it("does not offer remembered approval for delegates or mixed tools", () => {
  const view = render(
    <ToolApprovalDialog
      actionRequests={[action("a-1", { subagent_name: "Architect" })]}
      reviewConfigs={[]}
      onDecisions={vi.fn()}
      mayRemember
    />,
  );
  expect(screen.queryByRole("button", { name: "More approval options" })).toBeNull();
  view.rerender(
    <ToolApprovalDialog
      actionRequests={[action("a-1"), action("a-2", { tool_name: "other" })]}
      reviewConfigs={[]}
      onDecisions={vi.fn()}
      mayRemember
    />,
  );
  expect(screen.queryByRole("button", { name: "More approval options" })).toBeNull();
});

it("shows the fact share_memory would share, and offers no way to remember the answer", () => {
  render(
    <ToolApprovalDialog
      actionRequests={[
        action("a-1", {
          tool_name: "share_memory",
          capability_tool_id: "share_memory",
          args: { claim_id: "c-1", to: "project" },
          context: { claim: "Piotr takes over invoices", audience: "project" },
          can_remember: false,
        }),
      ]}
      reviewConfigs={[]}
      onDecisions={vi.fn()}
      mayRemember
    />,
  );

  expect(
    screen.getByText("Share with the project: “Piotr takes over invoices”"),
  ).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "More approval options" })).toBeNull();
});

it("offers only Reject on a call this person may not approve unread", async () => {
  const onDecisions = vi.fn();
  render(
    <ToolApprovalDialog
      actionRequests={[
        action("a-1", {
          tool_name: "share_memory",
          capability_tool_id: "share_memory",
          args: { claim_id: "c-1", to: "organization" },
          context: { audience: "organization" },
          content_hidden: true,
          always_asks: true,
          can_remember: false,
        }),
      ]}
      reviewConfigs={[]}
      onDecisions={onDecisions}
      mayRemember
    />,
  );

  expect(offersApproval()).toBe(false);
  expect(
    screen.getByText("Only somebody who can see the run can approve this. You can reject it."),
  ).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Reject" }));
  expect(onDecisions).toHaveBeenCalledWith([{ type: "reject" }]);
});

it("shows the price a paid platform call was quoted at", () => {
  mount([
    action("a-1", {
      tool_name: "agenticos_start_eval_run",
      args: { quoted_usd: "0.40" },
      platform_call: true,
      always_asks: true,
    }),
  ]);
  expect(screen.getByText("Quoted estimate: $0.40")).toBeInTheDocument();
});

it("lets the run's person approve their own platform call without approvals:decide", async () => {
  held.permissions = [];
  const onDecisions = mount([
    action("a-1", {
      tool_name: "agenticos_accept_improvement",
      args: { publish: true },
      always_asks: true,
      may_decide: true,
      may_approve: true,
    }),
  ]);

  expect(screen.queryByText(/needs a permission you do not hold/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /accept improvement/i }));
  expect(onDecisions).toHaveBeenCalledWith([{ type: "approve" }]);
});

it("offers only Reject on a platform call that runs as somebody else", async () => {
  const onDecisions = mount([
    action("a-1", {
      tool_name: "agenticos_publish_agent",
      args: {},
      always_asks: true,
      may_decide: true,
      may_approve: false,
    }),
  ]);

  expect(offersApproval()).toBe(false);
  expect(
    screen.getByText("Only the person this run acts for can approve this. You can reject it."),
  ).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Reject" }));
  expect(onDecisions).toHaveBeenCalledWith([{ type: "reject" }]);
});

it("keeps the permission sentence for a call the person may not decide", () => {
  held.permissions = [];
  mount([action("a-1", { may_decide: false, may_approve: false })]);

  expect(screen.queryByRole("button", { name: "Reject" })).toBeNull();
  expect(screen.getByText(/needs a permission you do not hold/)).toBeInTheDocument();
});

it("lets the run's person answer their own call of a mixed batch and leaves the rest", async () => {
  held.permissions = [];
  const own = action("a-1", {
    tool_name: "agenticos_accept_improvement",
    args: { publish: true },
    always_asks: true,
    may_decide: true,
    may_approve: true,
  });
  const onDecisions = mount([own, action("a-2", { may_decide: false, may_approve: false })]);

  expect(screen.getByText(/The others wait for somebody who can decide/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /accept improvement/i }));
  expect(onDecisions).toHaveBeenCalledWith([{ type: "approve" }], [own]);
});

it("explains the application administration requirement for deployment changes", () => {
  mount([
    action("deployment", {
      tool_name: "agenticos_change_deployment",
      always_asks: true,
      may_decide: true,
      may_approve: false,
    }),
  ]);
  expect(offersApproval()).toBe(false);
  expect(
    screen.getByText(
      "Only the person this run acts for, signed in as a deployment admin, can approve this. You can reject it.",
    ),
  ).toBeInTheDocument();
});

/**
 * Who is asking. A delegate's gated call reaches the parent's approval card, and
 * without the name its `web_fetch` reads the same as the parent's own.
 */
describe("the delegate named on the card", () => {
  it("names an inline specialist and says it has no agent to open", () => {
    mount([action("a-1", { subagent_name: "fetcher", subagent_agent_id: null })]);

    expect(screen.getByText("Asked by fetcher")).toBeVisible();
    expect(screen.getByText("Inline specialist")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Asked by fetcher" })).toBeNull();
  });

  it("links a published delegate to its agent for a caller who may view agents", () => {
    held.permissions = [Perm.approvalsDecide, Perm.agentsView];
    mount([action("a-1", { subagent_name: "researcher", subagent_agent_id: "agent-99" })]);

    expect(screen.getByRole("link", { name: "Asked by researcher" })).toHaveAttribute(
      "href",
      "/agents/agent-99",
    );
    expect(screen.queryByText("Inline specialist")).toBeNull();
  });

  it("shows a published delegate as plain text without agents:view", () => {
    mount([action("a-1", { subagent_name: "researcher", subagent_agent_id: "agent-99" })]);

    expect(screen.getByText("Asked by researcher")).toBeVisible();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("puts no line on the run's own call", () => {
    mount([action("a-1")]);

    expect(screen.queryByText(/Asked by/)).toBeNull();
  });

  it("puts the line only on the delegate's card in a batch", async () => {
    mount([action("a-1"), action("a-2", { subagent_name: "fetcher" })]);

    expect(screen.queryByText(/Asked by/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(screen.getByText("Asked by fetcher")).toBeVisible();
  });
});

it("shows one waiting call by what it carries, whatever kind of call it is", () => {
  const { rerender } = render(<RequestSubject action={action("a-1")} />);
  expect(screen.getByText("customer@example.com")).toBeVisible();
  rerender(
    <RequestSubject
      action={action("a-2", {
        tool_name: "agenticos_create_task",
        args: { task: { title: "Review supplier draft" } },
      })}
    />,
  );
  expect(screen.getByText("Review supplier draft")).toBeVisible();
});

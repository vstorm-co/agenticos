import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { DecidedApproval, PendingApproval } from "./approval-cards";
import type { MarkdownContentProps } from "@/components/chat/markdown-content";
import { MarkdownContent as RenderMarkdown } from "@/components/chat/markdown-content.impl";
import { getTable } from "@/lib/tables-api";
import type { ToolApproval } from "@/types/runs";
import type { TableRead } from "@/types/tables";

vi.mock("@/lib/answer-undo", () => ({ ANSWER_UNDO_MS: 0 }));
vi.mock("@/components/dashboard/agent-face", () => ({
  AgentFace: ({ agentId }: { agentId: string }) => <span>{`face ${agentId}`}</span>,
}));
vi.mock("@/components/runs/approval-delegate", () => ({ ApprovalDelegate: () => null }));
vi.mock("@/components/chat/markdown-content", () => ({
  MarkdownContent: (props: MarkdownContentProps) => <RenderMarkdown {...props} />,
}));
vi.mock("@/lib/mobile/haptics", () => ({ haptic: vi.fn() }));
vi.mock("@/lib/tables-api", () => ({ getTable: vi.fn(), getRecord: vi.fn() }));

function approval(overrides: Partial<ToolApproval> = {}): ToolApproval {
  return {
    id: "ap-1",
    run_id: "run-1",
    agent_id: "agent-1",
    agent_name: "Architect",
    tool_id: "write_memory",
    tool_args: { name: "MEMORY.md" },
    subagent_name: null,
    subagent_agent_id: null,
    status: "pending",
    decided_by_user_id: null,
    decided_at: null,
    decided_via: "click",
    note: null,
    created_at: null,
    ...overrides,
  } as ToolApproval;
}

function inIntl(node: React.ReactNode) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <ul>{node}</ul>
    </NextIntlClientProvider>,
  );
}

describe("PendingApproval - a request a person reads", () => {
  it("asks about an invitation in the words the chat uses, with who it goes to in view", async () => {
    const onDecide = vi.fn();
    inIntl(
      <QueryClientProvider client={new QueryClient()}>
        <PendingApproval
          approval={approval({
            tool_id: "agenticos_invite_member",
            platform_call: true,
            tool_args: { email: "nina@example.test", role: "viewer" },
          })}
          deciding={false}
          onDecide={onDecide}
        />
      </QueryClientProvider>,
    );

    expect(screen.getByText(messages.chat.approvals.invite.effect)).toBeVisible();
    expect(screen.getByText(/nina@/)).toHaveTextContent("nina@example.test");
    expect(screen.queryByRole("button", { name: /wants to/ })).toBeNull();
    await userEvent.click(
      screen.getByRole("button", { name: messages.chat.approvals.invite.approve }),
    );
    await waitFor(() => expect(onDecide).toHaveBeenCalledWith(true));
  });

  it("keeps the general request for a reader who may not see the arguments", () => {
    inIntl(
      <PendingApproval
        approval={approval({
          tool_id: "agenticos_invite_member",
          platform_call: true,
          content_hidden: true,
          tool_args: {},
        })}
        deciding={false}
        onDecide={vi.fn()}
      />,
    );
    expect(screen.getByRole("button", { name: /wants to/ })).toBeVisible();
  });

  it("unfolds a channel message and its destination safely from its request", async () => {
    const onDecide = vi.fn();
    inIntl(
      <PendingApproval
        approval={approval({
          tool_id: "send_chat_message",
          capability_tool_id: "send_chat_message",
          tool_args: {
            channel_id: "**channel-name**",
            text: "**Weekly report** · `ready`\n\n[Report](https://example.test/report) ![Preview](https://example.test/preview.png)",
          },
        })}
        deciding={false}
        onDecide={onDecide}
      />,
    );

    expect(screen.queryByRole("button", { name: "Details" })).not.toBeInTheDocument();
    const details = screen.getByRole("button", { name: /wants to/ });
    expect(details).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("Weekly report", { selector: "strong" })).toBeVisible();
    expect(screen.queryByText(/channel-name/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Reject" })).toBeVisible();

    details.focus();
    await userEvent.keyboard("{Enter}");

    expect(details).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByText("Weekly report", { selector: "strong" })).toBeVisible();
    expect(screen.getByText("ready", { selector: "code" })).toBeVisible();
    expect(screen.getByText("**channel-name**")).toBeVisible();
    expect(await screen.findByText("https://example.test/report")).toBeVisible();
    expect(screen.getByText("https://example.test/preview.png")).toBeVisible();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    await userEvent.click(details);
    expect(details).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("Weekly report", { selector: "strong" })).toBeVisible();
    expect(screen.queryByText(/channel-name/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(onDecide).toHaveBeenCalledWith(true));
  });

  it("keeps a channel message and its destination visible once when unfolded", async () => {
    inIntl(
      <PendingApproval
        approval={approval({
          tool_id: "send_chat_message",
          tool_args: {
            channel_id: "channel-name",
            text: "**Weekly report**",
            thread_id: "thread-1",
          },
        })}
        deciding={false}
        onDecide={vi.fn()}
      />,
    );

    expect(screen.getAllByText("Weekly report")).toHaveLength(1);
    expect(screen.queryByText("channel-name")).not.toBeInTheDocument();
    expect(screen.queryByText("thread-1")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /wants to/ }));
    expect(screen.getByText("thread-1")).toBeVisible();
    expect(screen.getAllByText("Weekly report")).toHaveLength(1);
    expect(screen.getAllByText("channel-name")).toHaveLength(1);
  });

  it("unfolds a call from its request, with no Details button", async () => {
    inIntl(
      <PendingApproval
        approval={approval({
          tool_id: "send_chat_message",
          tool_args: { channel_id: "channel-name", text: "Hi", thread_id: "thread-1" },
        })}
        deciding={false}
        onDecide={vi.fn()}
      />,
    );

    expect(screen.queryByRole("button", { name: "Details" })).not.toBeInTheDocument();
    expect(screen.queryByText("thread-1")).not.toBeInTheDocument();
    const request = screen.getByRole("button", { name: /wants to/ });
    await userEvent.click(request);
    expect(request).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("thread-1")).toBeVisible();
  });

  it("shows an operator's plan in the queue as its steps, and a call it covered as such", () => {
    inIntl(
      <PendingApproval
        approval={approval({
          tool_id: "agenticos_propose_plan",
          platform_call: true,
          tool_args: {
            plan: {
              title: "Vendor review",
              steps: [
                { kind: "routine", name: "Digest", operation: "new", tool: "create_routine" },
              ],
            },
          },
          context: { title: "Vendor review", steps: "1", covered_count: "0", covered: "" },
        })}
        deciding={false}
        onDecide={vi.fn()}
      />,
    );
    expect(screen.getByText("Vendor review")).toBeVisible();
    expect(screen.getByText("Asks again")).toBeVisible();

    inIntl(
      <DecidedApproval
        approval={approval({ status: "approved", decided_via: "plan", plan_approval_id: "ap-0" })}
        onOpenRun={vi.fn()}
      />,
    );
    expect(screen.getByText("approved with the plan")).toBeVisible();

    inIntl(
      <DecidedApproval
        approval={approval({
          status: "rejected",
          decided_via: "judge",
          decided_by_judge: "injection",
        })}
        onOpenRun={vi.fn()}
      />,
    );
    expect(screen.getByText("refused by the tool-call judge injection")).toBeVisible();
  });

  it("names the approval reviewer that decided a call, with no person", () => {
    inIntl(
      <DecidedApproval
        approval={approval({
          status: "approved",
          decided_via: "reviewer",
          decided_by_reviewer: "low-risk",
          decided_by_email: null,
        })}
        onOpenRun={vi.fn()}
      />,
    );
    expect(screen.getByText("approved by the reviewer low-risk")).toBeVisible();
  });

  it("says who wants to do what, and opens the run it belongs to", async () => {
    const onOpenRun = vi.fn();
    inIntl(
      <PendingApproval
        approval={approval()}
        deciding={false}
        onDecide={vi.fn()}
        onOpenRun={onOpenRun}
      />,
    );

    expect(screen.getByText("Architect")).toBeInTheDocument();
    // The catalog's words, read inside the sentence, and the telling argument.
    expect(screen.getByText("save to memory")).toBeInTheDocument();
    expect(screen.getByText("MEMORY.md")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Open the run/ }));

    expect(onOpenRun).toHaveBeenCalled();
  });

  it("names a delegate over the run's own agent, and an unnamed one as an agent", () => {
    inIntl(
      <>
        <PendingApproval
          approval={approval({ id: "a", subagent_name: "researcher" })}
          deciding={false}
          onDecide={vi.fn()}
          onOpenRun={vi.fn()}
        />
        <PendingApproval
          approval={approval({ id: "b", agent_name: null })}
          deciding={false}
          onDecide={vi.fn()}
          onOpenRun={vi.fn()}
        />
      </>,
    );

    expect(screen.getByText("researcher")).toBeInTheDocument();
    expect(screen.getByText("An agent")).toBeInTheDocument();
  });
});

describe("PendingApproval - decided with a swipe on a phone", () => {
  it.each([
    ["right", 200, true],
    ["left", -200, false],
  ])("decides on a swipe %s", async (_way, to, approved) => {
    const onDecide = vi.fn();
    inIntl(
      <PendingApproval
        approval={approval()}
        deciding={false}
        onDecide={onDecide}
        onOpenRun={vi.fn()}
      />,
    );
    const row = screen.getByText("MEMORY.md").closest("[class*=touch-pan-y]")!;
    fireEvent.pointerDown(row, { pointerId: 1, pointerType: "touch", clientX: 0, clientY: 0 });
    fireEvent.pointerMove(row, { pointerId: 1, pointerType: "touch", clientX: to, clientY: 0 });
    fireEvent.pointerUp(row, { pointerId: 1, pointerType: "touch" });

    await waitFor(() => expect(onDecide.mock.calls).toEqual([[approved]]));
  });
});

describe("PendingApproval - a call from an MCP server", () => {
  it("reads as the service and its action, with the arguments folded", async () => {
    inIntl(
      <PendingApproval
        approval={approval({
          agent_name: "AgenticOS",
          tool_id: "notion_notion-search",
          tool_args: { query: "what's new", page_url: "" },
        })}
        deciding={false}
        onDecide={vi.fn()}
        onOpenRun={vi.fn()}
      />,
    );

    expect(screen.getByText("search in Notion")).toBeInTheDocument();
    expect(screen.getByText("what's new")).toBeInTheDocument();
    expect(screen.queryByText("Page Url")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /wants to/ }));
    expect(screen.getByText("Query")).toBeInTheDocument();
    expect(screen.queryByText("Page Url")).toBeNull();
  });

  it("says whom the call is for", () => {
    inIntl(
      <PendingApproval
        approval={approval({ triggered_by_email: "ada@acme.test" } as Partial<ToolApproval>)}
        deciding={false}
        onDecide={vi.fn()}
        onOpenRun={vi.fn()}
      />,
    );
    expect(screen.getByText("On behalf of ada@acme.test")).toBeInTheDocument();
  });

  it("names the chat account, unverified, instead of the publisher's email", () => {
    inIntl(
      <PendingApproval
        approval={approval({
          triggered_by_email: null,
          asked_in_chat: { platform: "slack", name: "Ana", bot_name: "Support" },
        })}
        deciding={false}
        onDecide={vi.fn()}
        onOpenRun={vi.fn()}
      />,
    );
    expect(
      screen.getByText("Asked in Slack by Ana (unverified), through Support"),
    ).toBeInTheDocument();
    expect(screen.queryByText(/^On behalf of /)).toBeNull();
  });

  it("adds the masked number or username a customer is known by", () => {
    inIntl(
      <PendingApproval
        approval={approval({
          triggered_by_email: null,
          asked_in_chat: {
            platform: "whatsapp",
            name: "Ana",
            bot_name: "Support",
            handle: "+48 *** *** 800",
          },
        })}
        deciding={false}
        onDecide={vi.fn()}
        onOpenRun={vi.fn()}
      />,
    );
    expect(
      screen.getByText("Asked in WhatsApp by Ana (unverified, +48 *** *** 800), through Support"),
    ).toBeInTheDocument();
  });

  it("does not repeat a handle the name already is", () => {
    inIntl(
      <PendingApproval
        approval={approval({
          triggered_by_email: null,
          asked_in_chat: {
            platform: "whatsapp",
            name: "@•••• 1234",
            bot_name: "Support",
            handle: "•••• 1234",
          },
        })}
        deciding={false}
        onDecide={vi.fn()}
        onOpenRun={vi.fn()}
      />,
    );
    expect(
      screen.getByText("Asked in WhatsApp by @•••• 1234 (unverified), through Support"),
    ).toBeInTheDocument();
  });

  it("leaves the bot out when its binding is gone", () => {
    inIntl(
      <PendingApproval
        approval={approval({
          triggered_by_email: null,
          asked_in_chat: { platform: "telegram", name: "@ana", bot_name: null },
        })}
        deciding={false}
        onDecide={vi.fn()}
        onOpenRun={vi.fn()}
      />,
    );
    expect(screen.getByText("Asked in Telegram by @ana (unverified)")).toBeInTheDocument();
  });

  it("says which account the call acts as, where it names one", () => {
    inIntl(
      <PendingApproval
        approval={approval({ tool_id: "gmail_send", account: "Work" })}
        deciding={false}
        onDecide={vi.fn()}
        onOpenRun={vi.fn()}
      />,
    );
    expect(screen.getByText("Account: Work")).toBeInTheDocument();
  });

  it("names a table write's table and cells instead of leading with its id", async () => {
    const status = "e30bcc3d-2c44-4aae-86ff-cb149b75f8a1";
    const table = "638b016e-c0fd-4e4d-b916-c4810a49a54c";
    vi.mocked(getTable).mockResolvedValue({
      id: table,
      name: "hacker_news_table",
      columns: [
        {
          id: status,
          label: "status",
          type: "text",
          nullable: true,
          default: null,
          options: [],
          archived: false,
        },
      ],
    } as unknown as TableRead);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <NextIntlClientProvider locale="en" messages={messages}>
          <ul>
            <PendingApproval
              approval={approval({
                tool_id: "agenticos_update_virtual_table_record",
                tool_args: {
                  table_id: table,
                  record_id: "r1",
                  update: { expected_revision: 1, values: { [status]: "Not worth sharing" } },
                },
              })}
              deciding={false}
              onDecide={vi.fn()}
              onOpenRun={vi.fn()}
            />
          </ul>
        </NextIntlClientProvider>
      </QueryClientProvider>,
    );

    expect(await screen.findByRole("link", { name: "hacker_news_table" })).toBeVisible();
    expect(screen.getByText("Not worth sharing")).toBeVisible();
    expect(screen.queryByText(table)).toBeNull();
  });

  it.each([-1, 6, 0.5])(
    "keeps a pending invalid rating %s readable alongside other approvals",
    async (value) => {
      const tableId = "638b016e-c0fd-4e4d-b916-c4810a49a54c";
      vi.mocked(getTable).mockResolvedValue({
        id: tableId,
        name: "Ratings",
        description: null,
        visibility: "private",
        owner_user_id: null,
        schema_version: 1,
        archived_at: null,
        created_at: "2026-11-01T10:00:00Z",
        updated_at: null,
        can_edit: true,
        can_restore: false,
        can_manage: true,
        columns: [
          {
            id: "rating",
            label: "Rating",
            type: "rating",
            nullable: true,
            default: null,
            options: [],
            archived: false,
          },
        ],
      });
      render(
        <QueryClientProvider client={new QueryClient()}>
          <NextIntlClientProvider locale="en" messages={messages}>
            <ul>
              <PendingApproval
                approval={approval({
                  tool_id: "agenticos_add_virtual_table_record",
                  tool_args: { table_id: tableId, values: { rating: value } },
                })}
                deciding={false}
                onDecide={vi.fn()}
                onOpenRun={vi.fn()}
              />
              <PendingApproval
                approval={approval({ id: "other" })}
                deciding={false}
                onDecide={vi.fn()}
                onOpenRun={vi.fn()}
              />
            </ul>
          </NextIntlClientProvider>
        </QueryClientProvider>,
      );
      expect(await screen.findByRole("link", { name: "Ratings" })).toBeVisible();
      expect(screen.getByText(String(value))).toBeVisible();
      expect(screen.getByText("MEMORY.md")).toBeVisible();
      expect(screen.getAllByRole("button", { name: "Approve" })).toHaveLength(2);
    },
  );

  it("keeps a table write's target line for an approver who cannot read the table", async () => {
    const table = "638b016e-c0fd-4e4d-b916-c4810a49a54c";
    vi.mocked(getTable).mockRejectedValue(new Error("Forbidden"));
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <NextIntlClientProvider locale="en" messages={messages}>
          <ul>
            <PendingApproval
              approval={approval({
                tool_id: "agenticos_delete_virtual_table_record",
                tool_args: { table_id: table, record_id: "r1", expected_revision: 2 },
              })}
              deciding={false}
              onDecide={vi.fn()}
              onOpenRun={vi.fn()}
            />
          </ul>
        </NextIntlClientProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(getTable).toHaveBeenCalled());
    expect(await screen.findByText(table)).toBeVisible();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("has no telling line for a call with nothing to say", () => {
    inIntl(
      <PendingApproval
        approval={approval({ tool_args: {} })}
        deciding={false}
        onDecide={vi.fn()}
        onOpenRun={vi.fn()}
      />,
    );
    expect(screen.queryByText("MEMORY.md")).toBeNull();
  });
});

describe("DecidedApproval - a line of the record", () => {
  it.each([
    ["approved", "Approved"],
    ["expired", "Expired"],
  ] as const)("marks one %s as %s", (status, label) => {
    inIntl(<DecidedApproval approval={approval({ status })} onOpenRun={vi.fn()} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it("names the chat account, unverified, instead of the publisher's email", () => {
    inIntl(
      <DecidedApproval
        approval={approval({
          status: "approved",
          triggered_by_email: null,
          asked_in_chat: { platform: "slack", name: "Ana", bot_name: "Support" },
        })}
        onOpenRun={vi.fn()}
      />,
    );
    expect(
      screen.getByText("Asked in Slack by Ana (unverified), through Support"),
    ).toBeInTheDocument();
  });

  it("still says who it was for when a member asked", () => {
    inIntl(
      <DecidedApproval
        approval={approval({ status: "approved", triggered_by_email: "ada@acme.test" })}
        onOpenRun={vi.fn()}
      />,
    );
    expect(screen.getByText("On behalf of ada@acme.test")).toBeInTheDocument();
    expect(screen.queryByText(/Asked in/)).toBeNull();
  });

  it("keeps the account on the record", () => {
    inIntl(
      <DecidedApproval
        approval={approval({ status: "rejected", account: "Work" })}
        onOpenRun={vi.fn()}
      />,
    );
    expect(screen.getByText("Account: Work")).toBeInTheDocument();
  });
});

describe("PendingApproval - a fact somebody's run would share", () => {
  const share = {
    tool_id: "share_memory",
    capability_tool_id: "share_memory",
    tool_args: { claim_id: "c-1", to: "organization" },
  };

  it("leads with the fact and who would read it", () => {
    inIntl(
      <PendingApproval
        approval={approval({
          ...share,
          context: { claim: "The Acme renewal is due in March", audience: "organization" },
        })}
        deciding={false}
        onDecide={vi.fn()}
        onOpenRun={vi.fn()}
      />,
    );

    expect(
      screen.getByText("Share with the whole organization: “The Acme renewal is due in March”"),
    ).toBeInTheDocument();
  });

  it("says why the fact is missing for a reader who may not see the run", () => {
    inIntl(
      <PendingApproval
        approval={approval({
          ...share,
          context: { audience: "project" },
          content_hidden: true,
        })}
        deciding={false}
        onDecide={vi.fn()}
        onOpenRun={vi.fn()}
      />,
    );

    expect(
      screen.getByText(
        "What this call quotes from its run is shown only to people who can see that run.",
      ),
    ).toBeInTheDocument();
  });
});

it("offers rejection but not approval when the reader cannot see what the call quotes", async () => {
  const onDecide = vi.fn();
  inIntl(
    <PendingApproval
      approval={approval({
        tool_id: "share_memory",
        capability_tool_id: "share_memory",
        tool_args: { claim_id: "c-1", to: "organization" },
        context: { audience: "organization" },
        content_hidden: true,
        always_asks: true,
      })}
      deciding={false}
      onDecide={onDecide}
      onOpenRun={vi.fn()}
    />,
  );

  expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull();
  expect(
    screen.getByText("Only somebody who can see the run can approve this. You can reject it."),
  ).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Reject" }));
  await waitFor(() => expect(onDecide).toHaveBeenCalledWith(false));
});

it("includes a tool rejection comment in the decision and its history", async () => {
  const onDecide = vi.fn();
  const note = "Remove the link";
  const { unmount } = inIntl(
    <PendingApproval
      approval={approval()}
      deciding={false}
      onDecide={onDecide}
      onOpenRun={vi.fn()}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Reject with feedback" }));
  const field = screen.getByRole("textbox", { name: "Feedback" });
  for (const clientX of [200, -200]) {
    fireEvent.pointerDown(field, { pointerId: 1, pointerType: "touch", clientX: 0, clientY: 0 });
    fireEvent.pointerMove(field, { pointerId: 1, pointerType: "touch", clientX, clientY: 0 });
    fireEvent.pointerUp(field, { pointerId: 1, pointerType: "touch" });
  }
  expect(onDecide).not.toHaveBeenCalled();
  await userEvent.type(field, note);
  await userEvent.click(screen.getByRole("button", { name: "Reject and send feedback" }));
  await waitFor(() => expect(onDecide).toHaveBeenCalledWith(false, note));

  unmount();
  inIntl(<DecidedApproval approval={approval({ status: "rejected", note })} onOpenRun={vi.fn()} />);
  expect(screen.getByText(note)).toBeVisible();
});

it("words a correction by the fact before and after it", () => {
  inIntl(
    <PendingApproval
      approval={approval({
        tool_id: "correct_memory",
        capability_tool_id: "correct_memory",
        tool_args: { claim_id: "c-1", statement: "Office closes at five" },
        context: { before: "Office closes at six", after: "Office closes at five" },
      })}
      deciding={false}
      onDecide={vi.fn()}
      onOpenRun={vi.fn()}
    />,
  );

  expect(
    screen.getByText("Correct “Office closes at six” to “Office closes at five”"),
  ).toBeInTheDocument();
});

it("offers rejection but not approval on a platform call that runs as somebody else", async () => {
  const onDecide = vi.fn();
  inIntl(
    <PendingApproval
      approval={approval({
        tool_id: "agenticos_accept_improvement",
        tool_args: { publish: true },
        always_asks: true,
        may_approve: false,
      })}
      deciding={false}
      onDecide={onDecide}
      onOpenRun={vi.fn()}
    />,
  );

  expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull();
  expect(
    screen.getByText("Only the person this run acts for can approve this. You can reject it."),
  ).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Reject" }));
  await waitFor(() => expect(onDecide).toHaveBeenCalledWith(false));
});

it("explains the application administration requirement for deployment changes", () => {
  inIntl(
    <PendingApproval
      approval={approval({
        tool_id: "agenticos_change_deployment",
        always_asks: true,
        may_approve: false,
      })}
      deciding={false}
      onDecide={vi.fn()}
      onOpenRun={vi.fn()}
    />,
  );
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  expect(
    screen.getByText(
      "Only the person this run acts for, signed in as a deployment admin, can approve this. You can reject it.",
    ),
  ).toBeInTheDocument();
});

describe("PendingApproval - what somebody needs before they answer", () => {
  const EMAIL = {
    tool_id: "send_email",
    tool_args: { to: "supplier@acme.test", subject: "Order 12", body: "We accept the new price." },
  };

  function card(overrides: Partial<ToolApproval> = {}) {
    return inIntl(
      <PendingApproval
        approval={approval({ ...EMAIL, ...overrides })}
        deciding={false}
        onDecide={vi.fn()}
      />,
    );
  }

  it("shows the recipient, the subject and the text before the answers", () => {
    card();

    const body = screen.getByText("We accept the new price.");
    expect(body).toBeVisible();
    expect(screen.getByText("supplier@acme.test")).toBeVisible();
    expect(screen.getByText("Order 12")).toBeVisible();
    expect(
      body.compareDocumentPosition(screen.getByRole("button", { name: "Approve" })) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Show all text/ })).toBeNull();
  });

  it("does not say the text twice when it is all the call carries", () => {
    card({ tool_id: "post_note", tool_args: { text: "Only this" } });

    expect(screen.getAllByText("Only this")).toHaveLength(1);
  });

  it.each([
    ["approvers", "Anyone who may decide approvals can approve this."],
    ["person", "Only you can approve this."],
    [
      "person_or_approvers",
      "The person it acts for, or anyone who may decide approvals, can approve this.",
    ],
  ] as const)("says who may approve a call for %s", (approvable_by, sentence) => {
    card({ approvable_by, may_approve: true });

    expect(screen.getByText(sentence)).toBeVisible();
  });

  it("leaves who may approve to the refusal when the reader may not", () => {
    card({ approvable_by: "person", may_approve: false, platform_call: true });

    expect(screen.queryByText("Only you can approve this.")).toBeNull();
    expect(screen.getByText(/Only the person this run acts for/)).toBeVisible();
  });

  it("says what happens when nobody decides", () => {
    const { unmount } = card({ expires_at: "2026-12-04T09:00:00Z" });
    expect(
      screen.getByText(/If nobody decides by .*2026.*, the call is not made and the run ends\./),
    ).toBeVisible();
    unmount();

    card({ expires_at: "2026-12-04T09:00:00Z", mcp_app_tool_call_id: "call-1" });
    expect(screen.getByText(/the action is not performed\./)).toBeVisible();
  });
});

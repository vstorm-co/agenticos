import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { UserPlus } from "lucide-react";
import { beforeEach, expect, it, vi } from "vitest";

import type { Suggestion } from "@/lib/suggestions-api";
import type { ToolApproval } from "@/types/runs";
import { InboxStack, type StackedInbox } from "./inbox-stack";

const decide = vi.hoisted(() => vi.fn());
const actions = vi.hoisted(() => ({ take: vi.fn(), notNow: vi.fn() }));
vi.mock("@/hooks/use-runs", () => ({
  useDecideApproval: () => ({ mutate: decide, isPending: false }),
}));
vi.mock("@/hooks/use-workflow-approvals", () => ({
  useDecideWorkflowApproval: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));
vi.mock("@/components/chat/approval-subject", () => ({
  ApprovalSubject: ({ action }: { action: { args: { email: string } } }) => (
    <p>{action.args.email}</p>
  ),
}));
vi.mock("@/components/chat/suggestion-actions", async (original) => ({
  ...(await original<object>()),
  useSuggestionSource: () => ({ sourceOf: () => ({ name: "Notion" }) }),
  useSuggestionActions: () => ({ ...actions, dialog: null }),
  SuggestionMark: () => null,
}));

const later = vi.fn();
vi.mock("@/components/inbox/setup-steps", () => ({
  useSetupLaterLabel: () => "Remind me tomorrow",
  SetupAction: ({ step }: { step: { href: string } }) => <a href={step.href}>Go</a>,
}));

const invite = (id: string, extra: Partial<ToolApproval> = {}) =>
  ({
    id,
    tool_id: "agenticos_invite_member",
    tool_args: { email: `${id}@example.com`, role: "viewer" },
    platform_call: true,
    agent_id: "a",
    agent_name: "AgenticOS",
    ...extra,
  }) as ToolApproval;
const suggestion = (id: string, urgent = false) =>
  ({
    id,
    title: `Topic ${id}`,
    detail: null,
    kind: "finding",
    status: "open",
    urgent,
    payload: {},
    created_at: "2026-11-19T09:00:00Z",
  }) as Suggestion;
const show = (inbox: Partial<StackedInbox>, total: number) =>
  render(
    <InboxStack
      total={total}
      inbox={{
        questions: [],
        workflowQuestions: [],
        steps: [],
        tools: [],
        suggestions: [],
        setup: [],
        ...inbox,
      }}
    />,
  );

beforeEach(() => vi.clearAllMocks());

it("asks about one thing at a time in the approval card's words, and records the answer", async () => {
  show({ tools: [invite("nina"), invite("piotr")] }, 2);
  expect(
    screen.getByRole("heading", { name: "Invite this person to the organization?" }),
  ).toBeVisible();
  expect(screen.getByText("nina@example.com")).toBeVisible();
  expect(screen.queryByText("piotr@example.com")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Invite" }));
  expect(decide).toHaveBeenCalledExactlyOnceWith({ id: "nina", approved: true });
});

it("decides nothing on Later: the card goes to the back and comes round again", async () => {
  show({ tools: [invite("nina"), invite("piotr")] }, 2);
  await userEvent.click(screen.getByRole("button", { name: "Later" }));
  expect(screen.getByText("piotr@example.com")).toBeVisible();
  expect(screen.getByRole("progressbar", { name: "Item 2 of 2" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Later" }));
  expect(screen.getByText("nina@example.com")).toBeVisible();
  expect(decide).not.toHaveBeenCalled();
});

it.each([
  { may_approve: false },
  { always_asks: true, content_hidden: true },
] satisfies Partial<ToolApproval>[])("offers no approval to who may not give it: %o", (extra) => {
  show({ tools: [invite("nina", extra)] }, 1);
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Later" })).toBeNull();
});

it("puts what a run waits on before suggestions, and the urgent of those first", async () => {
  show(
    { tools: [invite("nina")], suggestions: [suggestion("calm"), suggestion("urgent", true)] },
    3,
  );
  expect(screen.getByText("nina@example.com")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Later" }));
  expect(screen.getByRole("heading", { name: "Topic urgent" })).toBeVisible();
});

it("ends the stack with a setup step, put off until its reminder rather than to the back", async () => {
  const step = {
    id: "team",
    title: "Invite your team",
    icon: UserPlus,
    href: "/orgs/o/members",
    later,
  } as const;
  show({ setup: [step] }, 1);
  expect(screen.getByRole("heading", { name: "Invite your team" })).toBeVisible();
  expect(screen.getByRole("link")).toHaveAttribute("href", step.href);
  await userEvent.click(screen.getByRole("button", { name: "Remind me tomorrow" }));
  expect(later).toHaveBeenCalledOnce();
});

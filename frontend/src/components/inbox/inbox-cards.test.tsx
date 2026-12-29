import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { UserPlus } from "lucide-react";
import { beforeEach, expect, it, vi } from "vitest";

import type { Suggestion } from "@/lib/suggestions-api";
import type { ToolApproval } from "@/types/runs";
import { InboxCards, type InboxQueues } from "./inbox-cards";

const decide = vi.hoisted(() => vi.fn());
const actions = vi.hoisted(() => ({ take: vi.fn(), notNow: vi.fn() }));
vi.mock("@/lib/answer-undo", () => ({ ANSWER_UNDO_MS: 0 }));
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
const show = (inbox: Partial<InboxQueues>) =>
  render(
    <InboxCards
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

it("asks about everything that waits in the approval card's words, and records the answer", async () => {
  show({ tools: [invite("nina"), invite("piotr")] });
  expect(
    screen.getAllByRole("heading", { name: "Invite this person to the organization?" }),
  ).toHaveLength(2);
  expect(screen.getByText("nina@example.com")).toBeVisible();
  expect(screen.getByText("piotr@example.com")).toBeVisible();
  await userEvent.click(screen.getAllByRole("button", { name: "Invite" })[1]!);
  await waitFor(() =>
    expect(decide).toHaveBeenCalledExactlyOnceWith({ id: "piotr", approved: true }),
  );
});

it("records a refusal", async () => {
  show({ tools: [invite("nina")] });
  await userEvent.click(screen.getByRole("button", { name: "Don’t invite" }));
  await waitFor(() =>
    expect(decide).toHaveBeenCalledExactlyOnceWith({ id: "nina", approved: false }),
  );
});

it.each([
  { may_approve: false },
  { always_asks: true, content_hidden: true },
] satisfies Partial<ToolApproval>[])("offers no approval to who may not give it: %o", (extra) => {
  show({ tools: [invite("nina", extra)] });
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
});

it("puts what a run waits on before suggestions, and the urgent of those first", () => {
  show({ tools: [invite("nina")], suggestions: [suggestion("calm"), suggestion("urgent", true)] });
  expect(screen.getAllByRole("heading").map((heading) => heading.textContent)).toEqual([
    "Invite this person to the organization?",
    "Topic urgent",
    "Topic calm",
  ]);
});

it("takes a suggestion or puts it off from its own card", async () => {
  const item = suggestion("one");
  show({ suggestions: [item] });
  await userEvent.click(screen.getByRole("button", { name: "Not now" }));
  expect(actions.notNow).toHaveBeenCalledExactlyOnceWith(item);
});

it("ends with a setup step, put off until its reminder", async () => {
  const step = {
    id: "team",
    title: "Invite your team",
    icon: UserPlus,
    href: "/orgs/o/members",
    later,
  } as const;
  show({ setup: [step] });
  expect(screen.getByRole("heading", { name: "Invite your team" })).toBeVisible();
  expect(screen.getByRole("link")).toHaveAttribute("href", step.href);
  await userEvent.click(screen.getByRole("button", { name: "Remind me tomorrow" }));
  expect(later).toHaveBeenCalledOnce();
});

it("answers a card swiped aside: right approves, left rejects, and only rejects what it may not approve", async () => {
  const swipe = (name: string, to: number) => {
    const card = screen
      .getByText(name)
      .closest("li")!
      .querySelector("[data-held-row] > div > div")!;
    const row = card.querySelector(".touch-pan-y") ?? card;
    fireEvent.pointerDown(row, { pointerId: 1, pointerType: "touch", clientX: 0, clientY: 0 });
    fireEvent.pointerMove(row, { pointerId: 1, pointerType: "touch", clientX: to, clientY: 0 });
    fireEvent.pointerUp(row, { pointerId: 1, pointerType: "touch" });
  };
  show({ tools: [invite("ann"), invite("bob"), invite("cat", { may_approve: false })] });
  swipe("ann@example.com", 160);
  await waitFor(() => expect(decide).toHaveBeenCalledWith({ id: "ann", approved: true }));
  swipe("bob@example.com", -160);
  await waitFor(() => expect(decide).toHaveBeenCalledWith({ id: "bob", approved: false }));
  swipe("cat@example.com", 160);
  expect(decide).toHaveBeenCalledTimes(2);
});

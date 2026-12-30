import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { ToolApproval } from "@/types/runs";
import type { WorkflowApprovalRead } from "@/lib/workflows/types";
import type { Suggestion } from "@/lib/suggestions-api";
import { ChatHomeInbox, TURN_MS } from "./chat-home-inbox";

const state = vi.hoisted(() => ({
  items: [] as Suggestion[],
  loading: false,
  error: null as Error | null,
  pending: 0,
  tools: [] as Pick<ToolApproval, "id" | "run_id" | "agent_name" | "subagent_name" | "tool_id">[],
  steps: [] as Pick<WorkflowApprovalRead, "id" | "title" | "workflow_name">[],
  decidesAll: true,
  pendingError: null as Error | null,
  refetch: vi.fn(),
  refetchPending: vi.fn(),
  take: vi.fn(),
  notNow: vi.fn(),
}));
vi.mock("@/hooks/use-suggestions", () => ({
  useSuggestions: () => ({
    suggestions: state.items,
    isLoading: state.loading,
    error: state.error,
    refetch: state.refetch,
  }),
}));
vi.mock("@/hooks/use-pending-approvals", () => ({
  usePendingApprovals: () => ({
    count: state.pending,
    tools: state.tools,
    steps: state.steps,
    decidesAll: state.decidesAll,
    isLoading: false,
    error: state.pendingError,
    refetch: state.refetchPending,
  }),
}));
const setup = vi.hoisted(() => ({
  steps: [] as { id: string; title: string; icon: () => null; href: string; later: () => void }[],
}));
vi.mock("@/components/inbox/setup-steps", () => ({
  useSetupSteps: () => setup.steps,
  useSetupLaterLabel: () => "Remind me tomorrow",
  SetupAction: ({ step }: { step: { href: string } }) => <a href={step.href}>Go</a>,
}));
vi.mock("./suggestion-actions", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./suggestion-actions")>()),
  useSuggestionSource: () => ({ sourceOf: () => ({ name: "Notion" }) }),
  useSuggestionActions: () => ({ take: state.take, notNow: state.notNow, dialog: null }),
  SuggestionMark: ({ suggestion }: { suggestion: Suggestion }) => (
    <span>{String(suggestion.payload.server)}</span>
  ),
}));
beforeEach(() => {
  setup.steps = [];
  state.items = [];
  state.loading = false;
  state.error = null;
  state.pending = 0;
  state.tools = [];
  state.steps = [];
  state.decidesAll = true;
  state.pendingError = null;
  vi.clearAllMocks();
});
const suggestion = (id: string, urgent = false): Suggestion => ({
  id,
  title: `Topic ${id}`,
  detail: "A summary",
  kind: "finding",
  status: "open",
  urgent,
  payload: { server: "notion" },
  created_at: "2026-11-19T09:00:00Z",
});

const tool = {
  id: "t1",
  run_id: "run 1",
  agent_name: "Release assistant",
  subagent_name: "QA agent",
  tool_id: "send_channel_message",
};
const track = () => screen.getByRole("list");
const entries = () => within(track()).getAllByRole("listitem");

it("lines up approvals before suggestions in one sideways track with a counter", () => {
  state.items = [
    suggestion("a"),
    { ...suggestion("urgent", true), created_at: "2026-11-18T09:00:00Z" },
  ];
  state.pending = 2;
  state.tools = [tool];
  state.steps = [{ id: "s1", workflow_name: "Publishing", title: "Check the summary" }];
  render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(screen.getByRole("region", { name: "Inbox" })).toContainElement(track());
  expect(entries().map((entry) => entry.getAttribute("aria-label"))).toEqual([
    "Item 1 of 4",
    "Item 2 of 4",
    "Item 3 of 4",
    "Item 4 of 4",
  ]);
  const [step, call, urgent, regular] = entries();
  expect(step).toHaveTextContent("Publishing");
  expect(step).toHaveTextContent("Check the summary");
  expect(call).toHaveTextContent("QA agent");
  expect(call).toHaveTextContent("Send channel message");
  expect(urgent).toHaveTextContent("Topic urgent");
  expect(within(urgent!).getByText("Urgent")).toBeVisible();
  expect(regular).toHaveTextContent("Topic a");
  expect(screen.getByText("1 / 4")).toBeVisible();
});

it("sends an approval to where its arguments are shown before deciding", () => {
  state.pending = 1;
  state.tools = [tool];
  const { unmount } = render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(screen.getByRole("link", { name: "Review" })).toHaveAttribute(
    "href",
    "/runs?tab=approvals&run=run%201",
  );
  unmount();
  state.decidesAll = false;
  render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(screen.getByRole("link", { name: "Review" })).toHaveAttribute("href", "/inbox");
  expect(screen.queryByText("1 / 1")).not.toBeInTheDocument();
});

it("offers at most three suggestions, the ones that cannot wait first", () => {
  state.items = [
    ...Array.from({ length: 5 }, (_, index) => ({
      ...suggestion(String(index)),
      created_at: `2026-11-20T0${index}:00:00Z`,
    })),
    { ...suggestion("older-priority", true), created_at: "2026-11-18T09:00:00Z" },
    suggestion("newer-priority", true),
  ];
  render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(entries().map((entry) => within(entry).getAllByRole("button")[0]?.textContent)).toEqual([
    expect.stringContaining("Topic newer-priority"),
    expect.stringContaining("Topic older-priority"),
    expect.stringContaining("Topic 4"),
  ]);
});

it("decides a suggestion in place and asks about it in the chat from its title", async () => {
  state.items = [{ ...suggestion("latest"), created_at: "2026-11-20T10:15:00Z" }];
  const discuss = vi.fn();
  render(<ChatHomeInbox agentId={null} onDiscuss={discuss} />);
  const [entry] = entries();
  expect(within(entry!).getByText(/^Notion · /)).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(state.take).toHaveBeenCalledExactlyOnceWith(state.items[0]);
  await userEvent.click(screen.getByRole("button", { name: "Not now" }));
  expect(state.notNow).toHaveBeenCalledExactlyOnceWith(state.items[0]);
  expect(discuss).not.toHaveBeenCalled();
  await userEvent.click(within(entry!).getByRole("button", { name: /Topic latest/ }));
  expect(discuss).toHaveBeenCalledExactlyOnceWith(
    "Help me handle this finding and identify the next steps: Topic latest\n\nA summary",
  );
});

it("leaves only the shown item's buttons in reach", () => {
  state.items = [suggestion("a"), suggestion("b")];
  render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  const piles = () =>
    screen
      .getAllByRole("button", { name: "Done", hidden: true })
      .map((button) => button.parentElement?.hasAttribute("inert"));
  expect(piles()).toEqual([false, true]);
  const track = screen.getByRole("list");
  Object.defineProperty(track, "clientWidth", { value: 200 });
  track.scrollLeft = 200;
  fireEvent.scroll(track);
  expect(piles()).toEqual([true, false]);
});

it("prefills the generated actionable request when the title is chosen", async () => {
  state.items = [
    {
      ...suggestion("prepared"),
      payload: { chat_prompt: "Set up a weekday morning report from the sales table." },
    },
  ];
  const discuss = vi.fn();
  render(<ChatHomeInbox agentId={null} onDiscuss={discuss} />);
  await userEvent.click(screen.getByRole("button", { name: /Topic prepared/ }));
  expect(discuss).toHaveBeenCalledExactlyOnceWith(
    "Set up a weekday morning report from the sales table.",
  );
});

it("does not turn a failed read into an empty inbox and retries both reads", async () => {
  state.pendingError = new Error("offline");
  render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(screen.getByRole("status")).toHaveTextContent("Your inbox could not be loaded.");
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.refetch).toHaveBeenCalledOnce();
  expect(state.refetchPending).toHaveBeenCalledOnce();
});

it("holds the line with a skeleton while loading and reserves it when empty", () => {
  state.loading = true;
  const { container, rerender } = render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(screen.getByRole("region", { name: "Inbox" })).toHaveAttribute("aria-busy", "true");
  expect(screen.queryByRole("list")).not.toBeInTheDocument();
  state.loading = false;
  rerender(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(screen.queryByRole("region", { name: "Inbox" })).not.toBeInTheDocument();
  expect(container.querySelector("[data-chat-home-inbox][data-empty]")).toBeInTheDocument();
  state.items = [suggestion("new")];
  rerender(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(screen.getByRole("region", { name: "Inbox" })).toHaveAttribute("aria-busy", "false");
  expect(container.querySelector("[data-empty]")).not.toBeInTheDocument();
});

it("keeps cached items visible when a background refresh fails, with a retry", async () => {
  state.items = [suggestion("cached")];
  state.error = new Error("offline");
  render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(screen.getByRole("button", { name: /Topic cached/ })).toBeVisible();
  await userEvent.click(
    screen.getByRole("button", {
      name: "Could not refresh your inbox. Showing the last loaded items. Retry",
    }),
  );
  expect(state.refetch).toHaveBeenCalledOnce();
  expect(state.refetchPending).toHaveBeenCalledOnce();
});

it("moves the counter as the track is scrolled to the next item", () => {
  state.items = [suggestion("a"), suggestion("b")];
  render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  const list = track();
  Object.defineProperty(list, "clientWidth", { value: 300 });
  expect(list.closest("[data-no-edge-swipe]")).not.toBeNull();
  list.scrollLeft = 300;
  fireEvent.scroll(list);
  expect(screen.getByText("2 / 2")).toBeVisible();
  // WebKit can report positions outside the track during elastic scrolling.
  list.scrollLeft = 480;
  fireEvent.scroll(list);
  expect(screen.getByText("2 / 2")).toBeVisible();
  list.scrollLeft = -180;
  fireEvent.scroll(list);
  expect(screen.getByText("1 / 2")).toBeVisible();
  list.style.direction = "rtl";
  list.scrollLeft = -300;
  fireEvent.scroll(list);
  expect(screen.getByText("2 / 2")).toBeVisible();
});

it("turns the track one whole item with the arrows, each disabled at its end", async () => {
  state.items = [suggestion("a"), suggestion("b")];
  render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  const list = track();
  Object.defineProperty(list, "clientWidth", { value: 300 });
  const scrollBy = vi.fn();
  list.scrollBy = scrollBy;
  expect(screen.getByRole("button", { name: "Previous item" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Next item" }));
  expect(scrollBy).toHaveBeenCalledExactlyOnceWith({ left: 300 });
  list.scrollLeft = 300;
  fireEvent.scroll(list);
  expect(screen.getByRole("button", { name: "Next item" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Previous item" }));
  expect(scrollBy).toHaveBeenLastCalledWith({ left: -300 });
});

it("turns to the next item by itself, waits under a pointer and stops once turned by hand", () => {
  vi.useFakeTimers();
  try {
    state.items = [suggestion("a"), suggestion("b")];
    render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
    const list = track();
    const line = list.closest("section")!;
    Object.defineProperty(list, "clientWidth", { value: 300 });
    const scrollTo = vi.fn(({ left }: { left: number }) => {
      list.scrollLeft = left;
      fireEvent.scroll(list);
    });
    list.scrollTo = scrollTo as never;
    const wait = () => act(() => void vi.advanceTimersByTime(TURN_MS));
    wait();
    expect(screen.getByText("2 / 2")).toBeVisible();
    wait();
    expect(screen.getByText("1 / 2")).toBeVisible();

    fireEvent.pointerEnter(line);
    fireEvent.focus(line);
    wait();
    expect(scrollTo).toHaveBeenCalledTimes(2);
    fireEvent.blur(line);
    fireEvent.pointerLeave(line);
    list.style.direction = "rtl";
    wait();
    expect(scrollTo).toHaveBeenLastCalledWith({ left: -300 });

    vi.spyOn(document, "hidden", "get").mockReturnValueOnce(true);
    wait();
    expect(scrollTo).toHaveBeenCalledTimes(3);

    fireEvent.touchMove(list);
    fireEvent.wheel(list);
    wait();
    wait();
    expect(scrollTo).toHaveBeenCalledTimes(3);
  } finally {
    vi.useRealTimers();
  }
});

it("offers no arrows for a single item", () => {
  state.items = [suggestion("only")];
  render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "Next item" })).not.toBeInTheDocument();
});

it("ends with the one next setup step, leaving the model and the first task to this page", async () => {
  const later = vi.fn();
  const step = (id: string) => ({
    id,
    title: `Step ${id}`,
    icon: () => null,
    href: `/${id}`,
    later,
  });
  setup.steps = [step("task"), step("connect"), step("team")];
  state.items = [suggestion("a")];
  render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(entries()).toHaveLength(2);
  expect(entries()[1]).toHaveTextContent("Step connect");
  await userEvent.click(screen.getByRole("button", { name: "Remind me tomorrow" }));
  expect(later).toHaveBeenCalledOnce();
});

it("marks a line that holds a setup step alone, which a phone gives up for the starters", () => {
  setup.steps = [
    { id: "connect", title: "Step connect", icon: () => null, href: "/", later: vi.fn() },
  ];
  const line = () => document.querySelector("[data-chat-home-inbox]");
  const { rerender } = render(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(line()).toHaveAttribute("data-setup-only");
  state.items = [suggestion("a")];
  rerender(<ChatHomeInbox agentId={null} onDiscuss={vi.fn()} />);
  expect(line()).not.toHaveAttribute("data-setup-only");
});

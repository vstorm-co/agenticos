import type { ReactNode } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { InboxPage } from "./inbox-page";
import type { Notification } from "@/lib/notifications-api";
import type { ToolApproval } from "@/types/runs";
import type { Suggestion } from "@/lib/suggestions-api";
import type { WaitingChatQuestion } from "@/lib/chat-questions-api";
import type { WaitingWorkflowQuestion, WorkflowApprovalRead } from "@/lib/workflows/types";

/**
 * The inbox (#2301): what waits, narrowed by where it came from, and what was
 * already answered - with a declined one brought back.
 */

const state = vi.hoisted(() => ({
  open: [] as Suggestion[],
  loading: false,
  error: null as Error | null,
  refetch: vi.fn(),
  history: [] as Suggestion[],
  restore: vi.fn(),
  shown: [] as Suggestion[],
  filter: null as string | null,
  push: vi.fn(),
}));
const toastSuccess = vi.hoisted(() => vi.fn());
const toastError = vi.hoisted(() => vi.fn());
const decideTool = vi.hoisted(() => vi.fn());
const decideStep = vi.hoisted(() => vi.fn());

vi.mock("@/lib/answer-undo", () => ({ ANSWER_UNDO_MS: 0 }));
const inbox = vi.hoisted(() => {
  const part = () => ({
    notifications: [] as Notification[],
    isLoading: false,
    error: null as string | null,
    hasMore: false,
    isLoadingMore: false,
    loadMore: vi.fn(),
    refetch: vi.fn(),
    markRead: vi.fn().mockResolvedValue(undefined),
    markAllRead: vi.fn().mockResolvedValue(undefined),
  });
  return { part, parts: { waiting: part(), news: part(), done: part() }, unread: 0 };
});
const markElsewhere = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-notifications", () => ({
  useNotificationInbox: (_enabled: boolean, name: "waiting" | "news" | "done") => inbox.parts[name],
  useUnreadNotificationCount: () => ({ count: inbox.unread }),
}));
vi.mock("@/lib/notifications-api", () => ({ markAllNotificationsRead: markElsewhere }));
const client = vi.hoisted(() => ({ invalidateQueries: vi.fn() }));
vi.mock("@tanstack/react-query", async (original) => ({
  ...(await original<object>()),
  useQueryClient: () => client,
}));
vi.mock("./notification-rows", () => ({
  WaitingNotifications: ({ items }: { items: Notification[] }) =>
    items.map((each) => <p key={each.id}>waits: {each.summary}</p>),
  NewsRows: ({ items }: { items: Notification[] }) =>
    items.map((each) => <p key={each.id}>news: {each.summary}</p>),
  NewsRow: ({ item: each }: { item: Notification }) => <p>read: {each.summary}</p>,
}));
vi.mock("@/hooks/use-suggestions", () => ({
  useSuggestions: () => ({
    suggestions: state.open,
    isLoading: state.loading,
    error: state.error,
    refetch: state.refetch,
  }),
  useSuggestionHistory: () => ({
    history: state.history,
    restore: state.restore,
    isLoading: state.loading,
    error: state.error,
    refetch: state.refetch,
  }),
}));
const pending = vi.hoisted(() => ({
  tools: [] as Pick<
    ToolApproval,
    | "id"
    | "tool_id"
    | "agent_name"
    | "tool_args"
    | "capability_tool_id"
    | "context"
    | "content_hidden"
  >[],
  steps: [] as (Pick<WorkflowApprovalRead, "id" | "title" | "workflow_name"> &
    Partial<WorkflowApprovalRead>)[],
  count: 0,
  decidesAll: true,
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
}));
vi.mock("@/hooks/use-pending-approvals", () => ({
  usePendingApprovals: () => ({
    ...pending,
    tools: pending.tools.map((tool) => ({
      agent_id: "agent-1",
      run_id: "run-1",
      subagent_name: null,
      subagent_agent_id: null,
      ...tool,
    })),
    steps: pending.steps.map((step) => ({
      workflow_id: "workflow-1",
      workflow_run_id: "workflow-run-1",
      details: null,
      created_at: "2026-10-23T06:00:00Z",
      expires_at: null,
      approver_user_ids: [],
      proposal: null,
      choices: [],
      ...step,
    })),
  }),
}));
vi.mock("@/hooks/use-runs", () => ({
  useDecideApproval: () => ({ mutate: decideTool, isPending: false }),
}));
vi.mock("@/hooks/use-workflow-approvals", () => ({
  useDecideWorkflowApproval: () => ({ mutate: decideStep, isPending: false }),
}));
vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));
vi.mock("@/components/runs/approval-delegate", () => ({ ApprovalDelegate: () => null }));
const questions = vi.hoisted(() => ({
  items: [] as WaitingChatQuestion[],
  count: 0,
  error: null as Error | null,
  isLoading: false,
  hasNextPage: false,
  isFetching: false,
  fetchNextPage: vi.fn(),
  refetch: vi.fn(),
}));
vi.mock("@/hooks/use-waiting-chat-questions", () => ({ useWaitingChatQuestions: () => questions }));
const workflowQuestions = vi.hoisted(() => ({
  items: [] as WaitingWorkflowQuestion[],
  count: 0,
  error: null as Error | null,
  isLoading: false,
  hasNextPage: false,
  isFetching: false,
  fetchNextPage: vi.fn(),
  refetch: vi.fn(),
}));
vi.mock("@/hooks/use-waiting-workflow-questions", () => ({
  useWaitingWorkflowQuestions: () => workflowQuestions,
}));
vi.mock("@/components/assistant/your-suggestions", () => ({
  YourSuggestions: () => <section aria-label="Personal suggestion preferences" />,
}));
vi.mock("./suggestion-rows", () => ({
  SuggestionRows: ({ items }: { items: Suggestion[] }) => {
    state.shown = items;
    return <div data-testid="rows" />;
  },
}));
const setup = vi.hoisted(() => ({ steps: [] as { id: string; title: string }[] }));
vi.mock("./setup-steps", () => ({
  useSetupSteps: () => setup.steps,
  SetupRows: ({ steps }: { steps: { title: string }[] }) => (
    <p>{steps.map((step) => step.title).join(", ")}</p>
  ),
}));
vi.mock("@/hooks/use-ask-agenticos", () => ({ useAskAgenticOS: () => vi.fn() }));
vi.mock("@/hooks", () => ({ useMcpCatalog: () => ({ servers: [] }) }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(state.filter ? { filter: state.filter } : {}),
  useRouter: () => ({ push: state.push }),
  usePathname: () => "/inbox",
  redirect: vi.fn(),
  permanentRedirect: vi.fn(),
}));
vi.mock("@/components/dashboard/page-header", () => ({
  PageHeader: ({ title, actions }: { title: string; actions?: ReactNode }) => (
    <header>
      <h1>{title}</h1>
      {actions}
    </header>
  ),
}));
vi.mock("sonner", () => ({ toast: { success: toastSuccess, error: toastError } }));

function item(id: string, overrides: Partial<Suggestion> = {}): Suggestion {
  return {
    id,
    kind: "routine",
    status: "open",
    title: `Title ${id}`,
    detail: null,
    payload: {},
    created_at: "2026-10-23T06:00:00Z",
    ...overrides,
  };
}

function news(id: string, overrides: Partial<Notification> = {}): Notification {
  return {
    id,
    event_type: "run_completed",
    summary: id,
    context_url: null,
    read_at: null,
    created_at: "2026-10-23T06:00:00Z",
    ...overrides,
  };
}

beforeEach(() => {
  inbox.parts = { waiting: inbox.part(), news: inbox.part(), done: inbox.part() };
  inbox.unread = 0;
  markElsewhere.mockReset().mockResolvedValue({ marked: 0 });
  pending.tools = [];
  pending.steps = [];
  pending.count = 0;
  pending.decidesAll = true;
  pending.isLoading = false;
  pending.error = null;
  pending.refetch.mockReset();
  questions.items = [];
  questions.count = 0;
  questions.error = null;
  questions.isLoading = false;
  questions.hasNextPage = false;
  questions.isFetching = false;
  questions.fetchNextPage.mockReset();
  questions.refetch.mockReset();
  workflowQuestions.items = [];
  workflowQuestions.count = 0;
  workflowQuestions.error = null;
  workflowQuestions.isLoading = false;
  workflowQuestions.hasNextPage = false;
  workflowQuestions.isFetching = false;
  workflowQuestions.fetchNextPage.mockReset();
  workflowQuestions.refetch.mockReset();
  state.open = [];
  state.loading = false;
  state.error = null;
  state.refetch.mockReset();
  state.history = [];
  state.shown = [];
  state.filter = null;
  state.push.mockReset();
  state.restore.mockReset().mockResolvedValue(undefined);
  toastSuccess.mockReset();
  toastError.mockReset();
  decideTool.mockReset();
  decideStep.mockReset();
});

describe("parked chat questions", () => {
  beforeEach(() => {
    questions.items = [
      {
        run_id: "run-1",
        conversation_id: "chat-1",
        conversation_title: "Delivery",
        agent_id: "agent-1",
        agent_name: "Support",
        expires_at: "2026-11-22T12:00:00Z",
      },
      {
        run_id: "run-2",
        conversation_id: "chat-2",
        conversation_title: null,
        agent_id: "agent-2",
        agent_name: "Clerk",
        expires_at: "2026-11-22T13:00:00Z",
      },
    ];
    questions.count = 3;
  });

  it.each([null, "approvals"])(
    "links to the saved question and counts the full list (%s)",
    (filter) => {
      state.filter = filter;
      render(<InboxPage />);
      expect(screen.getByRole("heading", { name: "Questions waiting for you" })).toBeVisible();
      expect(
        screen.getByRole("link", { name: "Open chat: Delivery, question from Support" }),
      ).toHaveAttribute("href", "/chat?id=chat-1&question=chat-1%3Arun-1");
      expect(screen.getByRole("link", { name: /Open chat: Untitled chat/ })).toBeVisible();
      expect(screen.getAllByLabelText("3 waiting")).toHaveLength(1);
      expect(screen.queryByRole("button", { name: /answer/i })).not.toBeInTheDocument();
    },
  );

  it("shows all pending items in the chat sheet without inheriting the host filter", () => {
    state.filter = "done";
    state.open = [item("new")];
    render(<InboxPage preview />);
    expect(screen.getByRole("link", { name: /Open chat: Delivery/ })).toBeVisible();
    expect(state.shown).toEqual(state.open);
    expect(screen.queryByRole("heading", { name: "Inbox" })).toBeNull();
    expect(state.push).not.toHaveBeenCalled();
  });

  it("does not show parked questions among the news", () => {
    state.filter = "new";
    render(<InboxPage />);
    expect(screen.queryByRole("heading", { name: "Questions waiting for you" })).toBeNull();
  });

  it("keeps questions visible when suggestions fail and can fetch more", async () => {
    state.error = new Error("suggestions unavailable");
    questions.hasNextPage = true;
    render(<InboxPage />);
    expect(screen.getByText("Delivery")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Show more questions" }));
    expect(questions.fetchNextPage).toHaveBeenCalledOnce();
  });

  it("distinguishes failure from having nothing to answer", async () => {
    questions.items = [];
    questions.error = new Error("questions unavailable");
    render(<InboxPage />);
    expect(screen.queryByText("Nothing waits here")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(questions.refetch).toHaveBeenCalledOnce();
  });

  it("waits for questions before saying nothing waits", () => {
    questions.items = [];
    questions.isLoading = true;
    render(<InboxPage />);
    expect(screen.queryByText("Nothing waits here")).toBeNull();
    expect(screen.queryByLabelText("3 waiting")).toBeNull();
  });
});

describe("waiting workflow questions", () => {
  beforeEach(() => {
    const question: WaitingWorkflowQuestion = {
      workflow_id: "order-workflow",
      workflow_run_id: "order-run",
      node_run_id: "scope-step",
      workflow_name: "Order review",
      node_name: "Confirm scope",
      asked_at: "2026-11-22T12:00:00Z",
    };
    workflowQuestions.items = [
      question,
      { ...question, node_run_id: "format-step", node_name: "Choose format" },
      { ...question, node_run_id: "other-step", node_name: null },
    ];
    workflowQuestions.count = 4;
  });

  it.each([null, "approvals"])("links each question to its own form in %s", (filter) => {
    state.filter = filter;
    questions.count = 2;
    render(<InboxPage />);

    const section = screen.getByRole("region", { name: "Workflow questions waiting for you" });
    expect(
      within(section).getByRole("link", { name: /Order review.*Confirm scope/ }),
    ).toHaveAttribute(
      "href",
      "/workflows/order-workflow/runs/order-run#workflow-question-scope-step",
    );
    expect(
      within(section).getByRole("link", { name: /Order review.*Choose format/ }),
    ).toHaveAttribute(
      "href",
      "/workflows/order-workflow/runs/order-run#workflow-question-format-step",
    );
    expect(within(section).getByRole("link", { name: /Order review.*Agent step/ })).toBeVisible();
    expect(screen.getAllByLabelText("6 waiting")).toHaveLength(1);
  });

  it.each(["new", "done"])("hides workflow questions in %s", (filter) => {
    state.filter = filter;
    render(<InboxPage />);
    expect(screen.queryByRole("region", { name: "Workflow questions waiting for you" })).toBeNull();
  });

  it("keeps available rows on a refresh failure and can request later pages", async () => {
    workflowQuestions.hasNextPage = true;
    workflowQuestions.isFetching = true;
    workflowQuestions.error = new Error("offline");
    const { rerender } = render(<InboxPage />);

    expect(screen.getByText("Workflow questions could not be loaded.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Show more questions" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(workflowQuestions.refetch).toHaveBeenCalledOnce();
    workflowQuestions.error = null;
    workflowQuestions.isFetching = false;
    rerender(<InboxPage />);
    await userEvent.click(screen.getByRole("button", { name: "Show more questions" }));
    expect(workflowQuestions.fetchNextPage).toHaveBeenCalledOnce();
  });

  it("waits for workflow questions before presenting the empty inbox", () => {
    workflowQuestions.items = [];
    workflowQuestions.count = 0;
    workflowQuestions.isLoading = true;
    render(<InboxPage />);
    expect(screen.queryByText("Nothing waits here")).toBeNull();
  });
});

describe("InboxPage", () => {
  it("filters the phone inbox through its accessible picker", async () => {
    const media = vi.spyOn(window, "matchMedia").mockReturnValue({
      matches: true,
      media: "(max-width: 767px)",
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(() => true),
    });
    onTestFinished(() => media.mockRestore());
    const urgent = item("u", { kind: "finding", urgent: true });
    const normal = item("normal");
    state.open = [urgent, normal];
    render(<InboxPage />);

    expect(state.shown).toEqual([urgent, normal]);

    const filter = screen.getByRole("combobox", { name: "Show" });
    expect(screen.queryByText("2 waiting")).not.toBeInTheDocument();
    await userEvent.click(filter);
    await userEvent.click(screen.getByRole("option", { name: "New" }));
    expect(filter).toHaveTextContent("New");
    expect(screen.queryByTestId("rows")).not.toBeInTheDocument();

    await userEvent.click(filter);
    await userEvent.click(screen.getByRole("option", { name: "Waiting for you" }));
    expect(state.shown).toEqual([urgent, normal]);
  });

  it("keeps what waits and what is new in two parts, and each in its own tab", async () => {
    state.open = [item("f")];
    inbox.parts.waiting.notifications = [news("a run failed")];
    inbox.parts.news.notifications = [news("a run finished")];
    render(<InboxPage />);

    expect(screen.getAllByLabelText("2 waiting")).toHaveLength(1);
    const waits = screen.getByRole("region", { name: "Waiting for you" });
    expect(waits).toHaveTextContent("waits: a run failed");
    expect(waits).not.toHaveTextContent("a run finished");
    const fresh = screen.getByRole("region", { name: "New" });
    expect(fresh).toHaveTextContent("news: a run finished");
    await userEvent.click(within(fresh).getByRole("button", { name: "Mark all read" }));
    expect(inbox.parts.news.markAllRead).toHaveBeenCalledOnce();

    await chooseFilter("Waiting for you");
    expect(screen.queryByText("news: a run finished")).toBeNull();
    await chooseFilter("New");
    expect(screen.queryByText("waits: a run failed")).toBeNull();
    expect(screen.getByText("news: a run finished")).toBeInTheDocument();
  });

  it("leaves a part out when it has nothing, and says so in its own tab", async () => {
    inbox.parts.news.notifications = [news("only news")];
    const { rerender } = render(<InboxPage />);
    expect(screen.queryByRole("region", { name: "Waiting for you" })).toBeNull();
    expect(screen.queryByText("Nothing waits here")).toBeNull();

    inbox.parts.news = inbox.part();
    state.open = [item("f")];
    rerender(<InboxPage />);
    expect(screen.queryByRole("region", { name: "New" })).toBeNull();
    await chooseFilter("New");
    expect(screen.getByText("Nothing new")).toBeInTheDocument();
  });

  it("offers more of each part, and a retry of the one that failed", async () => {
    inbox.parts.waiting.notifications = [news("w")];
    inbox.parts.waiting.hasMore = true;
    inbox.parts.news.error = "News is offline";
    const { rerender } = render(<InboxPage />);
    await userEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(inbox.parts.waiting.loadMore).toHaveBeenCalledOnce();
    expect(screen.getByText("News is offline")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(inbox.parts.news.refetch).toHaveBeenCalledOnce();

    inbox.parts.waiting.error = "Offline";
    inbox.parts.news = { ...inbox.part(), isLoading: true };
    rerender(<InboxPage />);
    expect(screen.getByText("Offline")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(inbox.parts.waiting.refetch).toHaveBeenCalledOnce();
  });

  it("reads the notifications of what the inbox lists as itself, once it is open", async () => {
    inbox.unread = 3;
    markElsewhere.mockResolvedValueOnce({ marked: 2 });
    const { unmount } = render(<InboxPage />);
    await waitFor(() => expect(markElsewhere).toHaveBeenCalledWith(undefined, "elsewhere"));
    unmount();
    markElsewhere.mockRejectedValueOnce(new Error("offline"));
    render(<InboxPage />);
    await waitFor(() => expect(markElsewhere).toHaveBeenCalledTimes(2));
    expect(toastError).not.toHaveBeenCalled();
  });

  it("lists what was read among what was answered, by time, a page at a time", async () => {
    state.filter = "done";
    state.history = [
      item("took", { status: "accepted", created_at: "2026-10-23T07:00:00Z" }),
      item("older", { status: "accepted", created_at: "2026-10-01T07:00:00Z" }),
    ];
    inbox.parts.done.notifications = [
      news("later", { created_at: "2026-10-23T08:00:00Z", read_at: "2026-10-23T09:00:00Z" }),
      news("earlier", { created_at: "2026-10-22T08:00:00Z" }),
    ];
    inbox.parts.done.hasMore = true;
    render(<InboxPage />);
    const text = screen.getByRole("tabpanel").textContent ?? "";
    expect(text.indexOf("read: later")).toBeLessThan(text.indexOf("Title took"));
    expect(text.indexOf("Title took")).toBeLessThan(text.indexOf("read: earlier"));
    expect(text).not.toContain("Title older");
    await userEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(inbox.parts.done.loadMore).toHaveBeenCalledOnce();
  });

  it("marks everything read, and stays quiet when that could not be saved", async () => {
    inbox.parts.news.notifications = [news("fresh")];
    inbox.parts.news.markAllRead.mockRejectedValueOnce(new Error("offline"));
    render(<InboxPage />);
    await userEvent.click(screen.getByRole("button", { name: "Mark all read" }));
    expect(inbox.parts.news.markAllRead).toHaveBeenCalledOnce();
    expect(screen.getByText("news: fresh")).toBeVisible();
  });

  it("retries the read notifications when they could not be listed", async () => {
    state.filter = "done";
    inbox.parts.done.error = "Offline";
    render(<InboxPage />);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(inbox.parts.done.refetch).toHaveBeenCalledOnce();
  });

  it("says nothing waits, and sends the person to set up a watch", async () => {
    render(<InboxPage />);
    expect(screen.getByText("Nothing waits here")).toBeInTheDocument();
    expect(screen.queryByText("Nothing waiting")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Set up a routine" }));
    expect(state.push).toHaveBeenCalledWith("/routines");
  });

  it("opens already narrowed to what a link asked for, and ignores what it does not know", () => {
    state.open = [item("f", { kind: "finding" }), item("r")];
    state.filter = "watches";
    const { unmount } = render(<InboxPage />);
    expect(screen.getByRole("tab", { name: /^Waiting for you/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(state.shown.map((each) => each.id)).toEqual(["f", "r"]);
    unmount();

    state.filter = "spam";
    render(<InboxPage />);
    expect(screen.getByRole("tab", { name: /^All/ })).toHaveAttribute("aria-selected", "true");
  });

  it("lists what was answered and brings a declined one back", async () => {
    state.history = [
      item("open"),
      item("took", { status: "accepted", detail: "Saved" }),
      item("no", { status: "dismissed" }),
    ];
    render(<InboxPage />);
    await chooseFilter("Done");

    expect(screen.queryByText("Title open")).toBeNull();
    expect(screen.getByText("Saved")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Bring back" }));
    expect(state.restore).toHaveBeenCalledWith("no");
    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
  });

  it("toasts a restore the server refused, and says when nothing was answered", async () => {
    state.history = [item("no", { status: "dismissed" })];
    state.restore.mockRejectedValue(new Error("Server down"));
    const { unmount } = render(<InboxPage />);
    await chooseFilter("Done");
    await userEvent.click(screen.getByRole("button", { name: "Bring back" }));
    await waitFor(() => expect(toastError).toHaveBeenCalled());
    unmount();

    state.history = [];
    render(<InboxPage />);
    await chooseFilter("Done");
    expect(screen.getByText("Nothing answered yet")).toBeInTheDocument();
  });
});

it("does not announce an empty inbox while its data is still loading", () => {
  state.loading = true;
  render(<InboxPage />);
  expect(screen.queryByText("Nothing waits here")).not.toBeInTheDocument();
  expect(screen.queryByText("Nothing waiting")).not.toBeInTheDocument();
});

it("shows a retry for a failed read instead of claiming nothing waits", async () => {
  state.error = new Error("offline");
  render(<InboxPage />);
  expect(screen.queryByText("Nothing waits here")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(screen.getByText("offline")).toBeVisible();
  expect(state.refetch).toHaveBeenCalledOnce();
});

it("applies a watch-filter link while the inbox is already open", () => {
  inbox.parts.news.notifications = [news("fresh")];
  state.open = [item("finding", { kind: "finding" })];
  const { rerender } = render(<InboxPage />);
  state.filter = "watches";
  rerender(<InboxPage />);
  expect(state.shown).toEqual(state.open);
  expect(screen.queryByText("news: fresh")).toBeNull();
});

it("lets the person retry a failed Done history read", async () => {
  state.error = new Error("offline");
  render(<InboxPage />);
  await chooseFilter("Done");
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(screen.getByText("offline")).toBeVisible();
  expect(state.refetch).toHaveBeenCalledOnce();
});

it("keeps Done history in a loading state until its read finishes", () => {
  state.filter = "done";
  state.loading = true;
  const { rerender } = render(<InboxPage />);
  expect(screen.queryByText("Nothing answered yet")).not.toBeInTheDocument();
  state.loading = false;
  state.history = [item("done", { status: "accepted" })];
  rerender(<InboxPage />);
  expect(screen.getByText("Title done")).toBeInTheDocument();
});

async function chooseFilter(name: string) {
  await userEvent.click(screen.getByRole("tab", { name: new RegExp(`^${name}`) }));
}

it("draws the filters as the page's tabs, not as controls inside the card", async () => {
  render(<InboxPage />);
  expect(screen.getByRole("tablist", { name: "Show" })).toBeInTheDocument();
  expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  await chooseFilter("Waiting for you");
  expect(screen.getByRole("tab", { name: "Waiting for you" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  expect(screen.getByRole("tabpanel")).toHaveAttribute(
    "id",
    screen.getByRole("tab", { name: "Waiting for you" }).getAttribute("aria-controls"),
  );
});

describe("approvals waiting on the reader", () => {
  beforeEach(() => {
    pending.steps = [{ id: "s1", title: "Send the refund?", workflow_name: "Refunds" }];
    pending.tools = [
      {
        id: "t1",
        tool_id: "send_email",
        agent_name: "Support",
        tool_args: { subject: "Confirm the delivery date" },
      },
      { id: "t2", tool_id: "create_lead", agent_name: null, tool_args: {} },
    ];
    pending.count = 2;
  });

  it("leads the inbox, counted with everything else", () => {
    render(<InboxPage />);

    const section = screen.getByRole("region", { name: "Approval requests" });
    expect(section).toHaveTextContent("Send the refund?");
    expect(section).toHaveTextContent("Refunds");
    expect(section).toHaveTextContent("Confirm the delivery date");
    expect(section).toHaveTextContent(/send email/i);
    expect(section).toHaveTextContent("Support");
    expect(section).not.toHaveTextContent("send_email");
    expect(section).toHaveTextContent(/create lead/i);
    // Fills the page from md up; a phone scrolls the page, not the card.
    expect(section.closest("[data-list-layout]")).toHaveClass("md:flex-1");
    // A call whose agent the queue could not name still says where it came from.
    expect(section).toHaveTextContent("An agent");
    expect(screen.getAllByLabelText("2 waiting")).toHaveLength(1);
    // Something waits, so the inbox does not say nothing does.
    expect(screen.queryByText("Nothing waits here")).toBeNull();
  });

  it("uses the stable action context and does not preview hidden arguments", () => {
    pending.tools = [
      {
        id: "t1",
        tool_id: "renamed_write",
        capability_tool_id: "create_record",
        context: { table: "Delivery exceptions" },
        tool_args: { title: "Express shipping" },
      },
      {
        id: "t2",
        tool_id: "share_memory",
        tool_args: {},
        content_hidden: true,
      },
    ];
    render(<InboxPage />);
    const section = screen.getByRole("region", { name: "Approval requests" });
    expect(section).toHaveTextContent("Delivery exceptions");
    expect(section).not.toHaveTextContent("Private run content");
  });

  it("lets a person who decides nothing else answer their own call where it waits", async () => {
    pending.decidesAll = false;
    pending.steps = [];
    pending.count = 1;
    render(<InboxPage />);

    const section = screen.getByRole("region", { name: "Approval requests" });
    expect(screen.queryByRole("link", { name: /more approval/ })).toBeNull();
    const [own] = section.querySelectorAll("li");
    await userEvent.click(
      within(own as HTMLElement).getByRole("button", { name: /^More actions for/ }),
    );
    expect(screen.queryByRole("menuitem", { name: "Open the run" })).toBeNull();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(within(own as HTMLElement).getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(decideTool).toHaveBeenCalledWith({ id: "t1", approved: false }));
  });

  it("decides requests through the same actions as the approvals queue", async () => {
    render(<InboxPage />);
    const [step, tool] = screen
      .getByRole("region", { name: "Approval requests" })
      .querySelectorAll("li");
    expect(step).toBeDefined();
    expect(tool).toBeDefined();
    await userEvent.click(within(step as HTMLElement).getByRole("button", { name: "Approve" }));
    await userEvent.click(
      within(tool as HTMLElement).getByRole("button", { name: /^More actions for/ }),
    );
    await userEvent.click(screen.getByRole("menuitem", { name: "Open the run" }));
    await userEvent.click(within(tool as HTMLElement).getByRole("button", { name: "Reject" }));

    await waitFor(() =>
      expect(decideStep).toHaveBeenCalledWith({
        id: "s1",
        approved: true,
        final: undefined,
        choice: undefined,
      }),
    );
    await waitFor(() => expect(decideTool).toHaveBeenCalledWith({ id: "t1", approved: false }));
    expect(state.push).toHaveBeenCalledWith("/runs?tab=approvals&run=run-1");
  });

  it("rejects a workflow step from its row", async () => {
    pending.tools = [];
    pending.count = 1;
    render(<InboxPage />);
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    await waitFor(() =>
      expect(decideStep).toHaveBeenCalledWith(
        expect.objectContaining({ id: "s1", approved: false }),
      ),
    );
  });

  it("opens a workflow proposal from the inbox without putting the document in the list", async () => {
    pending.steps = [
      {
        id: "s1",
        title: "Send the refund?",
        workflow_name: "Refunds",
        proposal: "# Refund policy",
        proposal_format: "markdown",
      },
    ];
    render(<InboxPage />);

    const section = screen.getByRole("region", { name: "Approval requests" });
    expect(section).toHaveTextContent("Confirm the delivery date");
    expect(section).not.toHaveTextContent("Refund policy");
    await userEvent.click(within(section).getByRole("button", { name: "Review proposal" }));

    const dialog = screen.getByRole("dialog", { name: "Send the refund?" });
    expect(await within(dialog).findByRole("heading", { name: "Refund policy" })).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(decideStep).toHaveBeenCalledWith({
        id: "s1",
        approved: true,
        final: undefined,
        choice: undefined,
      }),
    );
  });

  it("leads approvals with the action and keeps request JSON behind Details", () => {
    pending.tools = [
      {
        id: "crm",
        tool_id: "hubspot_search-crm-objects",
        agent_name: "Sales bro",
        tool_args: {
          request: JSON.stringify({ filterGroups: [{ filters: [{ value: "Oasis*" }] }] }),
        },
      },
      {
        id: "record",
        tool_id: "agenticos_update_record",
        tool_args: { record_id: "ed7b79b6-02bf-4303-a08c-9b95e37af56f" },
      },
    ];
    render(<InboxPage />);
    const section = screen.getByRole("region", { name: "Approval requests" });
    expect(section).toHaveTextContent("Oasis*");
    expect(section).toHaveTextContent("Sales bro");
    expect(section).not.toHaveTextContent("filterGroups");
    expect(section).toHaveTextContent("ed7b79b6-02bf-4303-a08c-9b95e37af56f");
    expect(within(section).queryByRole("button", { name: /Oasis/ })).toBeNull();
  });

  it("keeps the preview bounded and leaves every request reachable in the queue", () => {
    pending.steps = Array.from({ length: 7 }, (_, index) => ({
      id: `s${index}`,
      title: `Decision ${index}`,
      workflow_name: "Deliveries",
    }));
    pending.tools = [];
    pending.count = 7;
    render(<InboxPage />);
    const section = screen.getByRole("region", { name: "Approval requests" });
    expect(section.querySelectorAll("li")).toHaveLength(5);
    expect(screen.queryByText("Decision 5")).toBeNull();
    expect(screen.getByRole("link", { name: "2 more approvals" })).toHaveAttribute(
      "href",
      "/runs?tab=approvals",
    );
    expect(screen.getAllByLabelText("7 waiting")).toHaveLength(1);
  });

  it("stays among what waits and out of the news", () => {
    state.filter = "approvals";
    const { unmount } = render(<InboxPage />);
    expect(screen.getByRole("region", { name: "Approval requests" })).toBeInTheDocument();
    unmount();

    state.filter = "new";
    render(<InboxPage />);
    expect(screen.queryByRole("region", { name: "Approval requests" })).toBeNull();
    expect(screen.getByText("Nothing new")).toBeInTheDocument();
  });

  it("claims no count and no empty inbox while the approvals are still read", () => {
    pending.isLoading = true;
    render(<InboxPage />);
    expect(screen.queryByText("Nothing waits here")).toBeNull();
    expect(screen.queryByText(/waiting/)).toBeNull();
    expect(screen.queryByRole("region", { name: "Approval requests" })).toBeNull();
  });

  it("offers a retry of both reads when the approvals could not be read", async () => {
    pending.error = new Error("offline");
    render(<InboxPage />);
    expect(screen.queryByText("Nothing waits here")).toBeNull();
    expect(screen.queryByRole("region", { name: "Approval requests" })).toBeNull();
    expect(screen.queryByLabelText(/waiting/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(pending.refetch).toHaveBeenCalledOnce();
    expect(state.refetch).toHaveBeenCalledOnce();
  });

  it("shows nothing of the kind to a reader nothing waits on", () => {
    pending.steps = [];
    pending.tools = [];
    pending.count = 0;
    render(<InboxPage />);
    expect(screen.queryByRole("region", { name: "Approval requests" })).toBeNull();
    expect(screen.getByText("Nothing waits here")).toBeInTheDocument();
  });
});

it("opens personal delivery preferences from Inbox without a second history view", async () => {
  render(<InboxPage />);
  await userEvent.click(screen.getByRole("button", { name: "Inbox preferences" }));
  expect(screen.getByRole("dialog", { name: "Inbox preferences" })).toBeVisible();
  expect(screen.getByRole("region", { name: "Personal suggestion preferences" })).toBeVisible();
});

it("closes the list with what setup still needs, uncounted, and out of the other filters", () => {
  onTestFinished(() => {
    setup.steps = [];
    state.filter = null;
  });
  Object.assign(state, { open: [], loading: false, error: null, filter: null });
  Object.assign(pending, { tools: [], steps: [], count: 0, isLoading: false, error: null });
  setup.steps = [{ id: "team", title: "Invite your team" }];
  const { unmount } = render(<InboxPage />);
  expect(screen.getByText("Invite your team")).toBeInTheDocument();
  expect(screen.queryByText("Nothing waits here")).toBeNull();
  expect(screen.queryByLabelText("1 waiting")).toBeNull();
  unmount();

  state.filter = "approvals";
  render(<InboxPage />);
  expect(screen.queryByText("Invite your team")).toBeNull();
  expect(screen.getByText("Nothing waits here")).toBeInTheDocument();
});

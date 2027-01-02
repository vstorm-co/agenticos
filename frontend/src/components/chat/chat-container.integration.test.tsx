import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  configure,
  fireEvent,
  render as renderView,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";
import { NextIntlClientProvider } from "next-intl";
import type { ReactNode } from "react";

import type { RawMessage } from "@/lib/conversation-to-chat";
import { announceChange } from "@/lib/live-updates";
import type { Agent } from "@/types/agents";
import type { ChangeEvent } from "@/types/change-events";
import type { Conversation, ConversationMessage } from "@/types/conversation";
import { messageOf } from "./composer-editor";
import { ChatContainer } from "./chat-container";
import { ConversationSidebar } from "./conversation-sidebar";
import { ArchitectChatContext, MainChatContext } from "./main-chat-context";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { initialCall } from "@/lib/voice/call-reducer";
import { useChatListPreferencesStore } from "@/stores/chat-sidebar-store";
import { useWorkOnStore } from "@/stores/work-on-store";
import { room as roomFixture } from "@/test-utils/rooms";
import {
  useAgentSelectionStore,
  useAuthStore,
  useChatStore,
  useWorkingStore,
  useComposerIntentStore,
  useConversationStore,
  useOrgStore,
} from "@/stores";

/**
 * The chat as a person sees it, across a conversation switch.
 *
 * Through the whole container rather than the hook, because the leak was the two
 * halves disagreeing: `useChat` retained the panels and `ChatContainer` drew
 * whatever it was handed under whichever transcript was on screen. A hook test
 * asserting on `delegations` proves the state; this proves what the reader gets.
 */

// Off for every test but the one that runs in the desktop app.
const shell = vi.hoisted(() => ({
  desktop: false,
  ios: false,
  local: vi.fn(),
  consented: true,
  consentFailed: false,
}));
vi.mock("@/hooks/use-shell", () => ({
  useShell: () =>
    shell.ios
      ? { platform: "ios", window: "main", nativeDictation: true }
      : shell.desktop
        ? { platform: "macos", window: "main" }
        : null,
}));
vi.mock("@/hooks/use-moderation", async (original) => ({
  ...(await original<typeof import("@/hooks/use-moderation")>()),
  useAiProcessing: () => ({
    data: shell.consentFailed
      ? undefined
      : { consented_at: shell.consented ? "2026-11-01T00:00:00Z" : null, providers: [] },
  }),
}));
vi.mock("@/lib/desktop/commands", async (original) => ({
  ...(await original<typeof import("@/lib/desktop/commands")>()),
  getLocalState: shell.local,
}));

const { get, upload } = vi.hoisted(() => ({
  get: vi.fn(),
  upload: vi.fn(async () => ({ text: "hello" })),
}));
// What a room keeps beside its messages: nothing, unless a test says otherwise.
const kept = vi.hoisted(() => ({
  pins: [] as object[],
  decisions: [],
  calls: [],
  can_edit_tasks: true,
  readers: [] as object[],
  polls: [],
  tasks: [],
  scheduled: [],
  call: null,
}));
vi.mock("@/lib/api-client", () => ({
  apiClient: {
    get: (url: string, ...rest: unknown[]) =>
      /^\/rooms\/[^/]+\/activity$/.test(url) ? Promise.resolve(kept) : get(url, ...rest),
    post: vi.fn(),
    upload,
    patch: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  },
  ApiError: class extends Error {},
}));
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => router }));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

/**
 * The recording, as a phase this test sets; and the glow, as attributes. What is
 * under test is what the container hands the glow and the strip for a phase, not
 * the recorder (`use-dictation.test.ts`) or the beam (`voice-glow`).
 */
const dictation = vi.hoisted(() => ({
  phase: "idle" as string,
  reason: null as string | null,
  upload: null as number | null,
  inserted: false,
  /** The recorder's cancel, one for every render, as the hook's own is. */
  cancel: vi.fn(),
  /** The recorder's start, which the microphone - or a shortcut - presses. */
  start: vi.fn(),
  /** The format the container last handed the recorder. */
  format: undefined as string | undefined,
  /** Where the container last told the recorder to send a recording. */
  send: undefined as
    | ((
        recording: Blob,
        seconds: number,
        signal: AbortSignal,
        onProgress: (fraction: number) => void,
      ) => unknown)
    | null
    | undefined,
}));
vi.mock("@/hooks/use-dictation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-dictation")>()),
  useDictation: ({ format, send }: { format: string; send: typeof dictation.send }) => {
    dictation.format = format;
    dictation.send = send;
    return {
      state: {
        phase: dictation.phase,
        elapsed: 42,
        remaining: null,
        silent: false,
        meter: { read: () => 0, subscribe: () => () => {} },
        reason: dictation.reason,
        canRetry: dictation.reason !== null,
        retryAfter: null,
        transcript: dictation.inserted ? { id: 1, text: "hello there" } : null,
        upload: dictation.upload,
        stoppedAtLimit: false,
        inserted: dictation.inserted,
      },
      actions: {
        start: dictation.start,
        stop: vi.fn(),
        cancel: dictation.cancel,
        retry: vi.fn(),
        dismiss: vi.fn(),
        dismissInserted: vi.fn(),
      },
    };
  },
}));
vi.mock("@/components/ui/voice-glow", () => ({
  useMicrophone: () => ({
    stream: null,
    state: "idle",
    error: null,
    supported: true,
    start: vi.fn(),
    stop: vi.fn(),
  }),
}));

/**
 * The voice call, as a session this test sets (#54). What is under test is what
 * the container does with a call - where the bar goes, what the button starts,
 * how saved turns reach the transcript - not the socket (`use-voice-session.test.tsx`).
 */
const voiceCall = vi.hoisted(() => ({
  call: null as unknown,
  start: vi.fn(),
  end: vi.fn(),
  dismiss: vi.fn(),
  options: {} as { onTurnSaved?: () => void; onConversation?: (id: string) => void },
}));
vi.mock("@/hooks/use-voice-session", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-voice-session")>()),
  useVoiceSession: (options: typeof voiceCall.options) => {
    voiceCall.options = options;
    return {
      call: voiceCall.call,
      localStream: null,
      remoteStream: null,
      start: voiceCall.start,
      end: voiceCall.end,
      setMuted: vi.fn(),
      pressToTalk: vi.fn(),
      decide: vi.fn(),
      dismissUnavailable: vi.fn(),
      dismiss: voiceCall.dismiss,
    };
  },
}));

/** The active organization, with server dictation set up unless told otherwise. */
const organization = vi.hoisted(() => ({ current: null as Record<string, unknown> | null }));

/** What `GET /agents/{id}/dictation` answers for every agent. */
const readiness = vi.hoisted(() => ({
  current: {
    engine: "server",
    requested: true,
    server_available: true,
    unavailable: null,
    max_seconds: 300,
    provider: "openai",
    format: "wav",
  } as Record<string, unknown>,
}));

const { socket } = vi.hoisted(() => ({
  socket: {
    onMessage: null as ((event: MessageEvent) => void) | null,
    send: vi.fn(),
    isConnected: true,
  },
}));
vi.mock("@/hooks/use-websocket", () => ({
  useWebSocket: (options: { onMessage?: (event: MessageEvent) => void }) => {
    socket.onMessage = options.onMessage ?? null;
    return {
      isConnected: socket.isConnected,
      connect: vi.fn(),
      disconnect: vi.fn(),
      sendMessage: socket.send,
    };
  },
}));

// The current-browser admission clock uses the real locale context.
function render(ui: ReactNode) {
  return renderView(ui, {
    wrapper: ({ children }) => (
      <NextIntlClientProvider locale="en" messages={{}}>
        {children}
      </NextIntlClientProvider>
    ),
  });
}

/** Replay one server frame onto the mounted chat, the way the socket would. */
function receive(type: string, data: Record<string, unknown>): void {
  act(() =>
    socket.onMessage?.(new MessageEvent("message", { data: JSON.stringify({ type, data }) })),
  );
}

function mount(requestedConversationId?: string, mainChat = false, sidebar?: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      {sidebar}
      <MainChatContext.Provider value={mainChat}>
        <ChatContainer requestedConversationId={requestedConversationId} />
      </MainChatContext.Provider>
    </QueryClientProvider>,
  );
}

function chatMenu(container: HTMLElement) {
  const floating = container.querySelector<HTMLElement>("[data-chat-floating-controls]");
  if (!floating) throw new Error("Expected the chat’s floating controls");
  return within(floating).getByRole("button", { name: "Chat controls" });
}

function openChatMenu(container: HTMLElement) {
  fireEvent.click(chatMenu(container));
  return within(screen.getByRole("dialog"));
}

/** A delegated turn, from the delegate starting to the parent finishing. */
function runDelegatedTurn(): void {
  receive("model_request_start", {});
  receive("subagent_start", {
    kind: "subagent_start",
    task_id: "t-1",
    subagent: "quarterly-report-researcher",
    depth: 0,
    // In the background, whose panel outlives the turn - one that answered in
    // the turn is its step once the turn is over, and would leave nothing here
    // for the switch to clear.
    mode: "async",
    prompt: "read the three filings and list what changed",
    parent_task_id: null,
  });
  receive("subagent_text_delta", {
    kind: "subagent_text_delta",
    task_id: "t-1",
    subagent: "quarterly-report-researcher",
    depth: 0,
    delta: "Revenue moved 4%.",
  });
  receive("subagent_complete", {
    kind: "subagent_complete",
    task_id: "t-1",
    subagent: "quarterly-report-researcher",
    depth: 0,
    status: "completed",
    run_id: "r-1",
    cost_usd: 0.0042,
    input_tokens: 900,
    output_tokens: 120,
    error: null,
  });
  receive("complete", { usage: null });
}

const SIGNED_IN = { id: "u-1", email: "kacper@example.test", full_name: "Kacper" };

// How long a wait in this file gives the container to settle. The whole container
// mounts here - queries, stores, the socket - and on the CI runner, which runs every
// suite with coverage at once, a step that takes 76 ms locally has taken over a
// second: three different tests here failed only there, each inside the 1 s default.
// It lengthens only the wait before a real failure is reported; nothing asserted
// changes. Set once for the file, which vitest runs in modules of its own.
const SETTLE = { timeout: 5000 };

/** Open the "⋯" menu of the transcript's last message, once it has one. */
async function openLastMenu() {
  const menus = await screen.findAllByRole("button", { name: "More actions" }, SETTLE);
  await userEvent.click(menus.at(-1)!);
}
beforeAll(() => configure({ asyncUtilTimeout: SETTLE.timeout }));

beforeEach(() => {
  socket.isConnected = true;
  vi.clearAllMocks();
  socket.send.mockReturnValue(true);
  // jsdom keeps the address between the tests of a file, and the container opens
  // whatever `?id=` names: a test that created a conversation left `?id=c-new`,
  // and the next one's thread was switched to it before its listing arrived -
  // a flake that only the CI runner was slow enough to show.
  window.history.replaceState(null, "", "/");
  // Answered per endpoint, and `/auth/me` has to answer with the account already
  // signed in: `adoptUser` empties every store when the id it gets back is not the
  // one that owns the session, which would clear the conversation - and so the
  // panels - for a reason that has nothing to do with this test.
  get.mockImplementation((url: string) =>
    url === "/users/me/ai-processing"
      ? Promise.resolve({ providers: [], consented_at: "2026-01-01T00:00:00Z" })
      : url.startsWith("/auth/me")
        ? Promise.resolve({ ...SIGNED_IN, access_token: "t-1" })
        : url === "/conversations/background-tasks"
          ? Promise.resolve([])
          : url === "/me/permissions"
            ? // A real shape, not the list fallback: `usePermissions` reads
              // `data.permissions` off whatever this answers.
              Promise.resolve({
                organization_id: "org-1",
                role: "member",
                is_app_admin: false,
                permissions: [],
              })
            : url === "/orgs" && organization.current !== null
              ? Promise.resolve({ items: [organization.current], total: 1 })
              : /^\/agents\/[^/]+\/dictation$/.test(url)
                ? Promise.resolve(readiness.current)
                : Promise.resolve({ items: [], total: 0 }),
  );
  organization.current = null;
  readiness.current = {
    engine: "server",
    requested: true,
    server_available: true,
    unavailable: null,
    max_seconds: 300,
    provider: "openai",
    format: "wav",
  };
  dictation.phase = "idle";
  dictation.reason = null;
  dictation.upload = null;
  dictation.inserted = false;
  dictation.format = undefined;
  dictation.send = undefined;
  useAuthStore.setState({
    accessToken: "t-1",
    user: SIGNED_IN as never,
    sessionOwnerId: SIGNED_IN.id,
  });
  useOrgStore.setState({ activeOrgId: "org-1" });
  useAgentSelectionStore.setState({ selectedAgentId: null });
  useComposerIntentStore.setState({ intent: null, shared: null });
  useConversationStore.getState().reset();
  useChatStore.getState().clearMessages();
  useChatListPreferencesStore.setState({ expandedByUser: {} });
  useWorkingStore.getState().reset();
  voiceCall.call = initialCall;
});

function chooseAgent(id = "a-1", fields: Partial<Agent> = {}) {
  const base = get.getMockImplementation()!;
  get.mockImplementation((url: string) =>
    url === "/agents"
      ? Promise.resolve({
          items: [{ id, name: "AgenticOS", status: "published", slug: "agenticos", ...fields }],
          total: 1,
        })
      : base(url),
  );
  useAgentSelectionStore.setState({ selectedAgentId: id });
}

it.each([null, "removed-agent"])(
  "keeps a draft without a valid agent (%s)",
  async (selectedAgentId) => {
    useAgentSelectionStore.setState({ selectedAgentId });
    mount(undefined, true);
    const editor = await screen.findByRole("textbox", { name: /^Message / });
    await userEvent.type(editor, "Keep this{Enter}");
    expect(messageOf(editor)).toBe("Keep this");
    expect(screen.getByRole("button", { name: "Send message" })).toBeDisabled();
    expect(socket.send).not.toHaveBeenCalledWith(expect.objectContaining({ message: "Keep this" }));
  },
);

const composerLayouts = [
  { layout: "standard", mainChat: false },
  { layout: "minimal", mainChat: true },
];

it.each(composerLayouts)(
  "keeps Stop keyboard-accessible after activating Send ($layout)",
  async ({ mainChat }) => {
    const user = userEvent.setup();
    chooseAgent();
    mount(undefined, mainChat);
    const editor = await screen.findByRole("textbox", { name: /^Message / });
    await user.type(editor, "First prompt");
    const send = screen.getByRole("button", { name: "Send message" });
    act(() => send.focus());
    await user.keyboard("{Enter}");
    expect(socket.send).toHaveBeenCalledWith(expect.objectContaining({ message: "First prompt" }));
    expect(screen.getByRole("button", { name: "Stop generating" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(socket.send).toHaveBeenCalledWith({ type: "stop" });
    expect(screen.getByRole("button", { name: "Stopping…" })).toBeDisabled();
  },
);

it.each(composerLayouts)(
  "keeps the draft if the turn completes mid-click on Stop ($layout)",
  async ({ mainChat }) => {
    const user = userEvent.setup();
    chooseAgent();
    mount(undefined, mainChat);
    const editor = await screen.findByRole("textbox", { name: /^Message / });
    await user.type(editor, "First prompt{Enter}");
    expect(editor).toHaveFocus();
    receive("model_request_start", {});
    await user.type(editor, "Unsent draft");

    await user.pointer({
      keys: "[MouseLeft>]",
      target: screen.getByRole("button", { name: "Stop generating" }),
    });
    // The turn is visually done but cannot accept another message until session_ready.
    receive("complete", {});
    const send = screen.getByRole("button", { name: "Send message" });
    await user.pointer({ keys: "[/MouseLeft]", target: send });

    expect(messageOf(editor)).toBe("Unsent draft");
    expect(socket.send.mock.calls.some(([frame]) => frame.message === "Unsent draft")).toBe(false);

    receive("session_ready", {});
    await user.click(send);
    expect(socket.send).toHaveBeenCalledWith(expect.objectContaining({ message: "Unsent draft" }));
    expect(messageOf(editor)).toBe("");
  },
);

it("gives the Architect's composer the chat's shield and ⋯ rather than named controls", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const { container } = render(
    <QueryClientProvider client={client}>
      <ArchitectChatContext.Provider value={true}>
        <ChatContainer agentFixed />
      </ArchitectChatContext.Provider>
    </QueryClientProvider>,
  );
  await screen.findByRole("textbox", { name: /^Message / });

  expect(container.querySelector("[data-chat-approval] button")).not.toBeNull();
  expect(screen.queryByText("Agent rules")).toBeNull();
  // The chat's ⋯, not the embedded panels' sliders.
  expect(container.querySelector("[data-chat-actions] [data-chat-settings]")).not.toBeNull();
  // Its workspace button is mounted, out of sight, for the ⋯ to open.
  expect(container.querySelector("[data-chat-files]")).toHaveClass("hidden");
});

describe("the chat container - answering a durable question", () => {
  it("keeps the normal draft composer below one inline question and queues follow-ups", async () => {
    useChatStore.getState().addMessage({
      id: "question-start",
      role: "user",
      content: "Ask about format",
      timestamp: new Date(),
    });
    chooseAgent();
    mount(undefined, true);
    const editor = await screen.findByRole("textbox", { name: /^Message / });
    await userEvent.type(editor, "My unsent draft");
    receive("model_request_start", {});
    receive("thinking_delta", { content: "Choosing a format" });
    receive("ask_user", {
      questions: [{ question: "Which format?", options: [{ label: "List" }] }],
    });
    expect(editor).toHaveAttribute("contenteditable", "true");
    expect(editor).toBeVisible();
    expect(messageOf(editor)).toBe("My unsent draft");
    expect(screen.queryByRole("button", { name: "Answer the agent’s question" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Cancel task" })).toBeNull();
    expect(screen.getAllByRole("group", { name: "Question from the assistant" })).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Stop generating" })).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByText("My unsent draft")).toBeVisible();
    expect(socket.send.mock.calls.some(([frame]) => frame.message === "My unsent draft")).toBe(
      false,
    );
    expect(socket.send.mock.calls.some(([frame]) => frame.type === "ask_user_response")).toBe(
      false,
    );
    expect(messageOf(editor)).toBe("");
    const [guard] = Object.values(useUnsavedChangesStore.getState().sources);
    expect(guard).toBeDefined();
    act(() => guard!.discard());
    expect(screen.queryByText("My unsent draft")).toBeNull();
    expect(Object.keys(useUnsavedChangesStore.getState().sources)).toHaveLength(0);
  });

  it("keeps the question disabled offline and resumes on the connected socket", async () => {
    mount();
    const editor = await screen.findByRole("textbox", { name: /^Message / });
    await userEvent.type(editor, "Keep this draft while I answer");
    receive("model_request_start", {});
    receive("tool_call", { tool_name: "ask_user_question", tool_call_id: "ask-1", args: {} });
    receive("user_question_required", {
      run_id: "r-1",
      questions: [
        {
          tool_call_id: "ask-1",
          questions: [
            { question: "How formal?", options: [{ label: "Casual" }], allow_custom: true },
          ],
        },
      ],
    });
    receive("complete", {});
    act(() => {
      socket.isConnected = false;
      useChatStore.setState({ messages: [...useChatStore.getState().messages] });
    });
    const answer = screen.getByRole("button", { name: /Casual/ });
    expect(answer).toBeDisabled();
    expect(editor).toBeVisible();
    expect(screen.getByRole("button", { name: "Stop generating" })).toBeEnabled();
    expect(answer.closest("[data-transcript]")).toBeInTheDocument();
    expect(answer.closest("[data-chat-dock]")).toBeNull();
    act(() => {
      socket.isConnected = true;
      useChatStore.setState({ messages: [...useChatStore.getState().messages] });
    });
    await userEvent.click(screen.getByRole("button", { name: /Casual/ }));
    const submitted = socket.send.mock.calls
      .map(([frame]) => frame)
      .find((frame) => frame.type === "answer_run");
    expect(submitted).toMatchObject({
      run_id: "r-1",
      responses: { "ask-1": [{ answer: "", selected: ["Casual"], skipped: false }] },
    });
    await act(async () =>
      receive("run_answer_result", {
        request_id: submitted.request_id,
        result: {
          run_id: "r-1",
          status: "completed",
          output: "Your answer was received.",
          cost_usd: "0",
          input_tokens: 1,
          output_tokens: 1,
          cost_is_partial: false,
        },
      }),
    );
    expect(screen.queryByText("How formal?")).not.toBeInTheDocument();
    expect(await screen.findByText("Your answer was received.")).toBeInTheDocument();
    expect(await screen.findByRole("textbox", { name: /^Message / })).toBe(editor);
    expect(messageOf(editor)).toBe("Keep this draft while I answer");
    expect(screen.queryByRole("button", { name: "Stop generating" })).toBeNull();
  });

  it("cancels a durable question over HTTP even while the chat socket is offline", async () => {
    vi.mocked(apiClient.post).mockResolvedValue("Not performed: the run was stopped.");
    mount();
    const editor = await screen.findByRole("textbox", { name: /^Message / });
    await userEvent.type(editor, "Draft after cancellation");
    receive("model_request_start", {});
    receive("tool_call", { tool_name: "ask_user_question", tool_call_id: "ask-cancel", args: {} });
    receive("user_question_required", {
      run_id: "cancel-question-run",
      questions: [
        {
          tool_call_id: "ask-cancel",
          questions: [{ question: "Continue?", options: [{ label: "Yes" }] }],
        },
      ],
    });
    receive("complete", {});
    act(() => {
      socket.isConnected = false;
      useChatStore.setState({ messages: [...useChatStore.getState().messages] });
    });
    expect(screen.getByRole("button", { name: /Yes/ })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Stop generating" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/runs/cancel-question-run/cancel"),
    );
    await waitFor(() => expect(editor).toBeVisible());
    expect(messageOf(editor)).toBe("Draft after cancellation");
    expect(screen.queryByRole("button", { name: "Stop generating" })).toBeNull();
  });
});

describe("the chat container - Stop without a restored decision card", () => {
  it.each(["awaiting_answer", "awaiting_approval"] as const)(
    "offers Stop after restoring %s fails",
    async (status) => {
      const fallback = get.getMockImplementation()!;
      get.mockImplementation((url: string) => {
        if (url === "/me/permissions")
          return Promise.resolve({
            organization_id: "org-1",
            role: "admin",
            is_app_admin: false,
            permissions: [{ permission: "approvals:decide", scope: "all" }],
          });
        if (url.endsWith("/can-stop")) return Promise.resolve(true);
        if (url.endsWith("/questions") || url.endsWith("/parked"))
          return Promise.reject(new Error("offline"));
        return fallback(url);
      });
      vi.mocked(apiClient.post).mockResolvedValue("Not performed: the run was stopped.");
      mount();
      await screen.findByRole("button", { name: "Voice input" });
      act(() =>
        useChatStore.getState().addMessage({
          id: "parked-message",
          role: "assistant",
          content: "Waiting",
          timestamp: new Date(),
          runId: "parked-run",
          toolCalls: [{ id: "call", name: "execute", args: {}, status }],
        }),
      );
      const stop = await screen.findByRole("button", { name: "Stop generating" });
      await userEvent.click(stop);
      await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith("/runs/parked-run/cancel"));
      await waitFor(() => expect(useChatStore.getState().messages[0]?.wasStopped).toBe(true));
    },
  );
});

/**
 * Every ResizeObserver the chat makes, so a test can say an element changed
 * size. The dock's height is padding under the transcript, not content, so
 * the transcript's own observer never hears of it.
 */
function observeSizes() {
  const observers: { grew: () => void; targets: Element[] }[] = [];
  class FakeResize {
    private readonly seen: { grew: () => void; targets: Element[] };
    constructor(callback: () => void) {
      this.seen = { grew: callback, targets: [] };
      observers.push(this.seen);
    }
    observe(element: Element) {
      this.seen.targets.push(element);
    }
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", FakeResize);
  return observers;
}

describe("the chat container - following the transcript", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("follows actual size changes without measuring the transcript on every text delta", async () => {
    const observers = observeSizes();
    const scrollTo = vi.spyOn(Element.prototype, "scrollTo");
    const scrollIntoView = vi.spyOn(Element.prototype, "scrollIntoView");
    const { dock, scroller } = await scrollerAndDock(observers);
    const readHeight = vi.fn(() => 2000);
    Object.defineProperty(scroller, "scrollHeight", { configurable: true, get: readHeight });
    scrollTo.mockClear();
    scrollIntoView.mockClear();
    act(() =>
      useChatStore
        .getState()
        .updateMessage("m-1", (message) => ({ ...message, content: "Still the same height" })),
    );
    expect(readHeight).not.toHaveBeenCalled();
    expect(scrollTo).not.toHaveBeenCalled();
    const follow = observers.find(
      (observer) => observer.targets.includes(scroller) && observer.targets.includes(dock),
    )!;
    act(() => follow.grew());
    expect(scroller.scrollTop).toBe(1500);
    expect(readHeight).toHaveBeenCalled();
    expect(scrollIntoView).not.toHaveBeenCalled();
    scrollTo.mockRestore();
    scrollIntoView.mockRestore();
  });

  /**
   * The transcript's scroller, a screen long and scrolled to its end, and the
   * dock over it. With a message in it: an empty conversation reads from its top
   * and is not followed at all.
   */
  async function scrollerAndDock(observers: ReturnType<typeof observeSizes>) {
    mount();
    await screen.findByRole("button", { name: "Voice input" });
    act(() =>
      useChatStore.getState().addMessage({
        id: "m-1",
        role: "assistant",
        content: "Send the invoice",
        timestamp: new Date(),
      }),
    );
    const dock = screen.getByRole("textbox").closest("[data-chat-dock]") as HTMLElement;
    const scroller = dock.previousElementSibling as HTMLElement;
    expect(scroller).toHaveClass("overflow-y-auto");
    Object.defineProperty(scroller, "scrollHeight", { configurable: true, value: 2000 });
    Object.defineProperty(scroller, "clientHeight", { configurable: true, value: 500 });
    // Establish the measured extent before simulating native user scrolling.
    act(() => {
      for (const observer of observers) if (observer.targets.includes(scroller)) observer.grew();
    });
    return { dock, scroller };
  }

  function growDock(observers: ReturnType<typeof observeSizes>, dock: HTMLElement): void {
    Object.defineProperty(dock, "offsetHeight", { configurable: true, value: 148 });
    act(() => {
      for (const observer of observers) if (observer.targets.includes(dock)) observer.grew();
    });
  }

  it("keeps the normal composer and its transcript clearance while a question is pending", async () => {
    const observers = observeSizes();
    const { dock, scroller } = await scrollerAndDock(observers);
    const region = dock.querySelector<HTMLElement>("[data-chat-composer-region]")!;
    Object.defineProperty(dock, "offsetHeight", {
      configurable: true,
      get: () => (region.hidden ? 56 : 180),
    });
    const resize = () =>
      act(() => {
        for (const observer of observers) if (observer.targets.includes(dock)) observer.grew();
      });
    resize();
    expect(scroller.style.paddingBottom).toBe("180px");
    receive("model_request_start", {});
    receive("thinking_delta", { content: "Choosing a format" });
    receive("ask_user", {
      questions: [{ question: "Choose a format", options: [{ label: "List" }] }],
    });
    expect(region).toBeVisible();
    resize();
    expect(scroller.style.paddingBottom).toBe("180px");
    expect(screen.getAllByRole("group", { name: "Question from the assistant" })).toHaveLength(1);
  });

  it("keeps a reader at the bottom there when the dock grows, as when a call gives the composer back", async () => {
    const observers = observeSizes();
    const { dock, scroller } = await scrollerAndDock(observers);
    scroller.scrollTop = 1500;

    growDock(observers, dock);

    expect(scroller.style.paddingBottom).toBe("148px");
    expect(scroller.scrollTop).toBe(1500);
  });

  it("leaves a reader who scrolled up where they are when the dock grows", async () => {
    const observers = observeSizes();
    const { dock, scroller } = await scrollerAndDock(observers);
    // From the foot, then up: a scroll up is what lets go.
    scroller.scrollTop = 1500;
    fireEvent.scroll(scroller);
    scroller.scrollTop = 200;
    fireEvent.scroll(scroller);

    growDock(observers, dock);

    expect(scroller.style.paddingBottom).toBe("148px");
    expect(scroller.scrollTop).toBe(200);
  });
});

describe("the chat container - delegation panels across a conversation switch", () => {
  it("holds a question until the test panel's draft has saved", async () => {
    // Codex on #2062: a draft test runs what is stored, so one sent mid-save
    // tested the previous spec.
    socket.send.mockClear();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const at = (holdSending: boolean) => (
      <QueryClientProvider client={client}>
        <ChatContainer prompt={{ id: 1, text: "Refunds?" }} holdSending={holdSending} />
      </QueryClientProvider>
    );
    const { rerender } = render(at(true));
    await act(async () => {});
    const asked = () =>
      socket.send.mock.calls.filter(([frame]) => JSON.stringify(frame).includes("Refunds?"));
    expect(asked()).toHaveLength(0);

    rerender(at(false));
    await act(async () => {});
    expect(asked()).toHaveLength(1);
  });

  it("sends a pick made while the draft saved once it has", async () => {
    socket.send.mockClear();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const at = (holdSending: boolean) => (
      <QueryClientProvider client={client}>
        <ChatContainer
          holdSending={holdSending}
          emptyState={(onPick) => (
            <button type="button" onClick={() => onPick("Who are you?")}>
              pick
            </button>
          )}
        />
      </QueryClientProvider>
    );
    const { rerender } = render(at(true));
    await act(async () => {});
    fireEvent.click(screen.getByRole("button", { name: "pick" }));
    const asked = () =>
      socket.send.mock.calls.filter(([frame]) => JSON.stringify(frame).includes("Who are you?"));
    expect(asked()).toHaveLength(0);

    rerender(at(false));
    await act(async () => {});
    expect(asked()).toHaveLength(1);
  });

  it("leaves one conversation's specialists behind when another is opened", async () => {
    // The report: finish a delegated turn in one conversation, then pick another from
    // the sidebar *without sending anything*. Sending was the only thing that cleared
    // the panels, so the previous thread's delegate, its brief and its cost were drawn
    // under the new thread's transcript.
    useConversationStore.getState().setCurrentConversationId("c-a");
    mount();
    runDelegatedTurn();
    // The delegate's own name and cost, not the chrome around them: every page here
    // renders its empty state when a query fails, so an assertion on a heading is an
    // assertion on nothing.
    expect(
      await screen.findByRole("button", { name: /Quarterly report researcher/ }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Quarterly report researcher/ }));
    expect(screen.getByText(/\$0\.0042/)).toBeInTheDocument();

    act(() => {
      useConversationStore.getState().setCurrentConversationId("c-b");
    });

    expect(screen.queryByText("Quarterly report researcher")).not.toBeInTheDocument();
    expect(screen.queryByText(/\$0\.0042/)).not.toBeInTheDocument();
  });

  it("keeps the panels of the turn that is still streaming when it names its conversation", async () => {
    // A first turn creates the conversation and learns the id from
    // `conversation_created` mid-stream. That is this conversation being named, not
    // another being opened, and clearing there would take the panels of the turn the
    // reader is watching.
    mount();
    receive("model_request_start", {});
    receive("subagent_start", {
      kind: "subagent_start",
      task_id: "t-1",
      subagent: "quarterly-report-researcher",
      depth: 0,
      mode: "async",
      prompt: "read the three filings and list what changed",
      parent_task_id: null,
    });

    receive("conversation_created", { conversation_id: "c-new" });

    expect(
      await screen.findByRole("button", { name: /Quarterly report researcher/ }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Quarterly report researcher/ }));
    expect(screen.getAllByText("read the three filings and list what changed")).toHaveLength(2);
  });
});

describe("the chat container - server dictation", () => {
  beforeEach(() => {
    organization.current = {
      id: "org-1",
      name: "Acme",
      dictation_max_seconds: 300,
    };
    // The engine is the agent's: its readiness says `server` once it is read.
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
  });

  it("shows the pill above the box while the recording is transcribed", async () => {
    dictation.phase = "transcribing";
    mount();

    // The pill floats once the agent's engine is read; nothing glows under the box.
    expect(await screen.findByText("0:42 of audio")).toBeInTheDocument();
    expect(screen.getByTestId("floating-pill")).toBeInTheDocument();
    expect(screen.queryByTestId("voice-glow")).toBeNull();
  });

  it("counts the upload in the pill", async () => {
    dictation.phase = "transcribing";
    dictation.upload = 42;
    mount();

    expect(await screen.findByText("Uploading 42%")).toBeInTheDocument();
  });

  it("shows no note for the words that landed: they are in the box", async () => {
    // `ChatInput`'s status region tells a screen reader "Inserted 2 words".
    dictation.inserted = true;
    mount();

    expect(await screen.findByRole("textbox")).toBeInTheDocument();
    expect(screen.queryByText("Inserted 2 words")).not.toBeInTheDocument();
  });

  it("puts a failure in the strip on top of the box, which loses its top corners", async () => {
    dictation.phase = "failed";
    dictation.reason = "provider_error";
    mount();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Transcription didn't finish.");
    expect(document.querySelector('[data-tour="chat-composer"]')).toHaveClass("rounded-t-none");
  });

  it.each([
    [
      "a Builder, who may fix the connection, what to check",
      "builder",
      "connections:manage",
      "Make sure its connection asks for json (set through the API), and check the connection's address.",
    ],
    [
      "an org:settings holder, who may not, to ask an admin",
      "custom",
      "org:settings",
      "Ask an organization admin to check the transcription server.",
    ],
  ])("tells %s on a server that answered no JSON", async (_label, role, permission, advice) => {
    // The fix is on the server's connection: `connections:manage`, not the
    // Voice settings `org:settings` opens.
    const fallback = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/me/permissions"
        ? Promise.resolve({
            organization_id: "org-1",
            role,
            is_app_admin: false,
            permissions: [{ permission, scope: "all" }],
          })
        : fallback(url),
    );
    dictation.phase = "failed";
    dictation.reason = "not_json";
    mount();

    const alert = await screen.findByRole("alert");
    await waitFor(() => expect(alert).toHaveTextContent(advice));
  });

  it("tells the recorder the format the agent's readiness names", async () => {
    // A deployment that accepts compressed audio, and an agent on a provider
    // that takes WebM: the backend says so, not a list of providers kept here.
    organization.current = { ...organization.current, speech_to_text_provider: "openai" };
    readiness.current = { ...readiness.current, provider: "groq", format: "webm" };
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    mount();

    await waitFor(() => expect(dictation.format).toBe("webm"));
    expect(get).toHaveBeenCalledWith("/agents/a-1/dictation");
  });

  it("records PCM WAV and has nowhere to send before an agent is chosen", () => {
    organization.current = null;
    useAgentSelectionStore.setState({ selectedAgentId: null });
    mount();

    expect(dictation.format).toBe("wav");
    expect(dictation.send).toBeNull();
  });

  it("sends a recording to the agent chosen", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    mount();
    const recording = new Blob(["a"], { type: "audio/webm" });

    const onProgress = vi.fn();

    await expect(
      dictation.send!(recording, 2, new AbortController().signal, onProgress),
    ).resolves.toBe("hello");
    expect(upload).toHaveBeenCalledWith("/agents/a-1/dictation", expect.any(FormData), {
      signal: expect.any(AbortSignal),
      onProgress,
    });
  });

  it("offers the microphone once the agent's readiness says yes", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    mount();

    const mic = await screen.findByRole("button", { name: "Voice input" });
    await waitFor(() => expect(mic).not.toHaveAttribute("aria-disabled"));
  });

  it("takes what another app shared into the message, once", async () => {
    useComposerIntentStore.setState({ shared: { id: 7, files: [], text: "from the browser" } });
    const view = mount();

    await waitFor(() => expect(screen.getByText("from the browser")).toBeInTheDocument());
    expect(useComposerIntentStore.getState().shared).toBeNull();
    view.unmount();
    mount();
    await screen.findByRole("button", { name: "Voice input" });
    expect(screen.queryByText("from the browser")).toBeNull();
  });

  it("starts dictating once when a phone shortcut asked, as soon as the engine is known", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    useComposerIntentStore.setState({ intent: "dictate" });
    mount();

    await waitFor(() => expect(dictation.start).toHaveBeenCalledOnce());
    expect(useComposerIntentStore.getState().intent).toBeNull();
  });

  it("uses the iPhone recorder for browser dictation and keeps the configured server provider", async () => {
    const { dictateOnIOS } = await import("@/lib/mobile/dictation");
    shell.ios = true;
    try {
      const server = { ...readiness.current, format: "webm" };
      readiness.current = { ...server, engine: "browser", requested: false };
      const view = mount();
      await waitFor(() => expect(dictation.send).toBe(dictateOnIOS));
      expect(dictation.format).toBe("wav");
      fireEvent.click(await screen.findByRole("button", { name: "Voice input" }));
      expect(dictation.start).toHaveBeenCalledOnce();
      expect(upload).not.toHaveBeenCalled();
      view.unmount();

      readiness.current = server;
      mount();
      await waitFor(() => expect(dictation.format).toBe("webm"));
      expect(dictation.send).not.toBe(dictateOnIOS);
    } finally {
      shell.ios = false;
    }
  });

  it("dictates in the browser for an agent whose switch is off or has no provider", async () => {
    readiness.current = { ...readiness.current, engine: "browser", requested: false };
    dictation.phase = "transcribing";
    mount();

    expect(await screen.findByRole("button", { name: "Voice input" })).toBeInTheDocument();
    await waitFor(() => expect(get).toHaveBeenCalledWith("/agents/a-1/dictation"));
    expect(screen.queryByText("0:42 of audio")).not.toBeInTheDocument();
  });

  it("shows browser dictation in the composer without a setup prompt", async () => {
    readiness.current = { ...readiness.current, engine: "browser", requested: false };
    class FakeRecognition {
      start = vi.fn();
      stop = vi.fn();
    }
    vi.stubGlobal("SpeechRecognition", FakeRecognition);
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    mount(undefined, true);
    await waitFor(() => expect(get).toHaveBeenCalledWith("/agents/a-1/dictation"));

    fireEvent.click(await screen.findByRole("button", { name: "Voice input" }));

    await waitFor(() => expect(screen.getByRole("group", { name: "Dictation" })).toBeVisible());
    expect(screen.getByText("Listening").closest("[data-tour=chat-composer]")).not.toBeNull();
    expect(screen.queryByRole("link", { name: "Open in the Agent Builder" })).toBeNull();
    vi.unstubAllGlobals();
  });

  it("cancels a recording when the agent leaves the server engine mid-sentence", async () => {
    dictation.phase = "recording";
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ChatContainer />
      </QueryClientProvider>,
    );
    await screen.findByRole("button", { name: "Stop and transcribe" });
    dictation.cancel.mockClear();

    readiness.current = { ...readiness.current, engine: "browser" };
    await act(() => client.invalidateQueries());

    // The bar with its Stop button is gone, so the recording goes with it.
    await waitFor(() => expect(dictation.cancel).toHaveBeenCalled());
    // Gone once the pill has finished leaving.
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Stop and transcribe" })).not.toBeInTheDocument(),
    );
  });

  it("draws no recording pill for the browser engine", async () => {
    readiness.current = { ...readiness.current, engine: "browser" };
    dictation.phase = "transcribing";
    mount();

    expect(await screen.findByRole("button", { name: "Voice input" })).toBeInTheDocument();
    expect(screen.queryByText("0:42 of audio")).not.toBeInTheDocument();
  });
});

describe("the chat container - a voice call (#54)", () => {
  const READY_VOICE = {
    available: true,
    unavailable: null,
    transport: "webrtc",
    provider: "openai",
    model: "gpt-realtime",
    cap_seconds: 600,
  };
  const LIVE_CALL = {
    ...initialCall,
    phase: "live",
    activity: "listening",
    callId: "c1",
    conversationId: "c-a",
    startedAt: Date.now(),
    capSeconds: 600,
  };

  /** The call button once the agent's readiness has said yes. */
  async function offeredCall(): Promise<HTMLElement> {
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Start a voice call" })).not.toHaveAttribute(
        "aria-disabled",
      ),
    );
    return screen.getByRole("button", { name: "Start a voice call" });
  }

  beforeEach(() => {
    const base = get.getMockImplementation() as (url: string) => Promise<unknown>;
    get.mockImplementation((url: string) =>
      /^\/agents\/[^/]+\/voice$/.test(url) ? Promise.resolve(READY_VOICE) : base(url),
    );
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  });

  afterEach(() => vi.unstubAllGlobals());

  it("offers no call before an agent is chosen", async () => {
    mount();
    await screen.findByRole("button", { name: "Voice input" });
    expect(screen.queryByRole("button", { name: "Start a voice call" })).toBeNull();
  });

  it("starts a call with the selected agent, in the conversation that is open", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    useConversationStore.getState().setCurrentConversationId("c-a");
    mount();
    fireEvent.click(await offeredCall());
    expect(voiceCall.start).toHaveBeenCalledWith({
      kind: "console",
      agentId: "a-1",
      conversationId: "c-a",
      transport: "webrtc",
    });
  });

  it("aborts browser dictation before dialing and ignores any late transcription", async () => {
    readiness.current = { ...readiness.current, engine: "browser", requested: false };
    const abort = vi.fn();
    let emitResult: (() => void) | undefined;
    class FakeRecognition {
      onresult: ((event: SpeechRecognitionEvent) => void) | null = null;
      abort = abort;
      start() {
        const alternative = { transcript: "late transcription", confidence: 1 };
        const result = Object.assign([alternative], { isFinal: true, item: () => alternative });
        emitResult = () =>
          this.onresult?.(
            Object.assign(new Event("result"), {
              resultIndex: 0,
              results: Object.assign([result], { item: () => result }),
            }),
          );
      }
    }

    vi.stubGlobal("SpeechRecognition", FakeRecognition);
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    mount(undefined, true);
    const call = await offeredCall();
    fireEvent.click(await screen.findByRole("button", { name: "Voice input" }));
    expect(await screen.findByRole("group", { name: "Dictation" })).toBeInTheDocument();
    fireEvent.click(call);

    expect(abort).toHaveBeenCalledOnce();
    expect(voiceCall.start).toHaveBeenCalledOnce();
    expect(abort).toHaveBeenCalledBefore(voiceCall.start);
    await act(async () => emitResult?.());
    expect(screen.getByRole("textbox", { name: /^Message / })).not.toHaveTextContent(
      "late transcription",
    );
  });

  it("starts the call a phone shortcut asked for once the agent can take one", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    useComposerIntentStore.setState({ intent: "call" });
    mount();
    await waitFor(() => expect(voiceCall.start).toHaveBeenCalledOnce());
    expect(useComposerIntentStore.getState().intent).toBeNull();
  });

  it("drops a shortcut's call the agent cannot take, leaving the button to say why", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    useComposerIntentStore.setState({ intent: "call" });
    const base = get.getMockImplementation() as (url: string) => Promise<unknown>;
    get.mockImplementation((url: string) =>
      /\/voice$/.test(url)
        ? Promise.resolve({ ...READY_VOICE, available: false, unavailable: "no_key" })
        : base(url),
    );
    mount();
    await waitFor(() => expect(useComposerIntentStore.getState().intent).toBeNull());
    expect(voiceCall.start).not.toHaveBeenCalled();
  });

  it("crosses the button out, with the reason, for an agent whose voice cannot take a call", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    const base = get.getMockImplementation() as (url: string) => Promise<unknown>;
    get.mockImplementation((url: string) =>
      /\/voice$/.test(url)
        ? Promise.resolve({ ...READY_VOICE, available: false, unavailable: "no_key" })
        : base(url),
    );
    mount();
    await waitFor(() =>
      expect(
        screen.getByRole("button", {
          name: "Start a voice call",
          description: /This agent's voice has no key/,
        }),
      ).toHaveAttribute("aria-disabled", "true"),
    );
    // In Send's place all the same: an empty composer has nothing to send.
    expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
  });

  it("turns the composer into the call bar while the call is on, so nothing is sent beside it", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    voiceCall.call = LIVE_CALL;
    const { container } = mount();
    expect(await screen.findByRole("group", { name: "Voice call" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "End call" })).toBeInTheDocument();
    // The composer is still mounted, so a draft survives the call - and closed.
    expect(container.querySelector('button[type="submit"]')).toBeDisabled();
    expect(screen.getByRole("textbox")).toHaveAttribute("aria-disabled", "true");
  });

  it("keeps an active call's hang-up control reachable when metadata cannot be read", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    useConversationStore.getState().setCurrentConversationId("c-not-listed");
    voiceCall.call = LIVE_CALL;
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url.endsWith("/metadata")
        ? Promise.reject(new Error("Access could not be checked"))
        : base(url),
    );
    mount();
    const end = await screen.findByRole("button", { name: "End call" });
    await waitFor(() => expect(get).toHaveBeenCalledWith("/conversations/c-not-listed/metadata"));
    expect(screen.getByRole("textbox")).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(end);
    expect(voiceCall.end).toHaveBeenCalled();
  });

  it("reads the transcript again in place as each spoken turn is saved", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    useConversationStore.getState().setCurrentConversationId("c-a");
    mount();
    fireEvent.click(await offeredCall());
    get.mockClear();
    const loading = vi.fn();
    const stop = useConversationStore.subscribe((state) => loading(state.isLoading));
    act(() => voiceCall.options.onTurnSaved?.());
    await waitFor(() =>
      expect(get).toHaveBeenCalledWith("/conversations/c-a/messages?latest=true&limit=101"),
    );
    stop();
    // Not the select path: nothing is cleared and no skeleton is drawn.
    expect(loading).not.toHaveBeenCalledWith(true);
  });

  it("opens the conversation a call started, and keeps reading it", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    mount();
    fireEvent.click(await offeredCall());
    act(() => voiceCall.options.onConversation?.("c-new"));
    expect(useConversationStore.getState().currentConversationId).toBe("c-new");
    get.mockClear();
    act(() => voiceCall.options.onTurnSaved?.());
    await waitFor(() =>
      expect(get).toHaveBeenCalledWith("/conversations/c-new/messages?latest=true&limit=101"),
    );
    expect(voiceCall.end).not.toHaveBeenCalled();
  });

  it("hangs a call up when another conversation is opened", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    useConversationStore.getState().setCurrentConversationId("c-a");
    mount();
    fireEvent.click(await offeredCall());
    act(() => useConversationStore.getState().setCurrentConversationId("c-b"));
    expect(voiceCall.end).toHaveBeenCalled();
    expect(voiceCall.dismiss).toHaveBeenCalled();
    // A saved turn from the old call no longer reloads the conversation on screen.
    get.mockClear();
    act(() => voiceCall.options.onTurnSaved?.());
    expect(get).not.toHaveBeenCalledWith("/conversations/c-b/messages?latest=true&limit=101");
  });

  it("hangs up a call started in a new chat when another conversation is opened before it is named", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    mount();
    fireEvent.click(await offeredCall());
    act(() => useConversationStore.getState().setCurrentConversationId("c-b"));
    expect(voiceCall.end).toHaveBeenCalled();
    // The server naming the call's conversation afterwards does not pull the person back.
    act(() => voiceCall.options.onConversation?.("c-new"));
    expect(useConversationStore.getState().currentConversationId).toBe("c-b");
  });

  /** The container, and a way to draw it again once the test changed the call. */
  function mountRedrawable() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const tree = () => (
      <QueryClientProvider client={client}>
        <ChatContainer />
      </QueryClientProvider>
    );
    const view = render(tree());
    return () => view.rerender(tree());
  }

  it("puts focus back on the call button when the call ends, if the bar took it with it", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    voiceCall.call = LIVE_CALL;
    const redraw = mountRedrawable();
    await offeredCall();
    expect(await screen.findByRole("group", { name: "Voice call" })).toHaveFocus();
    voiceCall.call = { ...LIVE_CALL, phase: "ended", endReason: "user", endedAt: Date.now() };
    act(() => redraw());
    expect(screen.getByRole("button", { name: "Start a voice call" })).toHaveFocus();
  });

  it("leaves focus where the person put it during the call", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    voiceCall.call = LIVE_CALL;
    const redraw = mountRedrawable();
    await offeredCall();
    const elsewhere = document.createElement("input");
    document.body.appendChild(elsewhere);
    elsewhere.focus();
    voiceCall.call = { ...LIVE_CALL, phase: "ended", endReason: "user", endedAt: Date.now() };
    act(() => redraw());
    expect(elsewhere).toHaveFocus();
    elsewhere.remove();
  });

  it("goes to the message box after ending a call to continue in text", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    voiceCall.call = {
      ...LIVE_CALL,
      approvalUnavailable: { tool: "send_invoice", args: { customer: "Acme" } },
    };
    const redraw = mountRedrawable();
    await offeredCall();
    fireEvent.click(screen.getByRole("button", { name: "End call, continue in text" }));
    expect(voiceCall.end).toHaveBeenCalled();
    voiceCall.call = { ...LIVE_CALL, phase: "ended", endReason: "user", endedAt: Date.now() };
    act(() => redraw());
    expect(screen.getByRole("textbox")).toHaveFocus();
  });

  it("shows the call's turns as they are spoken, without an empty state behind them", async () => {
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    voiceCall.call = {
      ...LIVE_CALL,
      captions: [{ turnId: "c1:1:user", part: 0, role: "user", text: "Hello there", final: false }],
    };
    mount();
    expect(await screen.findByTestId("voice-captions-visible")).toHaveTextContent("Hello there");
  });
});

describe("the chat container - where an empty conversation is scrolled", () => {
  it("holds a welcome at its top and follows the foot once a turn starts", async () => {
    // In the Architect's narrow window the welcome is taller than the pane, and
    // following the foot of an empty conversation scrolled its greeting and the
    // face above it out of view.
    const observers = observeSizes();
    const scrollTo = vi.spyOn(Element.prototype, "scrollTo");
    mount();
    expect(document.querySelector<HTMLElement>("[data-chat-scroller]")?.scrollTop).toBe(0);
    expect(scrollTo).not.toHaveBeenCalledWith(expect.objectContaining({ behavior: "smooth" }));

    act(() =>
      useChatStore
        .getState()
        .addMessage({ id: "m-1", role: "user", content: "Hi.", timestamp: new Date() }),
    );

    // Queried again on every attempt rather than held: on CI the node found first
    // was detached by the time it was asserted on (230 ms, well inside the
    // timeout), so what is checked is the message on screen, not one node.
    await waitFor(() => expect(screen.getByText("Hi.")).toBeInTheDocument());
    const dock = screen.getByRole("textbox").closest("[data-chat-dock]") as HTMLElement;
    const scroller = dock.previousElementSibling as HTMLElement;
    Object.defineProperty(scroller, "scrollHeight", { configurable: true, value: 1500 });
    const follow = observers.find(
      (observer) => observer.targets.includes(scroller) && observer.targets.includes(dock),
    )!;
    act(() => follow.grew());
    expect(scroller.scrollTop).toBe(1500);
    expect(scrollTo).not.toHaveBeenCalledWith(expect.objectContaining({ behavior: "smooth" }));
    scrollTo.mockRestore();
  });
});

describe("the chat container - who a reopened thread is addressed to", () => {
  /** Two threads, each had with one agent, as the listing reports them. */
  function listThreads() {
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url.startsWith("/conversations?")
        ? Promise.resolve({
            items: [
              { id: "c-fin", title: "Revenue", agents: [{ id: "a-fin", name: "Finance Analyst" }] },
              { id: "c-sup", title: "Refund", agents: [{ id: "a-sup", name: "Support Desk" }] },
            ],
            total: 2,
          })
        : base(url),
    );
  }

  it("addresses the composer to the agent the opened thread was had with", async () => {
    // The report: open a Finance Analyst thread with the Architect picked last,
    // and the composer said Architect - the next message would have gone to it.
    listThreads();
    useAgentSelectionStore.setState({ selectedAgentId: "a-architect" });
    useConversationStore.getState().setCurrentConversationId("c-fin");
    mount();

    await vi.waitFor(
      () => expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-fin"),
      SETTLE,
    );

    act(() => useConversationStore.getState().setCurrentConversationId("c-sup"));
    await vi.waitFor(
      () => expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-sup"),
      SETTLE,
    );
  });

  it("addresses a thread several agents answered to the one that answered last", async () => {
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url.startsWith("/conversations?")
        ? Promise.resolve({
            items: [
              {
                id: "c-both",
                title: "Revenue, then a customer email",
                agents: [
                  { id: "a-fin", name: "Finance Analyst" },
                  { id: "a-sup", name: "Support Desk" },
                ],
              },
            ],
            total: 1,
          })
        : base(url),
    );
    useAgentSelectionStore.setState({ selectedAgentId: "a-architect" });
    useConversationStore.getState().setCurrentConversationId("c-both");
    // The transcript as the page loads it, the last answer the Support Desk's.
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m2",
        conversation_id: "c-both",
        role: "assistant",
        content: "Here",
        created_at: "2026-10-14T10:00:00Z",
        agent_id: "a-fin",
      },
      {
        id: "m4",
        conversation_id: "c-both",
        role: "assistant",
        content: "Done",
        created_at: "2026-10-14T10:05:00Z",
        agent_id: "a-sup",
      },
    ] as never);
    mount();

    await vi.waitFor(
      () => expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-sup"),
      SETTLE,
    );
  });

  it("leaves a deliberate switch inside the thread alone", async () => {
    listThreads();
    useConversationStore.getState().setCurrentConversationId("c-fin");
    mount();
    await vi.waitFor(
      () => expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-fin"),
      SETTLE,
    );

    act(() => useAgentSelectionStore.getState().select("a-sup"));
    // A later listing of the same thread - a turn saved, a refetch - must not
    // take the composer back from the agent somebody just chose.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
    });

    expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-sup");
  });
});

describe("the chat container - an answer still being written after its person left", () => {
  // #2108: the question was asked, the tab closed, and the page opened again
  // while the server was still answering it.
  const LEFT = "c-left";
  let running: string | null;
  let runningRunIds: string[] | undefined;
  // How many reads of the transcript still find only the question.
  let unsaved: number;

  beforeEach(() => {
    running = new Date(Date.now() - 30_000).toISOString();
    runningRunIds = undefined;
    unsaved = Number.POSITIVE_INFINITY;
    window.history.replaceState(null, "", `/chat?id=${LEFT}`);
    const answered = vi.fn();
    get.mockImplementation((url: string) => {
      if (url.startsWith("/auth/me")) return Promise.resolve({ ...SIGNED_IN, access_token: "t-1" });
      if (url === "/me/permissions")
        return Promise.resolve({
          organization_id: "org-1",
          role: "member",
          is_app_admin: false,
          permissions: [],
        });
      if (url.startsWith("/conversations?"))
        return Promise.resolve({
          items: [
            {
              id: LEFT,
              title: "A rollout plan",
              created_at: new Date().toISOString(),
              updated_at: null,
              is_archived: false,
              running_since: running,
              running_run_ids: runningRunIds,
            },
          ],
          total: 1,
        });
      if (url === `/conversations/${LEFT}/messages?latest=true&limit=101`) {
        answered();
        const question = {
          id: "m-1",
          conversation_id: LEFT,
          role: "user",
          content: "Write me a rollout plan",
          created_at: new Date().toISOString(),
        };
        const answer = {
          id: "m-2",
          conversation_id: LEFT,
          role: "assistant",
          content: "Here is the rollout plan",
          created_at: new Date().toISOString(),
        };
        const items = unsaved-- > 0 ? [question] : [question, answer];
        return Promise.resolve({ items, total: items.length, cost: null });
      }
      if (url === "/conversations/background-tasks") return Promise.resolve([]);
      return Promise.resolve({ items: [], total: 0 });
    });
  });

  it("follows a running turn it lost sight of and reads its answer, by itself", async () => {
    useConversationStore.getState().setCurrentConversationId(LEFT);
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-1",
        conversation_id: LEFT,
        role: "user",
        content: "Write me a rollout plan",
        created_at: new Date().toISOString(),
      },
    ]);
    mount();
    // Its turn is drawn as going on, and nobody is asked to press anything.
    expect(await screen.findByText("Working out what you need")).toBeVisible();
    socket.send.mockClear();
    await waitFor(
      () => expect(socket.send).toHaveBeenCalledWith({ type: "attach", conversation_id: LEFT }),
      SETTLE,
    );
    unsaved = 0;
    expect(await screen.findByText("Here is the rollout plan", {}, SETTLE)).toBeVisible();
  });

  it("uses the persisted run start for a resumed stream and its sidebar clock", async () => {
    useConversationStore.getState().setCurrentConversationId(LEFT);
    const started = running!;
    useConversationStore.getState().setCurrentMessages([
      {
        id: "clock-question",
        conversation_id: LEFT,
        role: "user",
        content: "Check the project",
        created_at: new Date().toISOString(),
      },
    ]);
    mount();
    await screen.findByText("Working out what you need");
    receive("turn_attached", { conversation_id: LEFT });
    receive("model_request_start", {});
    receive("tool_call", { tool_name: "get_project", args: {}, tool_call_id: "read-1" });
    await waitFor(() => expect(useWorkingStore.getState().since[LEFT]).toBe(started));
  });

  it.each([
    [undefined, "Stop following", { type: "unfollow" }],
    [
      "owned-turn",
      "Stop generating",
      { type: "stop", conversation_id: LEFT, turn_id: "owned-turn" },
    ],
  ])(
    "labels and sends the available action for a followed turn (%s)",
    async (turnId, label, frame) => {
      useConversationStore.getState().setCurrentConversationId(LEFT);
      useConversationStore.getState().setCurrentMessages([
        {
          id: "m-1",
          conversation_id: LEFT,
          role: "user",
          content: "Write me a rollout plan",
          created_at: new Date().toISOString(),
        },
      ]);
      mount();
      await screen.findByText("Write me a rollout plan");
      receive("turn_attached", { conversation_id: LEFT, turn_id: turnId });

      await userEvent.click(screen.getByRole("button", { name: label }));

      expect(socket.send).toHaveBeenCalledWith(frame);
    },
  );

  it.each([false, true])(
    "settles a followed run before the sidebar listing refreshes (overlapping work: %s)",
    async (overlapping) => {
      runningRunIds = overlapping ? ["finished-run", "other-run"] : ["finished-run"];
      const originalGet = get.getMockImplementation()!;
      let holdList = false;
      const pendingList = Promise.withResolvers<{ items: unknown[]; total: number }>();
      const refreshList = vi.fn(() => pendingList.promise);
      get.mockImplementation((url: string) =>
        holdList && url.startsWith("/conversations?") ? refreshList() : originalGet(url),
      );
      useConversationStore.getState().setCurrentConversationId(LEFT);
      useChatListPreferencesStore.getState().setExpanded(SIGNED_IN.id, true);
      mount(undefined, false, <ConversationSidebar />);
      const sidebar = within(screen.getByRole("complementary"));
      await sidebar.findByRole("button", { name: "A rollout plan" });
      expect(await sidebar.findByText(/Working for /)).toBeVisible();
      holdList = true;
      unsaved = 0;

      receive("turn_attached", { conversation_id: LEFT });
      receive("model_request_start", {});
      receive("text_delta", { index: 0, content: "Here is the rollout plan" });
      receive("message_saved", { message_id: "m-2" });
      receive("complete", { conversation_id: LEFT, run_id: "finished-run" });

      expect(await screen.findByText("Here is the rollout plan")).toBeVisible();
      await waitFor(() => expect(refreshList).toHaveBeenCalled());
      expect(sidebar.queryByText(/Working for /)).not.toBeInTheDocument();
      if (overlapping) expect(sidebar.getByText("Working…")).toBeVisible();
      else expect(sidebar.queryByText("Working…")).not.toBeInTheDocument();

      receive("turn_followed_to_end", { conversation_id: LEFT, run_id: "finished-run" });
      running = overlapping ? new Date().toISOString() : null;
      runningRunIds = overlapping ? ["other-run"] : [];
      await act(async () => pendingList.resolve(await originalGet("/conversations?")));
      if (overlapping) expect(await sidebar.findByText(/Working for /)).toBeVisible();
    },
  );

  it("says the agent is still answering, and fetches the answer when its run ends", async () => {
    // The thread as a reload finds it: the question, and nothing after it.
    useConversationStore.getState().setCurrentConversationId(LEFT);
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-1",
        conversation_id: LEFT,
        role: "user",
        content: "Write me a rollout plan",
        created_at: new Date().toISOString(),
      },
    ]);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ChatContainer />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Working out what you need")).toBeInTheDocument();
    const reads = () =>
      get.mock.calls.filter(
        ([url]) => url === `/conversations/${LEFT}/messages?latest=true&limit=101`,
      );
    const before = reads().length;
    const question = screen.getByText("Write me a rollout plan");
    const observedLengths: number[] = [];
    const unsubscribe = useChatStore.subscribe((state) =>
      observedLengths.push(state.messages.length),
    );

    // The run ends: the next read of the list no longer says it is at work.
    running = null;
    await act(async () => {
      await client.invalidateQueries();
    });

    try {
      await vi.waitFor(() => expect(reads().length).toBeGreaterThan(before), SETTLE);
      expect(observedLengths).not.toContain(0);
      expect(screen.getByText("Write me a rollout plan")).toBe(question);
    } finally {
      unsubscribe();
    }
  });

  it("says nothing of an answer left behind while this tab holds the call that is the run", async () => {
    // A call is a run in its conversation, and while the agent thinks the last
    // spoken turn is the caller's: that is not a turn somebody walked away from.
    voiceCall.call = { ...initialCall, phase: "live", callId: "call-1", startedAt: Date.now() };
    useConversationStore.getState().setCurrentConversationId(LEFT);
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-1",
        conversation_id: LEFT,
        role: "user",
        content: "Write me a rollout plan",
        created_at: new Date().toISOString(),
      },
    ]);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ChatContainer />
      </QueryClientProvider>,
    );

    // The list that says the run is at work has been read.
    await vi.waitFor(
      () =>
        expect(get.mock.calls.some(([url]) => String(url).startsWith("/conversations?"))).toBe(
          true,
        ),
      SETTLE,
    );
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    expect(screen.queryByText("Working out what you need")).toBeNull();
  });

  it("says the opened chat was seen, though nothing in it was unread", async () => {
    // A project chat lists who has seen it, and a teammate's chat never reads as
    // unread to anyone but its owner - so opening it has to count by itself.
    useConversationStore.getState().setCurrentConversationId(LEFT);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ChatContainer />
      </QueryClientProvider>,
    );

    await vi.waitFor(
      () => expect(apiClient.post).toHaveBeenCalledWith(`/conversations/${LEFT}/read`, {}),
      SETTLE,
    );
  });

  it("reads again until the answer is there, when the run ended before it was saved", async () => {
    // The run's terminal event goes out when its row commits; the answer is
    // written after that, so the first read can still end in the question.
    useConversationStore.getState().setCurrentConversationId(LEFT);
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-1",
        conversation_id: LEFT,
        role: "user",
        content: "Write me a rollout plan",
        created_at: new Date().toISOString(),
      },
    ]);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ChatContainer />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Working out what you need")).toBeInTheDocument();

    running = null;
    unsaved = 1;
    await act(async () => {
      await client.invalidateQueries();
    });

    expect(await screen.findByText("Here is the rollout plan", {}, SETTLE)).toBeInTheDocument();
  });

  it("says the answer was lost when its run ended without one, and asks again", async () => {
    // The process running the turn died; the stale-run sweep closed the run and
    // nothing was ever written after the question (#2301).
    useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
    useConversationStore.getState().setCurrentConversationId(LEFT);
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-1",
        conversation_id: LEFT,
        role: "user",
        content: "Write me a rollout plan",
        created_at: new Date().toISOString(),
      },
    ]);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ChatContainer />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Working out what you need")).toBeInTheDocument();

    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      running = null;
      await act(async () => {
        await client.invalidateQueries();
      });
      // Every re-read the chat makes for a landing answer, and none lands.
      await act(async () => {
        await vi.advanceTimersByTimeAsync(16_000);
      });

      expect(screen.getByText(/stopped before it answered/)).toBeInTheDocument();
      expect(screen.queryByText("Working out what you need")).toBeNull();
      socket.send.mockClear();
      fireEvent.click(screen.getByRole("button", { name: "Ask again" }));
      expect(
        socket.send.mock.calls.some(([frame]) =>
          JSON.stringify(frame).includes("Write me a rollout plan"),
        ),
      ).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("the chat container - @-mentions (#2189)", () => {
  it.each(["own", "other-text", "other-file", "channel-text", "channel-file"])(
    "retries the failed participant respecting prompt ownership (%s)",
    async (source) => {
      useAgentSelectionStore.setState({ selectedAgentId: "a-first" });
      useConversationStore.getState().setCurrentConversationId("c-handoff");
      const common = { conversation_id: "c-handoff", created_at: "2026-10-01T12:00:00Z" };
      const history = [
        {
          ...common,
          id: "question",
          role: "user",
          content: "Review @First",
          ...(source.startsWith("channel")
            ? { author: { platform: "slack", display_name: "ada" } }
            : {
                sender: {
                  user_id: source === "own" ? SIGNED_IN.id : "other",
                  name: "Sender",
                  has_avatar: false,
                  avatar_color: null,
                },
              }),
          parts: [
            {
              type: "mention",
              mention_kind: "participant",
              mention_id: "a-first",
              text: "First",
            },
          ],
          files: source.endsWith("-text")
            ? []
            : [
                {
                  id: "file-1",
                  filename: "paste.txt",
                  mime_type: "text/plain",
                  file_type: "text",
                },
              ],
        },
        {
          ...common,
          id: "answer",
          role: "assistant",
          agent_id: "a-first",
          content: "Passing it on",
        },
        {
          ...common,
          id: "failure",
          role: "assistant",
          agent_id: "a-second",
          content: "",
          run_status: "failed",
          run_error: "Model not found",
        },
      ] satisfies RawMessage[];
      useConversationStore.getState().setCurrentMessages(history);
      mount();
      if (source.endsWith("-file")) {
        // The controls come with the right to write, and Retry would come with them.
        await screen.findByRole("button", { name: "Chat controls" });
        expect(screen.getByText("Model not found")).toBeVisible();
        expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
        return;
      }
      const retry = await screen.findByRole("button", { name: "Retry" });
      act(() => useAgentSelectionStore.getState().select("a-first"));
      await userEvent.click(retry);
      await waitFor(() =>
        expect(socket.send).toHaveBeenCalledWith(
          expect.objectContaining({
            ...(source === "own" ? { retry_of: "question", file_ids: ["file-1"] } : {}),
            agent_id: "a-second",
            message: "Review @First",
          }),
        ),
      );
      const sent = socket.send.mock.calls
        .map(([frame]) => frame as Record<string, unknown>)
        .find((frame) => frame.message === "Review @First");
      if (source.endsWith("-text")) {
        expect(sent).not.toHaveProperty("retry_of");
        return;
      }
      expect(sent).not.toHaveProperty("mentions");
      expect(useChatStore.getState().messages.filter((m) => m.role === "user")).toHaveLength(1);
    },
  );

  it("sends what was picked with the message and draws it on the question", async () => {
    // Found live: the composer held the chip, and the container's send dropped it.
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/agents/a-chief/chat-mentions"
        ? Promise.resolve({
            items: [{ kind: "agent", id: "a-fin", name: "Finance Analyst" }],
            total: 1,
          })
        : base(url),
    );
    chooseAgent("a-chief");
    socket.send.mockClear();
    mount();

    const box = screen.getByRole("textbox");
    await userEvent.type(box, "Ask @fin");
    const option = await screen.findByRole("option", { name: /Finance Analyst/ });
    fireEvent.mouseDown(option);
    expect(messageOf(box)).toBe("Ask @Finance Analyst ");
    await userEvent.type(box, "about margins");
    fireEvent.submit(box.closest("form")!);

    const sent = socket.send.mock.calls.map(([frame]) => frame as Record<string, unknown>);
    const turn = sent.find((frame) => frame.message === "Ask @Finance Analyst about margins");
    expect(turn?.mentions).toEqual([{ kind: "agent", id: "a-fin" }]);
    // On the question, where it was written.
    expect(await screen.findByTitle("Finance Analyst")).toBeInTheDocument();
  });
});

describe("the chat container - late transcript reconciliation", () => {
  function stored(id: string, role: "user" | "assistant", content: string) {
    return { id, role, content, conversation_id: "c-race", created_at: "2026-10-01T12:00:00Z" };
  }

  async function openQuestion() {
    useConversationStore.getState().setCurrentConversationId("c-race");
    useConversationStore
      .getState()
      .setCurrentMessages([stored("question", "user", "Initial question")]);
    mount();
    await screen.findByText("Initial question");
    receive("turn_attached", { conversation_id: "c-race" });
    receive("model_request_start", {});
  }

  it("keeps the next streamed bubble when the previous turn's late history lands", async () => {
    await openQuestion();
    receive("text_delta", { index: 0, content: "First answer" });
    receive("message_saved", { message_id: "first-answer" });
    receive("complete", {});
    let finish!: (value: unknown) => void;
    const fallback = get.getMockImplementation()!;
    get.mockImplementation((path: string) =>
      path.includes("/messages")
        ? new Promise((resolve) => {
            finish = resolve;
          })
        : fallback(path),
    );
    receive("turn_followed_to_end", { conversation_id: "c-race" });
    receive("turn_attached", { conversation_id: "c-race" });
    receive("turn_prompt", {
      conversation_id: "c-race",
      message_id: "second-question",
      content: "Next question",
      sender: { user_id: "u-1", name: "Kacper" },
    });
    receive("model_request_start", {});
    receive("text_delta", { index: 0, content: "Second answer" });
    await act(async () =>
      finish({
        items: [
          stored("question", "user", "Initial question"),
          stored("first-answer", "assistant", "First answer"),
        ],
        total: 2,
        cost: null,
      }),
    );
    receive("text_delta", { index: 0, content: " continues" });
    expect(useChatStore.getState().messages.at(-1)?.content).toBe("Second answer continues");
    receive("final_result", { output: "Second answer continues" });
    receive("complete", {});
    expect(await screen.findByText("Second answer continues")).toBeVisible();
  });

  it("renders one prompt and answer when a transcript recovers a lost persistence acknowledgement", async () => {
    const sender = { user_id: "u-1", name: "Kacper", has_avatar: false, avatar_color: null };
    useConversationStore.getState().setCurrentConversationId("c-race");
    useConversationStore.getState().setCurrentMessages([stored("anchor", "user", "Earlier")]);
    mount();
    await screen.findByText("Earlier");
    act(() => {
      useChatStore.getState().addMessage({
        id: "local-question",
        role: "user",
        content: "Question after reconnect",
        timestamp: new Date(),
        conversationId: "c-race",
        sender,
        clientMessageId: "nonce",
        isTemporaryId: true,
      });
      useChatStore.getState().addMessage({
        id: "local-answer",
        role: "assistant",
        content: "Partial result",
        timestamp: new Date(),
        conversationId: "c-race",
        isTemporaryId: true,
      });
    });
    act(() =>
      useConversationStore.getState().setCurrentMessages([
        stored("anchor", "user", "Earlier"),
        {
          ...stored("saved-question", "user", "Question after reconnect"),
          sender,
          client_message_id: "nonce",
        },
        stored("saved-answer", "assistant", "Finished result"),
      ]),
    );
    expect(await screen.findByText("Finished result")).toBeVisible();
    expect(screen.getAllByText("Question after reconnect")).toHaveLength(1);
    expect(screen.queryByText("Partial result")).not.toBeInTheDocument();
    expect(useChatStore.getState().messages.map((message) => message.id)).toEqual([
      "anchor",
      "saved-question",
      "saved-answer",
    ]);
  });

  it("retains an unsaved result and its error when following ends", async () => {
    await openQuestion();
    receive("text_delta", { index: 0, content: "Unsaved answer" });
    receive("error", { message: "Could not persist this answer" });
    const fallback = get.getMockImplementation()!;
    get.mockImplementation((path: string) =>
      path.includes("/messages")
        ? Promise.resolve({
            items: [stored("question", "user", "Initial question")],
            total: 1,
            cost: null,
          })
        : fallback(path),
    );
    receive("complete", {});
    receive("turn_followed_to_end", { conversation_id: "c-race" });
    await waitFor(() =>
      expect(get).toHaveBeenCalledWith(
        expect.stringContaining("/conversations/c-race/messages?latest=true"),
      ),
    );
    await act(async () => {});
    expect(useChatStore.getState().messages.at(-1)?.content).toContain("Unsaved answer");
    expect(useChatStore.getState().messages.at(-1)).toMatchObject({
      runFailed: true,
      runError: "Could not persist this answer",
    });
    expect(await screen.findByText(/Could not persist this answer/)).toBeVisible();
  });
});

it("loads earlier messages from the transcript control without losing the current page", async () => {
  const current = {
    id: "m-2",
    role: "user" as const,
    content: "Current page",
    conversation_id: "paged",
    created_at: "2026-10-01T12:00:00Z",
  };
  useConversationStore.getState().setCurrentConversationId("paged");
  useConversationStore.getState().setCurrentMessages([current], null, true);
  const fallback = get.getMockImplementation()!;
  let finish!: (value: unknown) => void;
  get.mockImplementation((path: string) =>
    path.includes("before=m-2")
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : fallback(path),
  );
  mount();
  const button = await screen.findByRole("button", { name: "Load earlier messages" });
  fireEvent.click(button);
  expect(button).toBeDisabled();
  await act(async () =>
    finish({ items: [{ ...current, id: "m-1", content: "Earlier page" }], total: 2, cost: null }),
  );
  expect(await screen.findByText("Earlier page")).toBeVisible();
  expect(screen.getByText("Current page")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Load earlier messages" })).not.toBeInTheDocument();
});

describe("routine answers arriving in the open source conversation", () => {
  it("rereads a matching private delivery in place and deduplicates repeated announcements", async () => {
    const original = {
      id: "before-routine",
      run_id: "worker-run",
      role: "assistant",
      content: "Already here",
      conversation_id: "source-chat",
      created_at: "2026-11-02T10:00:00Z",
    };
    useConversationStore.getState().setCurrentConversationId("source-chat");
    useConversationStore.getState().setCurrentMessages([original] as never);
    let deliveredText = "Approved routine result";
    const fallback = get.getMockImplementation()!;
    get.mockImplementation((path: string) =>
      path.startsWith("/conversations/source-chat/messages")
        ? Promise.resolve({
            items: [original, { ...original, id: "routine-result", content: deliveredText }],
            total: 2,
            cost: null,
          })
        : fallback(path),
    );
    mount();
    await screen.findByText("Already here");
    const delivered: ChangeEvent = {
      organization_id: "org-1",
      resource: "conversation",
      id: "source-chat",
      action: "updated",
      surface: "run",
      actor_user_id: "u-1",
      actor_name: null,
      origin_tab: null,
    };
    await act(async () => announceChange({ ...delivered, id: "another-chat" }));
    expect(screen.queryByText("Approved routine result")).not.toBeInTheDocument();
    await act(async () => announceChange({ ...delivered, organization_id: "other-org" }));
    expect(screen.queryByText("Approved routine result")).not.toBeInTheDocument();
    await act(async () => announceChange(delivered));
    expect(await screen.findByText("Approved routine result")).toBeVisible();
    await act(async () => announceChange(delivered));
    await waitFor(() => expect(screen.getAllByText("Approved routine result")).toHaveLength(1));
    deliveredText = "Worker continuation reached another approval";
    await act(async () => announceChange({ ...delivered, resource: "run", id: "worker-run" }));
    expect(await screen.findByText(deliveredText)).toBeVisible();
    expect(useConversationStore.getState().currentConversationId).toBe("source-chat");
  });
});

it("keeps the draft focused when tapping dock buttons while leaving keyboard focus available", async () => {
  chooseAgent();
  mount();
  const editor = await screen.findByRole("textbox", { name: /^Message / });
  await userEvent.type(editor, "An unsent phone draft");
  const send = screen.getByRole("button", { name: "Send message" });
  expect(editor).toHaveFocus();
  expect(fireEvent.mouseDown(send)).toBe(false);
  expect(editor).toHaveFocus();
  act(() => send.focus());
  expect(send).toHaveFocus();
  expect(messageOf(editor)).toBe("An unsent phone draft");
});

describe("the chat container - forking a conversation (#2762)", () => {
  function listOwnedBy(owner: string, forkedFrom: unknown = null) {
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url.startsWith("/conversations?")
        ? Promise.resolve({
            items: [{ id: "c-mine", title: "Pricing", user_id: owner, forked_from: forkedFrom }],
            total: 1,
          })
        : base(url),
    );
    useConversationStore.getState().setCurrentConversationId("c-mine");
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-answer",
        conversation_id: "c-mine",
        role: "assistant",
        content: "Start at 10.",
        created_at: "2026-11-06T10:00:00Z",
      },
    ] as never);
  }

  it("lets the owner fork at an answer, and opens the fork", async () => {
    listOwnedBy(SIGNED_IN.id);
    vi.mocked(apiClient.post).mockResolvedValue({ id: "c-fork", title: "Pricing" });
    mount();

    await openLastMenu();
    await userEvent.click(screen.getByRole("menuitem", { name: "Fork into a new conversation" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/conversations/c-mine/fork", {
        message_id: "m-answer",
      }),
    );
    await waitFor(() =>
      expect(useConversationStore.getState().currentConversationId).toBe("c-fork"),
    );
  });

  it("names where the owner's fork came from, and opens it", async () => {
    listOwnedBy(SIGNED_IN.id, { conversation_id: "c-source", message_id: "m-1", title: "Plans" });
    mount();

    await userEvent.click(await screen.findByRole("button", { name: "Plans" }, SETTLE));

    await waitFor(() =>
      expect(useConversationStore.getState().currentConversationId).toBe("c-source"),
    );
  });

  it("starts one fork however often it is clicked while that one is being made", async () => {
    listOwnedBy(SIGNED_IN.id);
    let finish: (value: unknown) => void = () => undefined;
    vi.mocked(apiClient.post).mockReturnValue(new Promise((resolve) => (finish = resolve)));
    mount();
    await openLastMenu();
    await userEvent.click(screen.getByRole("menuitem", { name: "Fork into a new conversation" }));
    await openLastMenu();
    const forking = screen.getByRole("menuitem", { name: "Forking conversation…" });
    expect(forking).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(forking);
    finish({ id: "c-fork", title: "Pricing" });

    await waitFor(() =>
      expect(useConversationStore.getState().currentConversationId).toBe("c-fork"),
    );
    expect(
      vi.mocked(apiClient.post).mock.calls.filter(([path]) => String(path).endsWith("/fork")),
    ).toHaveLength(1);
  });

  it("offers no fork in somebody else's thread", async () => {
    listOwnedBy("someone-else");
    mount();

    await screen.findByText("Start at 10.", undefined, SETTLE);
    await openLastMenu();
    expect(screen.queryByRole("menuitem", { name: "Fork into a new conversation" })).toBeNull();
  });
});

describe("the chat container - a conversation shared with the reader", () => {
  /** Open a conversation the reader's own listing does not hold, as its metadata describes it. */
  function openShared(metadata: Record<string, unknown> | Promise<never>) {
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/conversations/c-theirs/metadata"
        ? metadata instanceof Promise
          ? metadata
          : Promise.resolve({ id: "c-theirs", title: "Their plan", ...metadata })
        : url.startsWith("/conversations?")
          ? Promise.resolve({ items: [], total: 0 })
          : base(url),
    );
    useConversationStore.getState().setCurrentConversationId("c-theirs");
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-1",
        conversation_id: "c-theirs",
        role: "assistant",
        content: "Here is the plan.",
        created_at: "2026-11-06T10:00:00Z",
      },
    ] as never);
  }

  it("disables a pending approval after the thread becomes read-only", async () => {
    openShared({ share_permission: "view", is_archived: false });
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/me/permissions"
        ? Promise.resolve({
            organization_id: "org-1",
            role: "admin",
            permissions: [{ permission: "approvals:decide", scope: "all" }],
          })
        : base(url),
    );
    mount();
    await screen.findByText("Shared with you as read-only", undefined, SETTLE);
    receive("tool_approval_required", {
      run_id: "shared-run",
      action_requests: [
        { id: "approval", tool_call_id: "send", tool_name: "send_email", args: {} },
      ],
      review_configs: [],
    });
    const approve = await screen.findByRole("button", { name: "Send email" });
    expect(approve).toBeDisabled();
    expect(approve.closest("[data-chat-approval-overlay]")).toHaveClass("absolute", "bottom-full");
    expect(approve.closest("[data-chat-composer-region]")).toBeNull();
    expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();
  });

  it("offers no message box to somebody it was shared with to read", async () => {
    openShared({ share_permission: "view", is_archived: false });
    mount();

    expect(
      await screen.findByText("Shared with you as read-only", undefined, SETTLE),
    ).toBeVisible();
    expect(screen.queryByRole("textbox")).toBeNull();
    receive("conversation_created", { conversation_id: "c-theirs" });
    expect(useConversationStore.getState().createdConversationId).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button", { name: /regenerate/i })).toBeNull();
  });

  it("keeps the message box for somebody it was shared with to edit", async () => {
    openShared({ share_permission: "edit", is_archived: false });
    const { container } = mount(undefined, true);

    await waitFor(
      () => expect(screen.getByRole("textbox")).not.toHaveAttribute("aria-disabled", "true"),
      SETTLE,
    );
    expect(screen.queryByText("Shared with you as read-only")).toBeNull();
    // Neither sharing nor a status is theirs, which leaves the menu nothing to open for.
    expect(chatMenu(container)).toBeDisabled();
  });

  it("says an archived shared thread is archived, even to somebody who may edit it", async () => {
    openShared({ share_permission: "edit", is_archived: true });
    mount();

    expect(
      await screen.findByText("This conversation is archived", undefined, SETTLE),
    ).toBeVisible();
    expect(screen.getByRole("textbox")).toHaveAttribute("aria-disabled", "true");
  });

  it("lets nothing be written before it knows what the reader may do", async () => {
    openShared(new Promise<never>(() => {}));
    mount();

    // The composer is already there, in its place, without a word about the check.
    const composer = await screen.findByRole("textbox", undefined, SETTLE);
    expect(composer).toHaveAttribute("aria-disabled", "true");
    expect(composer.closest(".composer-box")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText(/access/i)).toBeNull();
    // Not archived, and not said to be: it is only not known yet.
    expect(screen.queryByText("This conversation is archived")).toBeNull();
  });

  it("keeps access failures visible and offers a retry without enabling writes", async () => {
    openShared(Promise.reject(new Error("offline")) as Promise<never>);
    mount();

    expect(
      await screen.findByText("Could not verify access to this conversation", undefined, SETTLE),
    ).toBeVisible();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByRole("button", { name: "Retry" })).toBeVisible();
    const previous = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/conversations/c-theirs/metadata"
        ? Promise.resolve({ id: "c-theirs", share_permission: "edit", is_archived: false })
        : previous(url),
    );
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(
      () => expect(screen.getByRole("textbox")).not.toHaveAttribute("aria-disabled", "true"),
      SETTLE,
    );
    expect(screen.queryByText("Could not verify access to this conversation")).toBeNull();
  });

  it("keeps a linked room in its own layout while messages and access arrive separately", async () => {
    const room = roomFixture({ id: "c-room", name: "Launch", member_count: 2 });
    const text = "Team update";
    const transcript = Promise.withResolvers<void>();
    const metadata = Promise.withResolvers<void>();
    const read = get.getMockImplementation()!;
    get.mockImplementation(async (url: string) => {
      if (url.startsWith("/rooms?joined=true")) return { items: [room], total: 1 };
      if (url.startsWith("/conversations/c-room/messages?")) {
        await transcript.promise;
        return {
          items: [
            {
              id: "message",
              conversation_id: room.id,
              content: text,
              role: "user",
              created_at: "2026-11-06T10:00:00Z",
            },
          ],
          total: 1,
          cost: null,
        };
      }
      if (url === "/conversations/c-room/metadata") {
        await metadata.promise;
        return { id: room.id, user_id: null, kind: "room", is_archived: false };
      }
      return read(url);
    });
    window.history.replaceState(null, "", "/chat?id=c-room");
    const { container } = mount(room.id, true, <ConversationSidebar />);

    await waitFor(() =>
      expect(container.querySelector("[data-room-transcript]")).toHaveAttribute(
        "aria-busy",
        "true",
      ),
    );
    // Known from the person's own rooms, the name is there before anything it holds.
    expect(screen.getByRole("heading", { name: new RegExp(room.name) })).toBeVisible();
    expect(container.querySelector("[data-chat-floating-controls]")).toBeNull();
    // The composer already stands in its place, taking nothing yet.
    expect(screen.getByRole("textbox")).toHaveAttribute("aria-disabled", "true");
    await act(async () => transcript.resolve());
    await waitFor(() => expect(get).toHaveBeenCalledWith("/conversations/c-room/metadata"));
    expect(screen.queryByText(text)).toBeNull();
    expect(container.querySelector("[data-room-transcript]")).toHaveAttribute("aria-busy", "true");
    await act(async () => metadata.resolve());
    expect(await screen.findByText(text)).toBeVisible();
    expect(container.querySelector("[data-room-transcript]")).not.toHaveAttribute("aria-busy");
    expect(screen.getByRole("textbox")).not.toHaveAttribute("aria-disabled", "true");
  });

  it("opens a chat in a chat's width while the rooms are still being read", async () => {
    const read = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url.startsWith("/rooms?joined=true") ? new Promise(() => {}) : read(url),
    );
    window.history.replaceState(null, "", "/chat?id=c-1");
    const { container } = mount("c-1", true);
    await screen.findByRole("textbox");
    expect(container.querySelector(".chat-content-rail")).not.toBeNull();
    expect(container.querySelector(".chat-room-rail")).toBeNull();
  });

  it("closes an open chat that quotes a room when the organization disables Rooms", async () => {
    openShared({
      share_permission: "view",
      is_archived: false,
      kind: "chat",
      requires_rooms: true,
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryDefaults(qk.organizations.list(), { staleTime: Infinity });
    client.setQueryData(qk.organizations.list(), [{ id: "org-1", rooms_enabled: true }]);
    render(
      <QueryClientProvider client={client}>
        <ChatContainer requestedConversationId="c-theirs" />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Here is the plan.", undefined, SETTLE)).toBeVisible();

    act(() => {
      client.setQueryData(qk.organizations.list(), [{ id: "org-1", rooms_enabled: false }]);
    });

    expect(await screen.findByText("Rooms are disabled for this organization.")).toBeVisible();
    expect(screen.queryByText("Here is the plan.")).toBeNull();
  });

  it("sends an old chat link to a room on to the room, answer and language kept", async () => {
    openShared({ user_id: null, kind: "room", is_archived: false });
    window.history.replaceState(null, "", "/pl/chat?id=c-theirs&message=m-9#reply");
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <ChatContainer redirectRooms requestedConversationId="c-theirs" />
      </QueryClientProvider>,
    );

    await waitFor(
      () => expect(router.replace).toHaveBeenCalledWith("/pl/room?id=c-theirs&message=m-9#reply"),
      SETTLE,
    );
    // A bare /chat afterwards starts clean instead of coming back here.
    expect(useConversationStore.getState().currentConversationId).toBeNull();
  });

  it("leaves an AI chat's link on the chat page", async () => {
    openShared({ share_permission: "edit", is_archived: false });
    window.history.replaceState(null, "", "/chat?id=c-theirs");
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <ChatContainer redirectRooms requestedConversationId="c-theirs" />
      </QueryClientProvider>,
    );

    await waitFor(
      () => expect(screen.getByRole("textbox")).not.toHaveAttribute("aria-disabled", "true"),
      SETTLE,
    );
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("lets a room's members write to each other, with nobody to pick to answer", async () => {
    // A room has no owner on the row; its members read and write it.
    const user = userEvent.setup();
    openShared({ user_id: null, kind: "room", is_archived: false });
    mount();

    const editor = await screen.findByRole("textbox", undefined, SETTLE);
    await waitFor(() => expect(editor).not.toHaveAttribute("aria-disabled", "true"), SETTLE);
    expect(screen.queryByRole("button", { name: /^Agent: / })).toBeNull();
    expect(screen.queryByText("Messages in rooms are coming soon.")).toBeNull();

    await user.type(editor, "Friday works{Enter}");
    const sentFrames = socket.send.mock.calls.map(([frame]) => frame as Record<string, unknown>);
    expect(sentFrames).toContainEqual(
      expect.objectContaining({
        type: "room_message",
        conversation_id: "c-theirs",
        message: "Friday works",
      }),
    );
    expect(sentFrames.some((frame) => frame.type === undefined && "agent_id" in frame)).toBe(false);
  });

  it("lets a room's members keep writing while an agent's call waits for approval", async () => {
    // The call waits for whoever asked; people talking to each other wait for nobody.
    const user = userEvent.setup();
    openShared({ user_id: null, kind: "room", is_archived: false });
    const read = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/runs/room-run/parked"
        ? Promise.resolve([
            {
              id: "approval",
              tool_call_id: "send",
              tool_name: "send_email",
              args: {},
              may_decide: false,
            },
          ])
        : read(url),
    );
    mount();
    const editor = await screen.findByRole("textbox", undefined, SETTLE);
    await waitFor(() => expect(editor).not.toHaveAttribute("aria-disabled", "true"), SETTLE);

    act(() =>
      useChatStore.getState().addMessage({
        id: "asked",
        role: "assistant",
        content: "",
        timestamp: new Date(),
        runId: "room-run",
        toolCalls: [{ id: "send", name: "send_email", args: {}, status: "awaiting_approval" }],
      }),
    );
    await waitFor(() => expect(get).toHaveBeenCalledWith("/runs/room-run/parked"), SETTLE);

    await user.type(editor, "Who asked for that?{Enter}");
    expect(editor).not.toHaveAttribute("aria-disabled", "true");
    expect(socket.send).toHaveBeenCalledWith(
      expect.objectContaining({ type: "room_message", message: "Who asked for that?" }),
    );
  });

  it.each([null, "a-1"])(
    "offers only runnable agents to a room with selection %s",
    async (selection) => {
      const user = userEvent.setup();
      openShared({ user_id: null, kind: "room", is_archived: false });
      const read = get.getMockImplementation()!;
      get.mockImplementation((url: string) =>
        url === "/agents"
          ? Promise.resolve({
              items: [
                { id: "a-1", name: "AgenticOS", slug: "agenticos", status: "published" },
                { id: "a-2", name: "Writer", slug: "writer", status: "published" },
                { id: "a-3", name: "Unavailable", status: "published", can_run: false },
                { id: "a-4", name: "Personal", status: "published", personal_model_key: true },
              ],
              total: 4,
            })
          : read(url),
      );
      // Nobody answers a room by default, so the picked agent is offered too.
      useAgentSelectionStore.setState({ selectedAgentId: selection });
      mount();

      const editor = await screen.findByRole("textbox", undefined, SETTLE);
      await waitFor(() => expect(editor).not.toHaveAttribute("aria-disabled", "true"), SETTLE);
      await user.type(editor, "@");
      expect(await screen.findByRole("option", { name: /Writer/ })).toBeVisible();
      expect(screen.queryByRole("option", { name: /Unavailable/ })).not.toBeInTheDocument();
      expect(screen.queryByRole("option", { name: /Personal/ })).not.toBeInTheDocument();
      await user.click(screen.getByRole("option", { name: /AgenticOS/ }));
      await user.type(editor, " what shipped?{Enter}");

      await waitFor(() =>
        expect(socket.send).toHaveBeenCalledWith(
          expect.objectContaining({
            agent_id: "a-1",
            conversation_id: "c-theirs",
            message: expect.stringContaining("what shipped?"),
          }),
        ),
      );
      expect(
        socket.send.mock.calls.some(
          ([frame]) => (frame as Record<string, unknown>).type === "room_message",
        ),
      ).toBe(false);
    },
  );

  it("keeps a late refusal on screen after switching back to the original room", async () => {
    const user = userEvent.setup();
    openShared({ user_id: null, kind: "room", is_archived: false });
    mount();
    const editor = await screen.findByRole("textbox", undefined, SETTLE);
    await waitFor(() => expect(editor).not.toHaveAttribute("aria-disabled", "true"), SETTLE);
    await user.type(editor, "Hold for Monday{Enter}");
    const post = socket.send.mock.calls.find(([frame]) => frame.type === "room_message")?.[0];
    expect(post).toBeDefined();
    act(() => useConversationStore.getState().setCurrentConversationId("c-b"));
    receive("error", {
      message: "Room archived",
      code: "room_message_refused",
      client_message_id: post.client_message_id,
    });
    expect(screen.queryByText(/Room archived/)).toBeNull();
    act(() => useConversationStore.getState().setCurrentConversationId("c-theirs"));
    expect(await screen.findByText(/Room archived/, undefined, SETTLE)).toBeVisible();
    expect(screen.getByText("Hold for Monday")).toBeVisible();
  });

  it.each(["thread", "room", "unavailable"])(
    "keeps a drawing's confirmed follow-up with its room agent (%s)",
    async (where) => {
      const user = userEvent.setup();
      vi.stubGlobal(
        "IntersectionObserver",
        class extends IntersectionObserver {
          constructor(
            visible: (entries: { target: Element; isIntersecting: boolean }[]) => void,
            options?: IntersectionObserverInit,
          ) {
            super(() => {}, options);
            // The test viewport includes the drawing. Other observers stay idle.
            if (options?.rootMargin === "320px")
              this.observe = (target: Element) => visible([{ target, isIntersecting: true }]);
          }
        },
      );
      onTestFinished(() => {
        vi.unstubAllGlobals();
      });
      openShared({ user_id: null, kind: "room", is_archived: false });
      const read = get.getMockImplementation()!;
      get.mockImplementation((url: string) =>
        url === "/agents"
          ? Promise.resolve({
              items: [{ id: "artist", name: "Artist", slug: "artist", status: "published" }],
              total: 1,
            })
          : read(url),
      );
      mount();
      await screen.findByRole("textbox", undefined, SETTLE);
      act(() => {
        useChatStore
          .getState()
          .addMessage({ id: "topic", role: "user", content: "Update it", timestamp: new Date() });
        useChatStore.getState().addMessage({
          id: "drawing",
          role: "assistant",
          content: "Plan",
          timestamp: new Date(),
          agentId: where === "unavailable" ? "missing" : "artist",
          replyTo:
            where === "thread"
              ? { messageId: "topic", role: "user", excerpt: "Update it" }
              : undefined,
          toolCalls: [
            {
              id: "room-drawing",
              name: "draw",
              status: "completed",
              args: {
                title: "Rollout diagram",
                kind: "svg",
                height: 400,
                content: '<svg viewBox="0 0 10 10"><rect/></svg>',
              },
            },
          ],
        });
      });
      if (where === "thread")
        await user.click(await screen.findByRole("button", { name: "1 reply" }, SETTLE));
      const figure = await screen.findByRole("figure", { name: "Rollout diagram" }, SETTLE);
      const frame = await waitFor(() => {
        const node = figure.querySelector("iframe");
        if (!node?.contentWindow) throw new Error("Drawing has not mounted");
        return node;
      });
      act(() => {
        window.dispatchEvent(
          new MessageEvent("message", {
            source: frame.contentWindow,
            data: {
              type: "agenticos:follow-up",
              text: "Adjust it",
              agent_id: "other",
              reply_to: "other",
            },
          }),
        );
      });
      if (where === "unavailable") {
        expect(screen.queryByTestId("follow-up-text")).toBeNull();
        return;
      }
      const request = await screen.findByTestId("follow-up-text");
      expect(request).toHaveTextContent("Adjust it");
      await user.click(within(figure).getByRole("button", { name: "Send" }));
      await waitFor(() =>
        expect(socket.send).toHaveBeenCalledWith(
          expect.objectContaining({
            agent_id: "artist",
            message: "Adjust it",
            mentions: [{ kind: "participant", id: "artist" }],
          }),
        ),
      );
      const post = socket.send.mock.calls
        .map(([item]) => item)
        .find((item) => item.message === "Adjust it");
      expect(post.reply_to).toBe(where === "thread" ? "topic" : undefined);
    },
  );

  it("resolves a visual revision in the thread against its drawing on the room line", async () => {
    const user = userEvent.setup();
    openShared({ user_id: null, kind: "room", is_archived: false });
    mount();
    await screen.findByRole("textbox", undefined, SETTLE);
    act(() => {
      useChatStore.getState().addMessage({
        id: "drawing",
        role: "assistant",
        content: "Plan",
        timestamp: new Date(),
        toolCalls: [
          {
            id: "base-drawing",
            name: "draw",
            status: "completed",
            args: {
              title: "Rollout diagram",
              kind: "svg",
              height: 400,
              content: '<svg viewBox="0 0 10 10"><rect/></svg>',
            },
          },
        ],
      });
      useChatStore.getState().addMessage({
        id: "topic",
        role: "user",
        content: "Update it",
        timestamp: new Date(),
      });
      useChatStore.getState().addMessage({
        id: "update",
        role: "assistant",
        content: "Updated",
        timestamp: new Date(),
        replyTo: { messageId: "topic", role: "user", excerpt: "Update it" },
        toolCalls: [
          {
            id: "revision",
            name: "revise_visual",
            status: "completed",
            args: { visual_id: "base-drawing", edits: [{ old: "<rect/>", new: "<circle/>" }] },
          },
        ],
      });
    });
    await user.click(await screen.findByRole("button", { name: "1 reply" }, SETTLE));
    const thread = await screen.findByRole("complementary", { name: "Thread" });
    expect(await within(thread).findByRole("figure", { name: "Rollout diagram" })).toBeVisible();
  });

  it("keeps a draft and keyboard focus with its own root while other replies arrive", async () => {
    const user = userEvent.setup();
    openShared({ user_id: null, kind: "room", is_archived: false });
    mount();
    await screen.findByRole("textbox", undefined, SETTLE);
    function postMessage(id: string, root?: string) {
      receive("room_message", {
        conversation_id: "c-theirs",
        message: {
          id,
          conversation_id: "c-theirs",
          role: "user",
          content: "Topic " + id,
          created_at: "2026-11-06T10:06:00Z",
          sender: { user_id: "u-anna", name: "Anna", has_avatar: false, avatar_color: null },
          ...(root
            ? { reply_to: { message_id: root, role: "user", excerpt: "Topic " + root } }
            : {}),
        },
      });
    }
    postMessage("a");
    postMessage("a-1", "a");
    postMessage("b");
    postMessage("b-1", "b");
    const links = await screen.findAllByRole("button", { name: "1 reply" });
    await user.click(links[0]!);
    const editor = () => screen.getByRole("textbox", { name: "Reply in the thread, @ to mention" });
    await user.type(editor(), "For A");
    postMessage("a-2", "a");
    expect(editor()).toHaveFocus();
    await user.click(links[1]!);
    expect(editor()).not.toHaveTextContent("For A");
    await user.type(editor(), "For B");
    await user.click(screen.getByRole("button", { name: "2 replies" }));
    expect(editor()).toHaveTextContent("For A");
    await user.type(editor(), "{Enter}");
    await waitFor(() =>
      expect(socket.send).toHaveBeenCalledWith(
        expect.objectContaining({ type: "room_message", message: "For A", reply_to: "a" }),
      ),
    );
    await user.click(links[1]!);
    expect(editor()).toHaveTextContent("For B");
    expect(socket.send).not.toHaveBeenCalledWith(
      expect.objectContaining({ message: "For A", reply_to: "b" }),
    );
  });

  it("follows a growing thread independently, pausing for history until the reader replies", async () => {
    const observers = observeSizes();
    try {
      const user = userEvent.setup();
      openShared({ user_id: null, kind: "room", is_archived: false });
      mount();
      await screen.findByRole("textbox", undefined, SETTLE);
      act(() => {
        useChatStore.getState().addMessage({
          id: "topic",
          role: "user",
          content: "When?",
          timestamp: new Date(),
        });
        useChatStore.getState().addMessage({
          id: "reply",
          role: "assistant",
          content: "Tomorrow",
          timestamp: new Date(),
          replyTo: { messageId: "topic", role: "user", excerpt: "When?" },
        });
      });
      await user.click(await screen.findByRole("button", { name: "1 reply" }, SETTLE));
      const thread = await screen.findByRole("complementary", { name: "Thread" });
      const scroller = thread.querySelector<HTMLElement>("[data-thread-scroller]")!;
      const resize = observers.find(
        ({ targets }) =>
          targets.includes(scroller) && targets.includes(scroller.firstElementChild!),
      )!;
      let height = 1200;
      Object.defineProperty(scroller, "scrollHeight", { configurable: true, get: () => height });
      act(() => resize.grew());
      expect(scroller.scrollTop).toBe(1200);
      fireEvent.wheel(scroller, { deltaY: -10 });
      scroller.scrollTop = 90;
      height = 1500;
      act(() => resize.grew());
      expect(scroller.scrollTop).toBe(90);

      await user.type(
        within(thread).getByRole("textbox", { name: "Reply in the thread, @ to mention" }),
        "Thanks{Enter}",
      );
      expect(scroller.scrollTop).toBe(1500);
      height = 1600;
      act(() => resize.grew());
      expect(scroller.scrollTop).toBe(1600);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("reads a room's replies in a thread beside it, and writes into that thread", async () => {
    const user = userEvent.setup();
    openShared({ user_id: null, kind: "room", is_archived: false });
    mount();
    await screen.findByRole("textbox", undefined, SETTLE);
    const anna = { user_id: "u-anna", name: "Anna", has_avatar: false, avatar_color: null };
    receive("room_message", {
      conversation_id: "c-theirs",
      message: {
        id: "m-2",
        conversation_id: "c-theirs",
        role: "user",
        content: "Shipping Friday?",
        created_at: "2026-11-06T10:05:00Z",
        sender: anna,
      },
    });
    receive("room_message", {
      conversation_id: "c-theirs",
      message: {
        id: "m-3",
        conversation_id: "c-theirs",
        role: "user",
        content: "Friday works.",
        created_at: "2026-11-06T10:06:00Z",
        sender: anna,
        reply_to: { message_id: "m-2", role: "user", excerpt: "Shipping Friday?", sender: anna },
      },
    });

    // The reply is under its message, not in the room's own line.
    expect(await screen.findByText("Shipping Friday?")).toBeVisible();
    expect(screen.queryByText("Friday works.")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "1 reply" }));

    // Docked beside the room, not over it: both can be written in at once.
    const thread = await screen.findByRole("complementary", { name: "Thread" });
    expect(within(thread).getByText("Friday works.")).toBeVisible();
    receive("typing", { conversation_id: "c-theirs", person: anna, thread_id: "m-2" });
    expect(within(thread).getByText(/Anna is typing/)).toBeVisible();
    expect(screen.getAllByText(/Anna is typing/)).toHaveLength(1);
    expect(within(thread).getByText("Shipping Friday?")).toBeVisible();
    const editor = within(thread).getByRole("textbox", {
      name: "Reply in the thread, @ to mention",
    });
    await user.type(editor, "Great{Enter}");

    await waitFor(() =>
      expect(socket.send).toHaveBeenCalledWith(
        expect.objectContaining({ type: "room_message", message: "Great", reply_to: "m-2" }),
      ),
    );
    const room = screen.getAllByRole("textbox").find((box) => !thread.contains(box));
    await user.type(room!, "Lunch?{Enter}");
    await waitFor(() =>
      expect(socket.send).toHaveBeenLastCalledWith(
        expect.objectContaining({ type: "room_message", message: "Lunch?" }),
      ),
    );
    expect(socket.send.mock.lastCall?.[0]).not.toHaveProperty("reply_to");
    expect(thread).toBeVisible();
  });

  it("clears a withdrawn message while keeping the thread link reachable", async () => {
    openShared({ user_id: null, kind: "room", is_archived: false });
    mount();
    await screen.findByRole("textbox", undefined, SETTLE);
    const root = {
      id: "removed-root",
      conversation_id: "c-theirs",
      role: "user",
      content: "Secret draft",
      created_at: "2026-11-06T10:05:00Z",
    };
    receive("room_message", { conversation_id: "c-theirs", message: root });
    receive("room_message", {
      conversation_id: "c-theirs",
      message: {
        ...root,
        id: "retained",
        content: "Thanks!",
        reply_to: { message_id: root.id, role: "user", excerpt: root.content },
      },
    });
    expect(await screen.findByText(root.content)).toBeVisible();
    receive("room_removed", { conversation_id: "c-theirs", message_ids: [root.id] });
    expect(await screen.findByText("Message deleted")).toBeVisible();
    expect(screen.queryByText(root.content)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /1 reply/ }));
    expect(await screen.findByText("Thanks!")).toBeVisible();
  });

  async function openThreadBesideRoom() {
    openShared({ user_id: null, kind: "room", is_archived: false });
    const root: ConversationMessage = {
      id: "request",
      conversation_id: "c-theirs",
      role: "user",
      content: "Check the plan",
      created_at: "2026-11-06T10:00:00Z",
    };
    const started = "2026-11-06T10:01:00Z";
    useConversationStore.getState().setCurrentMessages([
      root,
      {
        id: "reply",
        conversation_id: root.conversation_id,
        role: "assistant",
        content: "Checking the schedule.",
        created_at: started,
        reply_to: { message_id: root.id, role: root.role, excerpt: root.content },
        tool_calls: [
          {
            id: "lookup",
            message_id: "reply",
            tool_call_id: "calendar",
            tool_name: "browser_open",
            args: { url: "https://example.com/schedule" },
            started_at: started,
            status: "running",
          },
        ],
      },
    ]);
    mount("c-theirs", true);
    await userEvent.click(await screen.findByRole("button", { name: "1 reply" }, SETTLE));
    return screen.findByRole("complementary", { name: "Thread" });
  }

  it("sends a file drop to only the room or the thread under the pointer", async () => {
    const thread = await openThreadBesideRoom();
    const main = screen.getAllByRole("textbox").find((editor) => !thread.contains(editor))!;
    const reply = within(thread).getByText("Checking the schedule.");
    const drop = (target: HTMLElement, filename: string) => {
      const file = new File(["draft"], filename, { type: "text/plain" });
      const stored = {
        id: filename,
        filename,
        mime_type: file.type,
        file_type: "text",
        text: "draft",
      };
      upload.mockResolvedValueOnce(stored);
      const dataTransfer = { types: ["Files"], files: [file], getData: () => "" };
      fireEvent.dragEnter(target, { dataTransfer });
      fireEvent.dragOver(target, { dataTransfer });
      const overlay = screen.getByTestId("file-drop-overlay");
      expect(thread.contains(overlay)).toBe(thread.contains(target));
      fireEvent.drop(target, { dataTransfer });
    };

    drop(reply, "thread.txt");
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(1));
    expect(upload).toHaveBeenCalledWith("/rooms/c-theirs/files", expect.any(File));
    expect(await within(thread).findByText("thread.txt")).toBeVisible();
    expect(screen.getAllByText("thread.txt")).toHaveLength(1);
    drop(main, "main.txt");
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(2));
    expect(await screen.findByText("main.txt")).toBeVisible();
    expect(within(thread).queryByText("main.txt")).toBeNull();
    expect(screen.queryByTestId("file-drop-overlay")).toBeNull();
  });

  it("reopens the live browser from a room thread after the panel is closed", async () => {
    const thread = await openThreadBesideRoom();
    receive("browser_opened", {
      kind: "browser_opened",
      call_id: "calendar",
      step: 0,
      navigable: true,
      title: "Live schedule",
      url: "https://example.com/schedule",
    });
    const control = await within(thread).findByRole("button", { name: "Live schedule" });
    if (control.getAttribute("aria-expanded") === "true") await userEvent.click(control);
    expect(control).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(control);
    await waitFor(() => expect(control).toHaveAttribute("aria-expanded", "true"));
  });

  it("opens the App published inside a room thread without copying its reply into the room", async () => {
    openShared({ user_id: null, kind: "room", is_archived: false });
    const read = get.getMockImplementation()!;
    const view = "/apps/board/view?version_id=version-1";
    get.mockImplementation((url: string) =>
      url === view
        ? Promise.resolve({ url: "about:blank", version: { id: "version-1" }, live: false })
        : read(url),
    );
    const root: ConversationMessage = {
      id: "request",
      conversation_id: "c-theirs",
      role: "user",
      content: "Build a dashboard",
      created_at: "2026-11-06T10:00:00Z",
    };
    const published = "2026-11-06T10:01:00Z";
    useConversationStore.getState().setCurrentMessages([
      root,
      {
        id: "reply",
        conversation_id: root.conversation_id,
        role: "assistant",
        content: "See the dashboard.",
        created_at: published,
        reply_to: { message_id: root.id, role: root.role, excerpt: root.content },
        tool_calls: [
          {
            id: "tool",
            message_id: "reply",
            tool_call_id: "publish",
            tool_name: "publish_artifact",
            args: {},
            started_at: published,
            status: "completed",
            result: JSON.stringify({
              kind: "artifact",
              artifact_id: "board",
              version_id: "version-1",
              version: 1,
              title: "Sales dashboard",
            }),
          },
        ],
      },
    ]);
    mount("c-theirs", true);

    await userEvent.click(await screen.findByRole("button", { name: "1 reply" }, SETTLE));
    const thread = await screen.findByRole("complementary", { name: "Thread" });
    expect(within(thread).getByText("See the dashboard.")).toBeVisible();
    expect(screen.getAllByText("See the dashboard.")).toHaveLength(1);
    const preview = within(thread).getByRole("button", { name: /Preview .*Sales dashboard/ });
    await userEvent.click(preview);
    await waitFor(() => expect(get).toHaveBeenCalledWith(view));
    expect(preview).toHaveAttribute("aria-expanded", "true");
    expect(document.getElementById(preview.getAttribute("aria-controls") ?? "")).toHaveAttribute(
      "data-workspace-panel",
      "apps",
    );
    await userEvent.keyboard("{Escape}");
    expect(preview).toHaveAttribute("aria-expanded", "false");
    expect(thread).toBeVisible();
  });

  it("opens the thread a linked reply is in, so a mention's notice lands on it", async () => {
    openShared({ user_id: null, kind: "room", is_archived: false });
    const anna = { user_id: "u-anna", name: "Anna", has_avatar: false, avatar_color: null };
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-2",
        conversation_id: "c-theirs",
        role: "user",
        content: "Shipping Friday?",
        created_at: "2026-11-06T10:05:00Z",
        sender: anna,
      },
      {
        id: "m-3",
        conversation_id: "c-theirs",
        role: "user",
        content: "Friday works.",
        created_at: "2026-11-06T10:06:00Z",
        sender: anna,
        reply_to: { message_id: "m-2", role: "user", excerpt: "Shipping Friday?", sender: anna },
      },
    ] as never);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ChatContainer requestedConversationId="c-theirs" requestedMessageId="m-3" />
      </QueryClientProvider>,
    );

    const thread = await screen.findByRole("complementary", { name: "Thread" }, SETTLE);
    expect(within(thread).getByText("Friday works.")).toBeVisible();
  });

  it.each([true, false])("loads an older thread only on request (linked %s)", async (linked) => {
    // The reply is on the latest page and its thread began before it: the thread
    // cannot open until its first message is read too.
    openShared({ user_id: null, kind: "room", is_archived: false });
    const anna = { user_id: "u-anna", name: "Anna", has_avatar: false, avatar_color: null };
    const root = {
      id: "m-2",
      conversation_id: "c-theirs",
      role: "user",
      content: "Shipping Friday?",
      created_at: "2026-11-06T10:05:00Z",
      sender: anna,
    };
    useConversationStore.getState().setCurrentMessages(
      [
        {
          id: "m-3",
          conversation_id: "c-theirs",
          role: "user",
          content: "Friday works.",
          created_at: "2026-11-06T10:06:00Z",
          sender: anna,
          reply_to: { message_id: "m-2", role: "user", excerpt: "Shipping Friday?", sender: anna },
        },
      ] as never,
      null,
      true,
    );
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url.startsWith("/conversations/c-theirs/messages?") && url.includes("before=m-3")
        ? Promise.resolve({ items: [root] })
        : base(url),
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ChatContainer
          requestedConversationId="c-theirs"
          requestedMessageId={linked ? "m-3" : null}
        />
      </QueryClientProvider>,
    );

    if (!linked) {
      const earlier = await screen.findByRole(
        "button",
        { name: /Thread .*Shipping Friday/ },
        SETTLE,
      );
      expect(get.mock.calls.some(([url]) => String(url).includes("before=m-3"))).toBe(false);
      await userEvent.click(earlier);
    }
    const thread = await screen.findByRole("complementary", { name: "Thread" }, SETTLE);
    expect(within(thread).getByText("Friday works.")).toBeVisible();
    expect(within(thread).getByText("Shipping Friday?")).toBeVisible();
  });

  it("leaves a failed run's outcome in the room, not under the message heading its thread", async () => {
    const user = userEvent.setup();
    openShared({ user_id: null, kind: "room", is_archived: false });
    const anna = { user_id: "u-anna", name: "Anna", has_avatar: false, avatar_color: null };
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-1",
        conversation_id: "c-theirs",
        role: "user",
        content: "@Scout how much stock is left?",
        sender: anna,
        run_id: "r-1",
        run_status: "failed",
        created_at: "2026-11-06T10:00:00Z",
      },
      {
        id: "m-2",
        conversation_id: "c-theirs",
        role: "assistant",
        content: "",
        agent_id: "a-scout",
        run_id: "r-1",
        run_status: "failed",
        created_at: "2026-11-06T10:00:05Z",
      },
      {
        id: "m-3",
        conversation_id: "c-theirs",
        role: "user",
        content: "Same question here.",
        reply_to: { message_id: "m-1", role: "user", excerpt: "how much stock", sender: anna },
        created_at: "2026-11-06T10:01:00Z",
      },
    ] as never);
    mount();

    await user.click(await screen.findByRole("button", { name: "1 reply" }, SETTLE));

    // The agent's answer is in the room, under the question: the thread's copy of
    // the question is not where its run ended, and must not say nobody answered.
    const thread = await screen.findByRole("complementary", { name: "Thread" });
    expect(within(thread).getByText("Same question here.")).toBeVisible();
    expect(within(thread).queryByText("The agent did not answer.")).toBeNull();
  });

  it("asks the agent whose message heads a thread, unnamed, from the thread", async () => {
    const user = userEvent.setup();
    openShared({ user_id: null, kind: "room", is_archived: false });
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-1",
        conversation_id: "c-theirs",
        role: "assistant",
        content: "Booked for Friday.",
        agent_id: "a-scout",
        created_at: "2026-11-06T10:00:00Z",
      },
      {
        id: "m-2",
        conversation_id: "c-theirs",
        role: "user",
        content: "Which room?",
        created_at: "2026-11-06T10:01:00Z",
        sender: { user_id: "u-anna", name: "Anna", has_avatar: false, avatar_color: null },
        reply_to: { message_id: "m-1", role: "assistant", excerpt: "Booked.", agent_id: "a-scout" },
      },
    ] as never);
    mount();

    await user.click(await screen.findByRole("button", { name: "1 reply" }, SETTLE));
    const thread = await screen.findByRole("complementary", { name: "Thread" });
    await user.type(within(thread).getByRole("textbox"), "And Monday?{Enter}");

    await waitFor(() =>
      expect(socket.send).toHaveBeenCalledWith(
        expect.objectContaining({ agent_id: "a-scout", reply_to: "m-1", message: "And Monday?" }),
      ),
    );
    await user.click(within(thread).getByRole("button", { name: "Close thread" }));
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "Thread" })).toBeNull());
  });

  it.each([false, true])(
    "sends a human room post on a phone before AI consent (lookup failed: %s)",
    async (failed) => {
      shell.ios = true;
      shell.consented = false;
      shell.consentFailed = failed;
      const user = userEvent.setup();
      openShared({ user_id: null, kind: "room", is_archived: false });
      try {
        mount();
        const box = await screen.findByRole("textbox", undefined, SETTLE);
        await user.type(box, "Team lunch?{Enter}");
        await waitFor(() =>
          expect(socket.send).toHaveBeenCalledWith(
            expect.objectContaining({ type: "room_message", message: "Team lunch?" }),
          ),
        );
        expect(
          screen.queryByRole("button", { name: "Agree and continue" }),
        ).not.toBeInTheDocument();
      } finally {
        shell.ios = false;
        shell.consented = true;
        shell.consentFailed = false;
      }
    },
  );

  it("keeps a thread's question to its agent behind consent to AI processing on a phone", async () => {
    // On a phone nothing reaches a provider before its reader agrees; a reply under
    // an agent's message asks that agent, so it is held like the main composer.
    shell.ios = true;
    shell.consented = false;
    const user = userEvent.setup();
    openShared({ user_id: null, kind: "room", is_archived: false });
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-1",
        conversation_id: "c-theirs",
        role: "assistant",
        content: "Booked for Friday.",
        agent_id: "a-scout",
        created_at: "2026-11-06T10:00:00Z",
      },
      {
        id: "m-2",
        conversation_id: "c-theirs",
        role: "user",
        content: "Which room?",
        created_at: "2026-11-06T10:01:00Z",
        sender: { user_id: "u-anna", name: "Anna", has_avatar: false, avatar_color: null },
        reply_to: { message_id: "m-1", role: "assistant", excerpt: "Booked.", agent_id: "a-scout" },
      },
    ] as never);
    try {
      mount();

      await user.click(await screen.findByRole("button", { name: "1 reply" }, SETTLE));
      const thread = await screen.findByRole("complementary", { name: "Thread" });
      const box = within(thread).getByRole("textbox");
      await user.type(box, "And Monday?{Enter}");
      expect(box).toHaveTextContent("And Monday?");
      expect(within(thread).getByRole("button", { name: "Agree and continue" })).toBeVisible();

      await waitFor(() =>
        expect(toast.error).toHaveBeenCalledWith("Agree to AI processing below before sending."),
      );
      expect(socket.send).not.toHaveBeenCalledWith(
        expect.objectContaining({ message: "And Monday?" }),
      );
    } finally {
      shell.ios = false;
      shell.consented = true;
    }
  });

  function openRoomWithAgent(selection: string | null) {
    openShared({ user_id: null, kind: "room", is_archived: false });
    const read = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/rooms?joined=true&skip=0&limit=100"
        ? Promise.resolve({
            items: [roomFixture({ id: "c-theirs", name: "Launch", member_count: 2 })],
            total: 1,
          })
        : url === "/agents"
          ? Promise.resolve({
              items: [{ id: "a-1", name: "AgenticOS", slug: "agenticos", status: "published" }],
              total: 1,
            })
          : read(url),
    );
    useAgentSelectionStore.setState({ selectedAgentId: selection });
    mount();
  }

  it("asks for a message to a person by their name, without a room's sign", async () => {
    openRoomWithAgent(null);
    const read = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/rooms?joined=true&skip=0&limit=100"
        ? Promise.resolve({
            items: [
              roomFixture({
                id: "c-theirs",
                name: "Tomasz Wrona",
                direct: {
                  user_id: "u-2",
                  name: "Tomasz Wrona",
                  has_avatar: false,
                  avatar_color: null,
                },
              }),
            ],
            total: 1,
          })
        : read(url),
    );
    expect(
      await screen.findByRole("textbox", { name: "Message Tomasz Wrona" }, SETTLE),
    ).toBeInTheDocument();
  });

  it("keeps a phone draft when an explicit room mention needs consent", async () => {
    shell.ios = true;
    shell.consented = false;
    try {
      openRoomWithAgent(null);
      const box = await screen.findByRole(
        "textbox",
        { name: "Message #Launch, @ to mention" },
        SETTLE,
      );
      await userEvent.type(box, "Ask @age");
      fireEvent.mouseDown(await screen.findByRole("option", { name: /AgenticOS/ }));
      await userEvent.type(box, "about lunch");
      fireEvent.submit(box.closest("form")!);
      expect(messageOf(box)).toBe("Ask @AgenticOS about lunch");
      expect(screen.getByRole("button", { name: "Agree and continue" })).toBeVisible();
      expect(socket.send).not.toHaveBeenCalledWith(
        expect.objectContaining({ message: "Ask @AgenticOS about lunch" }),
      );
    } finally {
      shell.ios = false;
      shell.consented = true;
    }
  });

  it("asks for the first message in an empty room, not for a question to an agent", async () => {
    openShared({ user_id: null, kind: "room", is_archived: false });
    useConversationStore.getState().setCurrentMessages([]);
    const view = mount();

    expect(
      await screen.findByText(
        "Nothing here yet. Write the first message to the room.",
        undefined,
        SETTLE,
      ),
    ).toBeVisible();
    // The short-phone home layout puts this prompt behind the room header.
    expect(view.container.querySelector(".chat-home-column, .chat-empty-state")).toBeNull();
    expect(view.container.querySelector("[data-transcript]")).toHaveClass("h-full");
  });

  it("puts what an agent waits on under its message in a room, then who answered it", async () => {
    openShared({ user_id: null, kind: "room", is_archived: false });
    useConversationStore.getState().setCurrentMessages([
      {
        id: "m-1",
        conversation_id: "c-theirs",
        role: "assistant",
        content: "I will publish it once Ada says so.",
        created_at: "2026-11-06T10:00:00Z",
        run_id: "run-1",
        run_status: "awaiting_approval",
        tool_calls: [
          {
            tool_call_id: "tc-1",
            tool_name: "agenticos_publish_agent",
            args: {},
            status: "awaiting_approval",
          },
        ],
      },
    ] as never);
    const read = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/runs/run-1/parked"
        ? Promise.resolve([
            {
              id: "ar-1",
              tool_call_id: "tc-1",
              tool_name: "agenticos_publish_agent",
              tool_args: {},
              always_asks: true,
              platform_call: true,
              may_decide: false,
              may_approve: false,
              waits_for: { user_id: "u-ada", name: "Ada", has_avatar: false, avatar_color: null },
            },
          ])
        : read(url),
    );
    mount();

    const waiting = await screen.findByText("Waiting for Ada to answer this.", undefined, SETTLE);
    expect(waiting.closest("[data-room-approval]")).not.toBeNull();
    expect(document.querySelector("[data-chat-approval-overlay]")).toBeNull();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();

    receive("approval_decided", {
      conversation_id: "c-theirs",
      approval_id: "ar-1",
      run_id: "run-1",
      status: "approved",
      decided_by: { user_id: "u-ada", name: "Ada", has_avatar: false, avatar_color: null },
    });

    expect(await screen.findByText("Approved by Ada")).toBeVisible();
    expect(screen.queryByText("Waiting for Ada to answer this.")).toBeNull();
  });

  it("reads the same room again after a visit to New chat", async () => {
    openShared({ user_id: null, kind: "room", is_archived: false });
    mount();
    const read = "/conversations/c-theirs/read";
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith(read, expect.anything()));
    act(() => useConversationStore.getState().setCurrentConversationId(null));
    vi.mocked(apiClient.post).mockClear();
    act(() => useConversationStore.getState().setCurrentConversationId("c-theirs"));
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith(read, expect.anything()));
  });

  it("calls a room opened in a hidden tab read only once it is seen, and still open", async () => {
    const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    const seen = () => {
      visibility.mockReturnValue("visible");
      document.dispatchEvent(new Event("visibilitychange"));
    };
    openShared({ user_id: null, kind: "room", is_archived: false });
    mount();
    await screen.findByRole("textbox", undefined, SETTLE);
    const read = "/conversations/c-theirs/read";
    expect(apiClient.post).not.toHaveBeenCalledWith(read, expect.anything());
    act(seen);
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith(read, expect.anything()));

    vi.mocked(apiClient.post).mockClear();
    act(() => useConversationStore.getState().setCurrentConversationId(null));
    visibility.mockReturnValue("hidden");
    act(() => useConversationStore.getState().setCurrentConversationId("c-theirs"));
    act(() => useConversationStore.getState().setCurrentConversationId(null));
    act(seen);
    expect(apiClient.post).not.toHaveBeenCalledWith(read, expect.anything());
    visibility.mockRestore();
  });

  it("reads a teammate's room message as it arrives in the open room", async () => {
    openShared({ user_id: null, kind: "room", is_archived: false });
    mount();
    await screen.findByRole("textbox", undefined, SETTLE);
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/conversations/c-theirs/read",
        expect.anything(),
      ),
    );
    vi.mocked(apiClient.post).mockClear();

    receive("room_message", {
      conversation_id: "c-theirs",
      message: {
        id: "m-2",
        conversation_id: "c-theirs",
        role: "user",
        content: "Shipping Friday?",
        created_at: "2026-11-06T10:05:00Z",
        sender: { user_id: "u-anna", name: "Anna", has_avatar: false, avatar_color: null },
      },
    });

    expect(await screen.findByText("Shipping Friday?")).toBeVisible();
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenLastCalledWith("/conversations/c-theirs/read", {
        // Up to what is drawn: words still on their way stay unread.
        through: expect.arrayContaining(["m-2"]),
      }),
    );
  });

  it("reads what was missed while the room's connection was away", async () => {
    openShared({ user_id: null, kind: "room", is_archived: false });
    mount();
    await screen.findByRole("textbox", undefined, SETTLE);
    const connect = (isConnected: boolean) =>
      act(() => {
        socket.isConnected = isConnected;
        useChatStore.setState({ messages: [...useChatStore.getState().messages] });
      });
    connect(false);
    vi.mocked(apiClient.post).mockClear();
    connect(true);
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/conversations/c-theirs/read",
        expect.anything(),
      ),
    );
  });

  it.each(["owner", "member"] as const)(
    "offers a room's owner to add who a message named, and only tells a member (%s)",
    async (role) => {
      openShared({ user_id: null, kind: "room", is_archived: false });
      const read = get.getMockImplementation()!;
      get.mockImplementation((url: string) =>
        url === "/rooms?joined=true&skip=0&limit=100"
          ? Promise.resolve({ items: [roomFixture({ id: "c-theirs", my_role: role })], total: 1 })
          : read(url),
      );
      vi.mocked(apiClient.post).mockResolvedValue({ items: [], total: 0 });
      mount();
      await screen.findByRole("textbox", undefined, SETTLE);
      const absent = () =>
        receive("mentions_unreached", {
          conversation_id: "c-theirs",
          names: ["Ewa Lis"],
          people: [{ id: "u-ewa", name: "Ewa Lis" }],
        });

      if (role === "member") {
        absent();
        expect(screen.queryByRole("region", { name: "People to add" })).toBeNull();
        expect(toast.warning).toHaveBeenCalledWith("Ewa Lis can't open this chat and wasn't told.");
        return;
      }
      await waitFor(() => {
        absent();
        expect(screen.getByRole("region", { name: "People to add" })).toHaveTextContent(
          "Ewa Lis isn't in this room and wasn't told.",
        );
      }, SETTLE);
      await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
      expect(screen.queryByRole("region", { name: "People to add" })).toBeNull();

      absent();
      await userEvent.click(await screen.findByRole("button", { name: "Add to room" }));
      expect(apiClient.post).toHaveBeenCalledWith("/rooms/c-theirs/members", {
        user_ids: ["u-ewa"],
      });
      await waitFor(() =>
        expect(screen.queryByRole("region", { name: "People to add" })).toBeNull(),
      );
    },
  );

  it("marks what names the reader, where the new messages start, and who has read them", async () => {
    const anna = { user_id: "u-anna", name: "Anna", has_avatar: false, avatar_color: null };
    openShared({ user_id: null, kind: "room", is_archived: false });
    const read = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/rooms?joined=true&skip=0&limit=100"
        ? Promise.resolve({
            items: [
              roomFixture({
                id: "c-theirs",
                unread_count: 1,
                last_read_at: "2026-11-06T10:02:00Z",
              }),
            ],
            total: 1,
          })
        : url === "/rooms/c-theirs/members"
          ? Promise.resolve({ items: [{ person: anna, role: "member", joined_at: "" }], total: 1 })
          : url.startsWith("/rooms/c-theirs/catch-up")
            ? Promise.resolve({ message_count: 0 })
            : read(url),
    );
    const said = (id: string, minute: number, content: string, more: object = {}) => ({
      id,
      conversation_id: "c-theirs",
      role: "user",
      content,
      created_at: `2026-11-06T10:0${minute}:00Z`,
      sender: anna,
      ...more,
    });
    useConversationStore.getState().setCurrentMessages([
      said("m-1", 1, "Morning"),
      said("m-2", 2, "Mine", { sender: { ...anna, user_id: SIGNED_IN.id, name: "Kacper" } }),
      said("m-3", 3, "@Kacper look", {
        parts: [
          {
            type: "mention",
            mention_kind: "member",
            mention_id: SIGNED_IN.id,
            text: "Kacper",
          },
        ],
      }),
    ] as never);
    kept.readers = [{ ...anna, read_at: "2026-11-06T10:02:30Z" }];
    try {
      mount();
      const line = await screen.findByRole("separator", { name: "New" }, SETTLE);
      const named = document.querySelectorAll("[data-names-me]");
      expect([...named].map((row) => row.getAttribute("data-message-id"))).toEqual(["m-3"]);
      expect(line.compareDocumentPosition(named[0]!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
      await userEvent.click(await screen.findByRole("button", { name: "Read by Anna" }));
      const dialog = await screen.findByRole("dialog", { name: "Who read it" });
      expect(within(dialog).getByRole("region", { name: "Read by 1 person" })).toBeVisible();
      await userEvent.keyboard("{Escape}");
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    } finally {
      kept.readers = [];
    }
  });

  it("keeps a shared routine history read-only and lets its creator continue through a fork", async () => {
    openShared({ user_id: null, origin: "routine", can_fork_routine_log: true });
    const fork = {
      id: "routine-fork",
      user_id: SIGNED_IN.id,
      title: "Routine follow-up",
    };
    vi.mocked(apiClient.post).mockResolvedValue(fork);
    const read = get.getMockImplementation()!;
    get.mockImplementation((url: string) => {
      if (url === `/conversations/${fork.id}/metadata`) return Promise.resolve(fork);
      if (url === `/conversations/${fork.id}/messages?latest=true&limit=101`) {
        return Promise.resolve({
          items: [
            {
              id: "m-copy",
              conversation_id: fork.id,
              role: "assistant",
              content: "Routine history copied into the follow-up.",
              created_at: "2026-11-06T10:00:00Z",
            },
          ],
          total: 1,
          cost: null,
        });
      }
      return read(url);
    });
    mount();
    const continueButton = await screen.findByRole(
      "button",
      { name: "Continue in a new chat" },
      SETTLE,
    );
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    await userEvent.click(continueButton);
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/conversations/c-theirs/fork", {
        message_id: "m-1",
      }),
    );
    // The fork refreshes the list before opening. Seeing the copied answer
    // proves that navigation finished before this test leaves the shared store.
    expect(await screen.findByText("Routine history copied into the follow-up.")).toBeVisible();
    expect(new URL(window.location.href).searchParams.get("id")).toBe(fork.id);
  });

  it("offers actions and lineage for an owned chat beyond the sidebar page", async () => {
    const id = "c-owned-outside-sidebar";
    const metadata = {
      id,
      title: "Their plan",
      user_id: SIGNED_IN.id,
      share_permission: null,
      is_archived: false,
      forked_from: { conversation_id: "c-source", message_id: "m-source", title: "Earlier plan" },
    };
    const pendingMetadata = Promise.withResolvers<typeof metadata>();
    const read = get.getMockImplementation()!;
    get.mockImplementation((url: string) => {
      if (url === `/conversations/${id}/metadata`) return pendingMetadata.promise;
      if (url === `/conversations/${id}/messages?latest=true&limit=101`) {
        return Promise.resolve({
          items: [
            {
              id: "m-older-answer",
              conversation_id: id,
              role: "assistant",
              content: "Here is the plan for the older chat.",
              created_at: "2026-11-06T10:00:00Z",
            },
          ],
          total: 1,
          cost: null,
        });
      }
      return read(url);
    });
    window.history.replaceState(null, "", `/chat?id=${id}`);
    const { container } = mount(id, true, <ConversationSidebar />);

    expect(await screen.findByText("Here is the plan for the older chat.")).toBeVisible();
    await openLastMenu();
    expect(screen.queryByRole("menuitem", { name: "Fork into a new conversation" })).toBeNull();
    await userEvent.keyboard("{Escape}");
    await act(async () => pendingMetadata.resolve(metadata));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Earlier plan" })).toBeVisible();
    }, SETTLE);
    await openLastMenu();
    expect(screen.getByRole("menuitem", { name: "Fork into a new conversation" })).toBeVisible();
    await userEvent.keyboard("{Escape}");
    const menu = openChatMenu(container);
    await waitFor(() => {
      expect(menu.getByRole("button", { name: "Share" })).toBeVisible();
      expect(menu.getByRole("button", { name: "Status" })).toBeVisible();
    }, SETTLE);
  });
});

it("keeps findings beside the composer and leaves approvals to decision cards", async () => {
  const originalGet = get.getMockImplementation();
  get.mockImplementation((url: string, ...args: unknown[]) =>
    url.startsWith("/outcomes?")
      ? Promise.resolve({
          items: [
            {
              id: "notice",
              kind: "approval_requested",
              summary: "Review the pending operation",
              status: "open",
              context_url: "/runs?tab=approvals",
              source_conversation_id: "c-notice",
            },
            {
              id: "finding",
              kind: "finding",
              summary: "A finding from this conversation",
              status: "open",
              source_conversation_id: "c-notice",
            },
          ],
        })
      : originalGet?.(url, ...args),
  );
  useConversationStore.getState().setCurrentConversationId("c-notice");
  mount();
  const notice = await screen.findByText("A finding from this conversation");
  const dock = screen.getByRole("textbox").closest("[data-chat-dock]");
  expect(dock).toContainElement(notice);
  expect(document.querySelector("[data-transcript]")).not.toContainElement(notice);
  expect(screen.queryByText("Review the pending operation")).not.toBeInTheDocument();
});

describe("starting a new chat", () => {
  beforeEach(() => {
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/me/suggestions"
        ? Promise.resolve({
            items: [
              {
                id: "briefing-finding",
                kind: "finding",
                status: "open",
                title: "Review the weekly summary",
                detail: "A finding worth discussing",
                payload: {},
                urgent: false,
                created_at: "2026-11-21T09:00:00Z",
              },
            ],
            total: 1,
          })
        : base(url),
    );
  });
  it("puts the Inbox timeline above the composer and the agent's prompts below it", async () => {
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/agents"
        ? Promise.resolve({
            items: [
              {
                id: "first-agent",
                slug: "first-agent",
                name: "First agent",
                status: "published",
                starters: ["Draft a summary", "Find open questions"],
              },
            ],
            total: 1,
          })
        : base(url),
    );
    useAgentSelectionStore.setState({ selectedAgentId: "first-agent" });
    mount(undefined, true);
    const openers = await screen.findAllByRole("button", {
      name: /^(Draft a summary|Find open questions)$/,
    });
    expect(openers).toHaveLength(2);
    const opener = openers[1]!;
    const editor = screen.getByRole("textbox");
    const briefing = await screen.findByRole("region", { name: "Inbox" });
    expect(await screen.findByText("Review the weekly summary")).toBeVisible();
    expect(
      briefing.compareDocumentPosition(editor) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(editor.compareDocumentPosition(opener) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await userEvent.click(editor);
    expect(opener).toBeVisible();
    const hints = opener.closest("[data-chat-welcome-hints]");
    await userEvent.type(editor, "My own question");
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Find open questions" })).toBeNull(),
    );
    expect(hints).toBeInTheDocument();
    expect(hints).toHaveAttribute("inert");
    expect(hints).toHaveAttribute("data-suggestions-hidden", "true");
    await userEvent.clear(editor);
    const restored = await screen.findByRole("button", { name: "Find open questions" });
    await userEvent.click(restored);
    await waitFor(() => expect(editor.textContent).toContain(opener.textContent));
    expect(
      socket.send.mock.calls.some(([frame]) =>
        JSON.stringify(frame).includes(opener.textContent ?? ""),
      ),
    ).toBe(false);
    expect(useChatStore.getState().messages).toEqual([]);
  });

  it("keeps the briefing when the selected agent turns off suggested prompts", async () => {
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/agents"
        ? Promise.resolve({
            items: [
              {
                id: "quiet-agent",
                slug: "quiet-agent",
                name: "Quiet agent",
                status: "published",
                show_starters: false,
                starters: ["Hidden suggested prompt"],
              },
            ],
            total: 1,
          })
        : base(url),
    );
    useAgentSelectionStore.setState({ selectedAgentId: "quiet-agent" });
    mount(undefined, true);
    await screen.findByText("Quiet agent", { selector: ".chat-empty-state p span" });
    expect(screen.queryByRole("button", { name: "Hidden suggested prompt" })).toBeNull();
    expect(document.querySelector("[data-chat-welcome-hints]")).toBeNull();
    // The item first: until it is in, the region is a placeholder that gives way.
    expect(await screen.findByText("Review the weekly summary")).toBeVisible();
    expect(screen.getByRole("region", { name: "Inbox" })).toBeVisible();
  });
});

describe("opening a saved chat", () => {
  it("never shows welcome prompts while the requested transcript is unresolved", () => {
    useConversationStore.setState({ currentConversationId: null, currentMessages: [] });
    useChatStore.getState().clearMessages();
    const view = mount("c-link");
    expect(view.container.querySelector(".chat-empty-state")).toBeNull();
    expect(screen.getByRole("textbox")).toHaveAttribute("contenteditable", "false");
    act(() => {
      useConversationStore.setState({ currentConversationId: "c-link" });
      useChatStore.getState().addMessage({
        id: "saved",
        role: "user",
        content: "Saved question",
        timestamp: new Date(),
      });
    });
    expect(screen.getByText("Saved question")).toBeInTheDocument();
    expect(view.container.querySelector(".chat-empty-state")).toBeNull();
  });
});

it("resolves an access request against the requesting agent even after the picker changes", async () => {
  const base = get.getMockImplementation()!;
  get.mockImplementation((url: string) =>
    url === "/agents"
      ? Promise.resolve({
          items: [
            {
              id: "asking-agent",
              slug: "asking-agent",
              name: "Asking agent",
              status: "published",
              local_workspace: true,
            },
            { id: "other-agent", slug: "other-agent", name: "Other agent", status: "published" },
          ],
          total: 2,
        })
      : base(url),
  );
  useAgentSelectionStore.setState({ selectedAgentId: "other-agent" });
  mount();
  await waitFor(() => expect(get).toHaveBeenCalledWith("/agents", expect.anything()));
  receive("computer_access", { reason: "Read files", agent_id: "asking-agent" });
  await waitFor(() =>
    expect(socket.send).toHaveBeenCalledWith({ type: "computer_access_response", granted: false }),
  );
});

it("checks a listed channel participant's view-only share before enabling the composer", async () => {
  const base = get.getMockImplementation()!;
  get.mockImplementation((url: string) =>
    url.startsWith("/conversations?")
      ? Promise.resolve({
          items: [
            {
              id: "channel",
              title: "Channel discussion",
              user_id: "someone-else",
              created_at: "2026-11-09T00:00:00Z",
              is_archived: false,
            },
          ],
          total: 1,
        })
      : url === "/conversations/channel/metadata"
        ? Promise.resolve({ id: "channel", share_permission: "view", user_id: "someone-else" })
        : base(url),
  );
  useConversationStore.getState().setCurrentConversationId("channel");
  mount();
  expect(await screen.findByText("Shared with you as read-only")).toBeVisible();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
});

it("allows continuing a teammate's project chat without management actions", async () => {
  const chat: Conversation = {
    id: "c-project",
    title: "Project plan",
    project_id: "p-1",
    user_id: "starter",
    created_at: "2026-11-06T10:00:00Z",
    updated_at: null,
    is_archived: false,
    agents: [],
  };
  const message: ConversationMessage = {
    id: "m-project",
    conversation_id: chat.id,
    role: "assistant",
    content: "Here is the project plan.",
    created_at: chat.created_at,
  };
  const base = get.getMockImplementation()!;
  get.mockImplementation((url: string) => {
    if (url.startsWith("/conversations?")) {
      return Promise.resolve({ items: [chat], total: 1 });
    }
    if (url === `/conversations/${chat.id}/metadata`) {
      return Promise.resolve({ ...chat, share_permission: null });
    }
    if (url === `/conversations/${chat.id}/messages?latest=true&limit=101`) {
      return Promise.resolve({ items: [message], total: 1, cost: null });
    }
    return base(url);
  });
  window.history.replaceState(null, "", `/chat?id=${chat.id}`);
  const { container } = mount(chat.id, true, <ConversationSidebar />);

  expect(await screen.findByText(message.content)).toBeVisible();
  const composer = await screen.findByRole("textbox", { name: /^Message / });
  expect(composer).toHaveAttribute("contenteditable", "true");
  expect(composer).not.toHaveAttribute("aria-disabled", "true");
  // Renaming, archiving and deleting are the starter's, which leaves the menu nothing to open for.
  expect(chatMenu(container)).toBeDisabled();
});

it("marks an open shared thread read again when its cached row receives another answer", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useConversationStore.getState().setCurrentConversationId("c-shared-open");
  const key = qk.conversationShares.sharedWithMe(0, 50, "org-1", false);
  client.setQueryData(key, { items: [{ id: "c-shared-open", unread: false }], total: 1 });
  const post = vi.mocked(apiClient.post);
  post.mockResolvedValue(undefined);
  render(
    <QueryClientProvider client={client}>
      <ChatContainer />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(post).toHaveBeenCalledWith("/conversations/c-shared-open/read", {}));
  const before = post.mock.calls.filter(
    ([path]) => path === "/conversations/c-shared-open/read",
  ).length;
  await act(async () => {
    client.setQueryData(key, { items: [{ id: "c-shared-open", unread: true }], total: 1 });
  });
  await waitFor(() =>
    expect(
      post.mock.calls.filter(([path]) => path === "/conversations/c-shared-open/read").length,
    ).toBeGreaterThan(before),
  );
  expect(client.getQueryData(key)).toMatchObject({ items: [{ unread: false }] });
});

it.each(["shared cache", "metadata"])(
  "recovers a legacy shared thread's agent from %s",
  async (source) => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url.startsWith("/conversations?")
        ? Promise.resolve({
            items: [{ id: "c-legacy", user_id: "someone-else", agents: [] }],
            total: 1,
          })
        : url === "/conversations/c-legacy/metadata"
          ? Promise.resolve({
              id: "c-legacy",
              share_permission: "edit",
              agents: source === "metadata" ? [{ id: "a-fin", name: "Finance" }] : [],
            })
          : base(url),
    );
    if (source === "shared cache") {
      client.setQueryData(qk.conversationShares.sharedWithMe(0, 50, "org-1", false), {
        items: [{ id: "c-legacy", agents: [{ id: "a-fin", name: "Finance" }] }],
        total: 1,
      });
    }
    useAgentSelectionStore.setState({ selectedAgentId: "a-architect" });
    useConversationStore.getState().setCurrentConversationId("c-legacy");
    useConversationStore.getState().setCurrentMessages([
      {
        id: "old",
        conversation_id: "c-legacy",
        role: "assistant",
        content: "Legacy answer",
        created_at: "2025-01-01T00:00:00Z",
      },
    ] as never);
    render(
      <QueryClientProvider client={client}>
        <ChatContainer />
      </QueryClientProvider>,
    );
    await waitFor(
      () => expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-fin"),
      SETTLE,
    );
  },
);

it("keeps the same composer when the first turn learns its new conversation id", async () => {
  const previous = get.getMockImplementation()!;
  get.mockImplementation((url: string) =>
    url === "/conversations/c-created/metadata" ? new Promise<never>(() => {}) : previous(url),
  );
  mount();
  const composer = await screen.findByRole("textbox");
  receive("conversation_created", { conversation_id: "c-created" });
  expect(screen.getByRole("textbox")).toBe(composer);
});

it("offers the owner actions on a new chat before its first list refresh", async () => {
  const previous = get.getMockImplementation()!;
  get.mockImplementation((url: string) =>
    url === "/conversations/c-created/metadata"
      ? Promise.resolve({
          id: "c-created",
          title: "Newly titled chat",
          user_id: SIGNED_IN.id,
          is_archived: false,
        })
      : previous(url),
  );
  const { container } = mount(undefined, true);
  await screen.findByRole("textbox");
  // Nothing has been said, so there is nothing about the chat to open.
  const trigger = () =>
    container.querySelector("[data-chat-floating-controls] [aria-label='Chat controls']");
  expect(trigger()).toBeDisabled();
  receive("conversation_created", { conversation_id: "c-created" });
  receive("model_request_start", {});
  receive("text_delta", { content: "Hello" });
  await waitFor(() => expect(trigger()).toBeEnabled());
  const menu = openChatMenu(container);
  await waitFor(() => {
    expect(menu.getByRole("button", { name: "Share" })).toBeVisible();
  }, SETTLE);
});

// The live environment is a private main-chat control, not a Builder/test tool.
it.each([
  { main: true, canRun: true, shown: true },
  { main: true, canRun: false, shown: false },
  { main: false, canRun: true, shown: false },
])(
  "gates manual environments for main=$main and can_run=$canRun",
  async ({ main, canRun, shown }) => {
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) =>
      url === "/agents"
        ? Promise.resolve({
            items: [
              {
                id: "environment-agent",
                slug: "environment-agent",
                name: "Environment agent",
                status: "published",
                can_run: canRun,
                published_capabilities: ["browser_use", "computer_use"],
              },
            ],
            total: 1,
          })
        : base(url),
    );
    useAgentSelectionStore.setState({ selectedAgentId: "environment-agent" });
    mount(undefined, main);
    await waitFor(() => expect(get).toHaveBeenCalledWith("/agents", expect.anything()));
    if (shown) {
      expect(await screen.findByRole("button", { name: "Open workspace" })).toBeInTheDocument();
    } else {
      await waitFor(() => expect(screen.getByRole("textbox")).toBeInTheDocument());
      expect(screen.queryByRole("button", { name: "Open workspace" })).not.toBeInTheDocument();
    }
    expect(vi.mocked(apiClient.post)).not.toHaveBeenCalled();
    expect(
      get.mock.calls.some(([url]) => typeof url === "string" && url.includes("/environments?")),
    ).toBe(false);
  },
);

it("opens only the rendered chat settings entry point from the slash command", async () => {
  mount();
  const hiddenTrigger = document.createElement("button");
  hiddenTrigger.setAttribute("data-chat-settings-trigger", "");
  const hiddenClick = vi.fn();
  hiddenTrigger.addEventListener("click", hiddenClick);
  document.body.prepend(hiddenTrigger);
  try {
    const triggers = document.querySelectorAll<HTMLButtonElement>("[data-chat-settings-trigger]");
    const visible = [...triggers].find((trigger) => trigger !== hiddenTrigger);
    if (!visible) throw new Error("Missing chat settings trigger");
    const rect = new DOMRect(100, 10, 44, 44);
    vi.spyOn(visible, "getClientRects").mockReturnValue(
      Object.assign([rect], { item: (index: number) => (index === 0 ? rect : null) }),
    );
    const editor = screen.getByRole("textbox", { name: /^Message / });
    await userEvent.type(editor, "/settings");
    await userEvent.keyboard("{Enter}");
    expect(visible).toHaveAttribute("data-state", "open");
    expect(hiddenClick).not.toHaveBeenCalled();
    expect(socket.send).not.toHaveBeenCalled();
  } finally {
    hiddenTrigger.remove();
  }
});

describe("main-chat floating workspace entry", () => {
  const agentId = "11111111-1111-4111-8111-111111111111";
  function existingConversation(environment = false) {
    const base = get.getMockImplementation()!;
    get.mockImplementation((url: string) => {
      if (url.startsWith("/conversations?"))
        return Promise.resolve({
          items: [{ id: "c-files", user_id: SIGNED_IN.id, agents: [] }],
          total: 1,
        });
      if (url === "/conversations/c-files/metadata")
        return Promise.resolve({ id: "c-files", user_id: SIGNED_IN.id });
      if (url === "/agents" && environment)
        return Promise.resolve({
          items: [
            {
              id: agentId,
              name: "Environment agent",
              slug: "environment-agent",
              status: "published",
              can_run: true,
              published_capabilities: ["browser_use"],
            },
          ],
          total: 1,
        });
      if (url.startsWith("/conversations/c-files/environments?"))
        return Promise.resolve({ items: [] });
      if (url === "/conversations/c-files/workspace")
        return Promise.resolve({
          scope: "conversation",
          owner_label: "This conversation",
          backend: "state",
          items: [],
          total: 0,
          bytes_total: 0,
          truncated: false,
        });
      return base(url);
    });
    if (environment) useAgentSelectionStore.setState({ selectedAgentId: agentId });
    useConversationStore.getState().setCurrentConversationId("c-files");
    useConversationStore.getState().setCurrentMessages([
      {
        id: "saved-1",
        conversation_id: "c-files",
        role: "user",
        content: "Existing prompt",
        created_at: "2026-11-30T10:00:00Z",
      },
    ]);
  }

  it.each([false, true])(
    "opens and closes from the floating host, environment=%s",
    async (environment) => {
      existingConversation(environment);
      const { container } = mount(undefined, true);
      const button = await screen.findByRole("button", {
        name: environment ? "Open workspace" : /^Show the files/,
      });
      expect(button.closest("[data-chat-floating-controls]")).not.toBeNull();
      expect(button.closest(".composer-box")).toBeNull();
      expect(container.querySelectorAll('[data-tour="chat-workspace-open"]')).toHaveLength(1);
      expect(button).toBeEnabled();
      button.focus();
      await userEvent.keyboard("{Enter}");
      await waitFor(() => expect(button).toHaveAttribute("aria-expanded", "true"));
      await userEvent.click(button);
      expect(button).toHaveAttribute("aria-expanded", "false");
      expect(button).toHaveFocus();
      expect(apiClient.post).not.toHaveBeenCalledWith("/conversations", expect.anything());
      expect(
        vi.mocked(apiClient.post).mock.calls.some(([path]) => path.includes("/environments/")),
      ).toBe(false);
    },
  );

  it("keeps the empty-chat floating button disabled without creating a conversation", async () => {
    const { container } = mount(undefined, true);
    const button = await screen.findByRole("button", { name: /^Show the files/ });
    expect(button.closest("[data-chat-floating-controls]")).not.toBeNull();
    expect(button).toBeDisabled();
    await userEvent.click(button);
    expect(container.querySelectorAll('[data-tour="chat-workspace-open"]')).toHaveLength(1);
    expect(apiClient.post).not.toHaveBeenCalled();
    expect(socket.send).not.toHaveBeenCalled();
  });

  it("keeps embedded file access in its existing composer host", async () => {
    existingConversation();
    const { container } = mount();
    const button = await screen.findByRole("button", { name: /^Show the files/ });
    expect(button.closest(".composer-box")).not.toBeNull();
    expect(container.querySelector("[data-chat-floating-controls]")).toBeNull();
  });
});

it("sends a message naming another agent as that agent, past this computer's check", async () => {
  // The agent picked works on this computer with a folder it was given; the
  // check for it is still awaiting the app when the named agent takes over.
  shell.desktop = true;
  shell.local.mockReturnValue(new Promise(() => {}));
  const base = get.getMockImplementation()!;
  get.mockImplementation((url: string) =>
    url === "/agents"
      ? Promise.resolve({
          items: [
            {
              id: "a-1",
              name: "AgenticOS",
              slug: "agenticos",
              status: "published",
              local_workspace: true,
            },
            { id: "a-2", name: "Writer", slug: "writer", status: "published" },
          ],
          total: 2,
        })
      : base(url),
  );
  useAgentSelectionStore.setState({ selectedAgentId: "a-1" });
  useWorkOnStore.getState().rememberForAgent("a-1", {
    folder: "/Users/person",
    mode: "full_access",
    computer_grant: "consent",
    computer_grant_agent: "a-1",
  });
  const user = userEvent.setup();
  try {
    mount();
    const editor = await screen.findByRole("textbox", { name: /^Message / });
    await user.type(editor, "@");
    await user.click(await screen.findByRole("option", { name: /Writer/ }));
    await user.type(editor, " draft the reply{Enter}");

    await waitFor(() =>
      expect(socket.send).toHaveBeenCalledWith(
        expect.objectContaining({
          agent_id: "a-2",
          message: expect.stringContaining("draft the reply"),
        }),
      ),
    );
    expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-2");
  } finally {
    shell.desktop = false;
    useWorkOnStore.getState().rememberForAgent("a-1", null);
  }
});

it("regenerates a successful answer with the saved passage of its question", async () => {
  chooseAgent();
  useConversationStore.getState().setCurrentConversationId("c-quote");
  useConversationStore.getState().setCurrentMessages([
    {
      id: "question",
      conversation_id: "c-quote",
      role: "user",
      content: "Change the dates",
      created_at: "2026-10-01T12:00:00Z",
      sender: { user_id: "u-1", name: "Kacper", has_avatar: false, avatar_color: null },
      reply_to: {
        message_id: "answer-1",
        role: "assistant",
        excerpt: "step two about dates",
        passage: true,
      },
    },
    {
      id: "answer-2",
      conversation_id: "c-quote",
      role: "assistant",
      content: "The dates now run in May.",
      created_at: "2026-10-01T12:00:05Z",
    },
  ] as never);
  mount();
  await screen.findByText("The dates now run in May.");
  receive("session_ready", {});
  await openLastMenu();
  await userEvent.click(screen.getByRole("menuitem", { name: "Regenerate response" }));
  await waitFor(() =>
    expect(socket.send).toHaveBeenCalledWith(
      expect.objectContaining({
        message: "Change the dates",
        reply_to: "answer-1",
        quoted_excerpt: "step two about dates",
      }),
    ),
  );
});

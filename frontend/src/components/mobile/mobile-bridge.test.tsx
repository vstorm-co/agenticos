import { act, render, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MAC_MAIN } from "@/components/desktop/fixtures";
import type { ShellInfo } from "@/lib/desktop/shell";

import { useLiveCallStore } from "@/stores/live-call-store";

import { MobileBridge } from "./mobile-bridge";

vi.mock("@/lib/mobile/notifications", () => ({
  readMobilePushPreferences: vi.fn(async () => ({})),
}));
vi.mock("./mobile-setup", () => ({ MobileSetupGate: () => null }));
vi.mock("./notification-preferences", () => ({
  MobilePushFocus: () => null,
  useMobilePreferences: () => ({ query: { data: undefined } }),
}));

const PHONE: ShellInfo = { platform: "ios", version: "0.1.0", window: "main", vibrancy: false };

const IPHONE_PUSH = { configured: true, permission: "granted", token: "ab" };

const env = vi.hoisted(() => ({
  shell: null as unknown,
  can: true,
  approvals: [] as unknown[],
  runs: [] as unknown[],
  agents: [] as unknown[],
  runsQuery: undefined as unknown,
  spend: undefined as { month_to_date_usd: string } | undefined,
  cap: null as string | null,
  decide: { mutate: vi.fn() },
  listeners: new Map<string, (payload: unknown) => void>(),
  push: vi.fn(),
  show: vi.fn(async (_activity: unknown) => {}),
  end: vi.fn(async (_id: string) => {}),
  take: vi.fn(async (): Promise<unknown> => null),
  report: vi.fn(),
  request: vi.fn(),
  share: vi.fn(),
  takeShared: vi.fn(async (): Promise<unknown> => null),
  warning: vi.fn(),
  loading: false,
  failed: null as unknown,
  recent: vi.fn(async (_chats: unknown) => {}),
  updateWidget: vi.fn(async (_glance: unknown) => {}),
  recordApp: vi.fn(async (_shell: unknown) => {}),
  pushStatus: vi.fn(async (): Promise<unknown> => ({ subscription: null })),
  syncPush: vi.fn(async (_status: unknown) => {}),
  iphonePush: vi.fn(async (): Promise<unknown> => ({
    configured: true,
    permission: "granted",
    token: "ab",
  })),
  syncIphone: vi.fn(async (_push: unknown) => {}),
}));
vi.mock("@/hooks/use-shell", () => ({ useShell: () => env.shell }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => env.can }) }));
vi.mock("@/hooks/use-runs", () => ({
  useSpend: () => ({ spend: env.spend }),
  useApprovals: () => ({
    approvals: env.approvals,
    total: env.approvals.length,
    isLoading: env.loading,
    error: env.failed,
    decide: env.decide,
  }),
  useRuns: (_agent: unknown, options: unknown) => {
    env.runsQuery = options;
    return { runs: env.runs, total: env.runs.length, isLoading: env.loading, error: null };
  },
}));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizationList: () => ({ data: [{ id: "o1", monthly_budget_usd: env.cap }] }),
}));
vi.mock("@/hooks/use-conversations", () => ({ useWidgetConversations: () => undefined }));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: env.agents }) }));
vi.mock("@/stores", () => ({
  useOrgStore: (pick: (state: { activeOrgId: string }) => unknown) => pick({ activeOrgId: "o1" }),
  useAuthStore: (pick: (state: unknown) => unknown) => pick({ user: { id: "u1" } }),
  useComposerIntentStore: (pick: (state: unknown) => unknown) =>
    pick({ request: env.request, share: env.share }),
}));
vi.mock("@/hooks/use-desktop", () => ({
  useShellEvent: (event: string, handler: (payload: unknown) => void) =>
    env.listeners.set(event, handler),
}));
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push: env.push }) }));
vi.mock("@/lib/mobile/live-activities", async (original) => ({
  ...(await original<typeof import("@/lib/mobile/live-activities")>()),
  showActivity: env.show,
  endActivity: env.end,
  takeActivityAction: env.take,
}));
vi.mock("@/lib/mobile/shared", () => ({ takeShared: env.takeShared }));
vi.mock("@/lib/mobile/widget", () => ({
  updateWidget: env.updateWidget,
  updateWidgetChats: env.recent,
  widgetChats: () => [],
}));
vi.mock("@/lib/session-app", () => ({ recordSessionApp: env.recordApp }));
vi.mock("@/lib/mobile/apns", () => ({
  iphonePush: env.iphonePush,
  syncIphonePush: env.syncIphone,
}));
vi.mock("@/lib/mobile/push", () => ({
  phonePushStatus: env.pushStatus,
  syncPhonePush: env.syncPush,
}));
vi.mock("sonner", () => ({ toast: { warning: env.warning } }));
vi.mock("@/lib/desktop/shell", async (original) => ({
  ...(await original<typeof import("@/lib/desktop/shell")>()),
  reportShellFailure: env.report,
}));

const approval = (id: string, extra = {}) => ({
  id,
  run_id: "r",
  agent_id: "a",
  agent_name: "Support",
  tool_id: "send_chat_message",
  tool_args: { text: "Private message contents" },
  ...extra,
});
const run = (id: string, extra = {}) => ({
  id,
  agent_id: "a",
  status: "running",
  started_at: "2026-10-21T10:00:00Z",
  ...extra,
});

beforeEach(() => {
  Object.assign(env, {
    shell: PHONE,
    can: true,
    approvals: [],
    runs: [],
    agents: [{ id: "a", name: "Support" }],
    loading: false,
    failed: null,
    cap: null,
    spend: undefined,
  });
  useLiveCallStore.getState().set(null);
  env.listeners.clear();
  vi.clearAllMocks();
  env.take.mockImplementation(async () => null);
  env.takeShared.mockImplementation(async () => null);
});

function mount() {
  const view = render(<MobileBridge />);
  return { ...view, again: () => view.rerender(<MobileBridge />) };
}

describe("MobileBridge", () => {
  it("reports a rejected recent chats update independently of other widget data", async () => {
    env.shell = { ...PHONE, widgetChats: true };
    env.recent.mockRejectedValueOnce(new Error("widget extension unavailable"));
    mount();
    await waitFor(() =>
      expect(env.report).toHaveBeenCalledWith("could not update recent chats", expect.any(Error)),
    );
  });
  it("revokes chat previews on supported devices even when a counts read fails", () => {
    env.failed = new Error("offline");
    mount().unmount();
    expect(env.recent).not.toHaveBeenCalled();
    env.shell = { ...PHONE, widgetChats: true };
    mount();
    expect(env.recent).toHaveBeenCalledWith([]);
    expect(env.updateWidget).not.toHaveBeenCalled();
  });
  it("does nothing in a browser or in the desktop app", () => {
    env.shell = null;
    mount().unmount();
    env.shell = MAC_MAIN;
    mount().unmount();
    expect(env.show).not.toHaveBeenCalled();
    expect(env.take).not.toHaveBeenCalled();
  });

  it("shows an approval with its buttons and the person's own running runs", () => {
    env.approvals = [approval("ap1"), approval("ap2", { agent_name: null, run_id: "r&2" })];
    env.runs = [run("r1"), run("r2", { agent_id: "unknown", started_at: null })];
    mount();
    expect(env.runsQuery).toMatchObject({
      statuses: ["running", "awaiting_answer"],
      userId: "u1",
      enabled: true,
      includeBackground: false,
    });
    expect(env.show.mock.calls.map(([activity]) => activity)).toEqual([
      {
        id: "approval:ap1",
        kind: "approval",
        title: "Send channel message",
        body: "Support needs your approval",
        path: "/runs?tab=approvals&approval=ap1&approvalRun=r",
        approvalId: "ap1",
        approveLabel: "Review approval",
      },
      expect.objectContaining({
        id: "approval:ap2",
        path: "/runs?tab=approvals&approval=ap2&approvalRun=r%262",
        title: "Send channel message",
        body: "An agent needs your approval",
      }),
      {
        id: "run:r1",
        kind: "run",
        title: "Support is working",
        body: "Tap to follow it in AgenticOS.",
        path: "/runs?run=r1",
        startedAt: Date.parse("2026-10-21T10:00:00Z"),
      },
      {
        id: "run:r2",
        kind: "run",
        title: "An agent is working",
        body: "Tap to follow it in AgenticOS.",
        path: "/runs?run=r2",
      },
    ]);
  });

  it("keeps the widget's counts once both are read", () => {
    env.loading = true;
    env.approvals = [approval("ap1")];
    const view = mount();
    expect(env.updateWidget).not.toHaveBeenCalled();
    env.loading = false;
    env.runs = [run("r1"), run("r2")];
    view.again();
    expect(env.updateWidget).toHaveBeenCalledWith({ approvals: 1, running: 2, budget_left: null });
  });

  it("shows voice calls and questions without counting them as running jobs", () => {
    useLiveCallStore.getState().set({
      callId: "c1",
      runId: "voice-run",
      agentId: "a",
      conversationId: "chat1",
      startedAt: 1000,
      asking: true,
    });
    env.runs = [
      run("voice-run"),
      run("q1", { status: "awaiting_answer", conversation_id: "chat2" }),
    ];
    mount();
    expect(env.show.mock.calls.map(([activity]) => activity)).toEqual([
      expect.objectContaining({
        id: "call:c1",
        kind: "call",
        path: "/chat?id=chat1",
        startedAt: 1000,
      }),
      expect.objectContaining({ id: "question:q1", kind: "question", path: "/chat?id=chat2" }),
    ]);
    expect(env.updateWidget).toHaveBeenCalledWith({ approvals: 0, running: 1, budget_left: null });
  });

  it("retries a question and a call without a linked conversation or agent name", async () => {
    env.agents = [];
    useLiveCallStore.getState().set({
      callId: "c1",
      runId: null,
      agentId: "a",
      conversationId: null,
      startedAt: 1000,
      asking: false,
    });
    env.runs = [run("q1", { status: "awaiting_answer", conversation_id: null })];
    env.show.mockRejectedValueOnce(new Error("not ready"));
    mount();
    await waitFor(() => expect(env.report).toHaveBeenCalled());
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    expect(env.show.mock.calls.map(([activity]) => activity)).toEqual([
      expect.objectContaining({ id: "call:c1", path: "/chat" }),
      expect.objectContaining({ id: "question:q1", path: "/runs?run=q1" }),
      expect.objectContaining({ id: "call:c1", path: "/chat" }),
    ]);
  });

  it("publishes remaining budget, with no budget disclosure when access is denied", () => {
    env.cap = "100";
    env.spend = { month_to_date_usd: "25" };
    const view = mount();
    expect(env.updateWidget).toHaveBeenLastCalledWith({
      approvals: 0,
      running: 0,
      budget_left: 75,
    });
    env.can = false;
    view.again();
    expect(env.updateWidget).toHaveBeenLastCalledWith({
      approvals: 0,
      running: 0,
      budget_left: null,
    });
  });

  it("leaves the widget's last counts alone when a read fails", () => {
    env.failed = new Error("500");
    mount();
    expect(env.updateWidget).not.toHaveBeenCalled();
  });

  it("tells the server which app this is, and an iPhone's push token", async () => {
    mount();
    expect(env.recordApp).toHaveBeenCalledWith(PHONE);
    expect(env.pushStatus).not.toHaveBeenCalled();
    await waitFor(() => expect(env.syncIphone).toHaveBeenCalledWith(IPHONE_PUSH));
  });

  it("keeps the server's copy of an Android phone's push endpoint current", async () => {
    env.shell = { ...PHONE, platform: "android" };
    env.syncPush.mockRejectedValueOnce(new Error("offline"));
    mount();
    await waitFor(() => expect(env.syncPush).toHaveBeenCalledWith({ subscription: null }));
    await waitFor(() =>
      expect(env.report).toHaveBeenCalledWith("could not sync push", expect.any(Error)),
    );
  });

  it("keeps at most three runs live", () => {
    env.runs = ["r1", "r2", "r3", "r4"].map((id) => run(id));
    mount();
    expect(env.show).toHaveBeenCalledTimes(3);
  });

  it("reconciles an unacknowledged activity on return to the foreground", async () => {
    env.runs = [run("r1")];
    env.show.mockRejectedValueOnce(new Error("not ready"));
    mount();
    await waitFor(() => expect(env.report).toHaveBeenCalled());
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    expect(env.show).toHaveBeenCalledTimes(2);
  });

  it("redraws only what changed and ends what is over, and everything when it goes", async () => {
    env.approvals = [approval("ap1")];
    env.runs = [run("r1")];
    const view = mount();
    env.show.mockClear();
    env.approvals = [approval("ap1")];
    env.runs = [run("r1"), run("r2")];
    view.again();
    expect(env.show.mock.calls.map(([activity]) => activity)).toEqual([
      expect.objectContaining({ id: "run:r2" }),
    ]);
    env.approvals = [];
    view.again();
    await waitFor(() => expect(env.end).toHaveBeenCalledWith("approval:ap1"));
    env.end.mockClear();
    view.unmount();
    expect(env.end.mock.calls.map(([id]) => id).sort()).toEqual(["run:r1", "run:r2"]);
  });

  it("opens the page a tap on an activity asked for, waiting from before it mounted", async () => {
    env.take.mockImplementation(async () => ({ kind: "open", path: "/runs?run=r1" }));
    mount();
    await waitFor(() => expect(env.push).toHaveBeenCalledWith("/runs?run=r1"));
  });

  it("opens review instead of making the decision a legacy link asks for", async () => {
    mount();
    await act(async () => {});
    env.take.mockImplementation(async () => ({
      kind: "decide",
      approval_id: "ap1",
      approved: false,
    }));
    env.listeners.get("mobile:activity")?.(null);
    await waitFor(() => expect(env.push).toHaveBeenCalledWith("/runs?tab=approvals"));
    expect(env.decide.mutate).not.toHaveBeenCalled();
  });

  it("opens the chat to start the call or dictation a shortcut asked for", async () => {
    env.take.mockImplementation(async () => ({ kind: "start", mode: "call" }));
    mount();
    await waitFor(() => expect(env.push).toHaveBeenCalledWith("/chat"));
    expect(env.request).toHaveBeenCalledWith("call");
  });

  it("puts what another app shared into a new message, and names what could not be attached", async () => {
    const file = new File(["hi"], "a.txt");
    env.takeShared.mockImplementation(async () => ({
      text: "look",
      files: [file],
      refused: ["big.mov"],
    }));
    mount();
    await waitFor(() => expect(env.push).toHaveBeenCalledWith("/chat"));
    expect(env.share).toHaveBeenCalledWith({ id: expect.any(Number), files: [file], text: "look" });
    expect(env.warning).toHaveBeenCalledWith("Could not attach: big.mov");
  });

  it("opens no chat when nothing shared could be attached", async () => {
    env.takeShared.mockImplementation(async () => ({ text: "", files: [], refused: ["big.mov"] }));
    mount();
    await waitFor(() => expect(env.warning).toHaveBeenCalled());
    expect(env.share).not.toHaveBeenCalled();
    expect(env.push).not.toHaveBeenCalled();
  });

  it("looks again whenever the app comes back to the front, and stops when it goes", async () => {
    const { unmount } = mount();
    await waitFor(() => expect(env.takeShared).toHaveBeenCalledOnce());
    env.takeShared.mockImplementation(async () => ({
      text: "",
      files: [new File([], "b")],
      refused: [],
    }));
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
    expect(env.takeShared).toHaveBeenCalledOnce();
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
    await waitFor(() =>
      expect(env.share).toHaveBeenCalledWith({
        id: expect.any(Number),
        files: [expect.any(File)],
        text: undefined,
      }),
    );
    unmount();
    document.dispatchEvent(new Event("visibilitychange"));
    expect(env.takeShared).toHaveBeenCalledTimes(2);
  });

  it("retires a cached request when approval access is withdrawn", async () => {
    env.approvals = [approval("ap1")];
    const view = mount();
    env.can = false;
    view.again();
    await waitFor(() => expect(env.end).toHaveBeenCalledWith("approval:ap1"));
    expect(env.updateWidget).toHaveBeenLastCalledWith(expect.objectContaining({ approvals: 0 }));
  });

  it("reads nothing a person may not, and opens review without deciding", async () => {
    env.can = false;
    env.take.mockImplementation(async () => ({
      kind: "decide",
      approval_id: "ap1",
      approved: true,
    }));
    mount();
    await waitFor(() => expect(env.push).toHaveBeenCalledWith("/runs?tab=approvals"));
    expect(env.decide.mutate).not.toHaveBeenCalled();
    expect(env.runsQuery).toMatchObject({ enabled: false });
  });

  it("says where a failure to talk to the app went, rather than swallowing it", async () => {
    env.approvals = [approval("ap1")];
    env.runs = [run("r1")];
    env.show.mockRejectedValueOnce(new Error("no"));
    env.take.mockRejectedValueOnce(new Error("no"));
    env.takeShared.mockRejectedValueOnce(new Error("no"));
    env.updateWidget.mockRejectedValueOnce(new Error("no"));
    env.recordApp.mockRejectedValueOnce(new Error("no"));
    const view = mount();
    env.approvals = [];
    env.end.mockRejectedValue(new Error("no"));
    view.again();
    view.unmount();
    await waitFor(() => expect(env.report).toHaveBeenCalledTimes(6));
    expect(env.report.mock.calls.map(([what]) => what).sort()).toEqual([
      "could not end a live activity",
      "could not read an activity's action",
      "could not read what was shared",
      "could not show a live activity",
      "could not tell the server which app this is",
      "could not update the widget",
    ]);
    env.end.mockReset();
  });
});

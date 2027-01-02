import { useEffect, useState, type ComponentProps } from "react";
import type { ConversationEnvironmentView } from "./conversation-environment-view";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { useConversationEnvironments } from "@/hooks/use-conversation-environments";
import type { ConversationEnvironment } from "@/lib/conversation-environments-api";
import { workspaceActivityScope, type WorkspaceActivity } from "@/lib/workspace-activity";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { applyBrowserFrame, type Browse } from "@/lib/browse";
import {
  ChatWorkspaceProvider,
  useRequiredChatWorkspace,
  type WorkspaceEnvironment,
} from "./chat-workspace-context";
import { useBrowserPanelStore } from "@/stores/browser-panel-store";
import { useSourcesPanelStore } from "@/stores/sources-panel-store";
import { BrowserPanelAutoOpen } from "./browser-card";
import { ConversationEnvironments } from "./conversation-environments";

vi.mock("@/hooks/use-conversation-environments", () => ({ useConversationEnvironments: vi.fn() }));
const lifetime = vi.hoisted(() => ({
  mounts: [] as string[],
  unmounts: [] as string[],
  errors: [] as unknown[],
}));
vi.mock("@/hooks/use-live-browse", () => ({
  useLiveBrowse: () => ({
    browse: null,
    task: "",
    canControl: true,
    canRemember: false,
    status: "live",
    send: vi.fn(),
  }),
}));
vi.mock("./conversation-environment-view", () => ({
  ConversationEnvironmentView: ({
    visible,
    onStart,
    onEnd,
    onState,
    onRefresh,
    environment: current,
  }: ComponentProps<typeof ConversationEnvironmentView>) => {
    useEffect(() => {
      lifetime.mounts.push(current.kind);
      return () => {
        lifetime.unmounts.push(current.kind);
      };
    }, [current.kind]);
    return visible ? (
      <>
        <div data-testid="environment-target">{current.id}</div>
        {current.refusal?.message ? <p>{current.refusal.message}</p> : null}
        <button onClick={() => void onStart()}>Prepare test environment</button>
        <button onClick={() => void onEnd()}>End test environment</button>
        <button onClick={() => void onState(current)}>Receive test state</button>
        <button
          onClick={() =>
            void Promise.resolve()
              .then(onRefresh)
              .catch((error: unknown) => lifetime.errors.push(error))
          }
        >
          Refresh test state
        </button>
      </>
    ) : null;
  },
}));
const agent = "11111111-1111-4111-8111-111111111111";
const panels = ["browser", "desktop"] as const;
const ownedId = "22222222-2222-4222-8222-222222222222";
function activity(callId: string, environmentId: string | null = ownedId): Browse[] {
  return applyBrowserFrame([], {
    kind: "browser_opened",
    call_id: callId,
    step: 0,
    environment_id: environmentId,
    navigable: true,
  });
}
function localOpened(callId: string, runId = "run-1"): Browse[] {
  return applyBrowserFrame([], {
    kind: "browser_opened",
    call_id: callId,
    run_id: runId,
    local_desktop: true,
    step: 0,
  });
}
function localScreen(callId: string, runId = "run-1"): Browse[] {
  return applyBrowserFrame(localOpened(callId, runId), {
    kind: "browser_frame",
    call_id: callId,
    step: 1,
    image: "data:image/jpeg;base64,AA==",
  });
}
const environment: ConversationEnvironment = {
  id: null,
  kind: "browser",
  agent_id: agent,
  execution_target: "agent",
  state: "not_started",
  session_lifetime: "conversation",
  idle_seconds: 900,
  control: "none",
  can_control: false,
  expires_at: null,
  refusal: null,
};
let api: ReturnType<typeof useConversationEnvironments>;
function Harness({
  conversation = "chat",
  hasMessages = true,
  availablePanels = panels,
  browses = [],
  liveActivity,
  localDesktop = false,
  localUnavailable = null,
}: {
  conversation?: string | null;
  hasMessages?: boolean;
  availablePanels?: readonly WorkspaceEnvironment[];
  browses?: Browse[];
  liveActivity?: WorkspaceActivity;
  localDesktop?: boolean;
  localUnavailable?: string | null;
}) {
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  return (
    <ChatWorkspaceProvider shared conversationId={conversation} environmentPanels={availablePanels}>
      <div ref={setSlot} />
      <RoutingControls />
      <BrowserPanelAutoOpen browses={browses} />
      <ConversationEnvironments
        conversationId={conversation}
        hasMessages={hasMessages}
        agentId={agent}
        panels={availablePanels}
        browses={browses}
        activity={liveActivity}
        target="agent"
        buttonSlot={slot}
        localDesktop={localDesktop}
        localUnavailable={localUnavailable}
      />
    </ChatWorkspaceProvider>
  );
}
function RoutingControls() {
  const workspace = useRequiredChatWorkspace();
  return (
    <>
      <div data-testid="routing">
        {workspace.activePanel}:{workspace.environment ?? "activity"}
      </div>
      <div role="tablist">
        <button onClick={() => workspace.openPanel("browser")}>Browser tab</button>
        <button onClick={() => workspace.openPanel("desktop")}>Desktop tab</button>
      </div>
      <button onClick={() => workspace.showVisual("visual")}>Show visual</button>
    </>
  );
}
beforeEach(() => {
  useSourcesPanelStore.setState({ isOpen: false });
  lifetime.errors = [];
  lifetime.mounts = [];
  lifetime.unmounts = [];
  useBrowserPanelStore.setState({ openCallId: null, openRequest: 0, automatic: false });
  api = {
    items: [environment, { ...environment, kind: "desktop" }],
    isLoading: false,
    error: null,
    refresh: vi.fn().mockImplementation(async () => readResult()),
    remember: vi.fn(),
    start: vi.fn().mockResolvedValue(environment),
    end: vi.fn(),
    isStarting: false,
    isEnding: false,
  };
  vi.mocked(useConversationEnvironments).mockImplementation(() => api);
});
it("opens a passive view and provisions only after the explicit start", async () => {
  render(<Harness />);
  expect(useConversationEnvironments).toHaveBeenLastCalledWith("chat", agent, false, "agent");
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  expect(api.start).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Prepare test environment" }));
  expect(api.start).toHaveBeenCalledWith({ conversation: "chat", agent, kind: "browser" });
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  expect(api.end).not.toHaveBeenCalled();
  await waitFor(() => expect(screen.getByRole("button", { name: "Open workspace" })).toHaveFocus());
});
it("keeps workspace disabled until a message has created the conversation", async () => {
  const view = render(<Harness conversation={null} />);
  const trigger = screen.getByRole("button", { name: "Open workspace" });
  expect(trigger).toBeDisabled();
  expect(trigger).toHaveAttribute("title", "Available after the first message.");
  await userEvent.click(trigger);
  expect(api.refresh).not.toHaveBeenCalled();
  expect(api.start).not.toHaveBeenCalled();
  expect(screen.getByTestId("routing")).toHaveTextContent(":activity");
  view.rerender(<Harness conversation="chat" />);
  expect(screen.getByRole("button", { name: "Open workspace" })).toBeEnabled();
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  expect(api.refresh).toHaveBeenCalledOnce();
  expect(api.start).not.toHaveBeenCalled();
});
it("does not open an existing conversation whose first message has not been sent", async () => {
  const view = render(<Harness hasMessages={false} />);
  const trigger = screen.getByRole("button", { name: "Open workspace" });
  expect(trigger).toBeDisabled();
  await userEvent.click(trigger);
  expect(api.refresh).not.toHaveBeenCalled();
  expect(api.start).not.toHaveBeenCalled();
  view.rerender(<Harness hasMessages />);
  expect(screen.getByRole("button", { name: "Open workspace" })).toBeEnabled();
});
it("reports read failure and refreshes without provisioning", async () => {
  api.error = new Error("Unavailable");
  render(<Harness />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  await act(async () => {});
  expect(screen.getByRole("alert")).toHaveTextContent("Could not load");
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(api.refresh).toHaveBeenCalledTimes(2);
  expect(api.start).not.toHaveBeenCalled();
});

it("can end, refresh and remember the selected desktop through its own address", async () => {
  render(<Harness />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  await userEvent.click(screen.getByRole("button", { name: "Desktop tab" }));
  await userEvent.click(screen.getByRole("button", { name: "End test environment" }));
  expect(api.end).toHaveBeenCalledWith({ conversation: "chat", agent, kind: "desktop" });
  await userEvent.click(screen.getByRole("button", { name: "Refresh test state" }));
  expect(api.refresh).toHaveBeenCalledTimes(2);
  await userEvent.click(screen.getByRole("button", { name: "Receive test state" }));
  expect(api.remember).toHaveBeenCalledWith({ ...environment, kind: "desktop" });
});
it("opens Files without creating or provisioning an environment", async () => {
  render(<Harness />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  expect(api.start).not.toHaveBeenCalled();
});
it("holds the loading geometry until a readiness read arrives", async () => {
  api.items = undefined;
  api.isLoading = true;
  render(<Harness />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  expect(screen.getByRole("status")).toHaveTextContent("Loading environment");
  expect(api.start).not.toHaveBeenCalled();
});

function readResult(items = api.items ?? []): NonNullable<Awaited<ReturnType<typeof api.refresh>>> {
  return { data: { items }, error: null };
}

it("keeps a legacy browser activity visible after a read finds no owned environment", async () => {
  useBrowserPanelStore.getState().open("legacy-call", true);
  vi.mocked(api.refresh).mockResolvedValue(readResult());
  render(<Harness />);
  await waitFor(() => expect(api.refresh).toHaveBeenCalledOnce());
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
  await userEvent.click(screen.getByRole("button", { name: "Show visual" }));
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  await waitFor(() => expect(api.refresh).toHaveBeenCalledTimes(2));
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
  expect(
    screen.queryByRole("button", { name: "Prepare test environment" }),
  ).not.toBeInTheDocument();
  expect(api.start).not.toHaveBeenCalled();
});

it("keeps the selected owned Browser when returning from Desktop", async () => {
  api.items = [
    { ...environment, id: ownedId, state: "ready" },
    { ...environment, kind: "desktop" },
  ];
  useBrowserPanelStore.getState().open("legacy-call", true);
  vi.mocked(api.refresh).mockResolvedValue(readResult());
  render(<Harness browses={activity("legacy-call")} />);
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:browser");
  await userEvent.click(screen.getByRole("button", { name: "Desktop tab" }));
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:browser");
  expect(api.start).not.toHaveBeenCalled();
});

it.each(["ready", "starting"] as const)(
  "uses the actual %s owned target only after a fresh authoritative read",
  async (state) => {
    const answer = Promise.withResolvers<Awaited<ReturnType<typeof api.refresh>>>();
    const owned = { ...environment, id: "22222222-2222-4222-8222-222222222222", state };
    api.items = [owned, { ...environment, kind: "desktop" }];
    vi.mocked(api.refresh).mockReturnValue(answer.promise);
    useBrowserPanelStore.getState().open("owned-call", true);
    render(<Harness browses={activity("owned-call")} />);
    expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
    await act(async () => answer.resolve(readResult()));
    expect(screen.getByTestId("routing")).toHaveTextContent("browser:browser");
    expect(screen.getByTestId("environment-target")).toHaveTextContent(owned.id);
    expect(api.start).not.toHaveBeenCalled();
    expect(api.refresh).toHaveBeenCalledOnce();
  },
);

it.each([null, "33333333-3333-4333-8333-333333333333"])(
  "keeps an independent delegate browser when its environment is %s",
  async (environmentId) => {
    const owned = { ...environment, id: ownedId, state: "ready" as const };
    api.items = [owned, { ...environment, kind: "desktop" }];
    vi.mocked(api.refresh).mockResolvedValue(readResult());
    useBrowserPanelStore.getState().open("delegate-call", true);
    render(<Harness browses={activity("delegate-call", environmentId)} />);
    await waitFor(() => expect(api.refresh).toHaveBeenCalledOnce());
    expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
    expect(api.start).not.toHaveBeenCalled();
  },
);

it("requires a fresh read when an activity acquires its actual environment identity", async () => {
  const owned = { ...environment, id: ownedId, state: "ready" as const };
  api.items = [owned, { ...environment, kind: "desktop" }];
  vi.mocked(api.refresh).mockResolvedValue(readResult());
  useBrowserPanelStore.getState().open("owned-call", true);
  const view = render(<Harness browses={activity("owned-call", null)} />);
  await waitFor(() => expect(api.refresh).toHaveBeenCalledOnce());
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
  view.rerender(<Harness browses={activity("owned-call")} />);
  await waitFor(() => expect(api.refresh).toHaveBeenCalledTimes(2));
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:browser");
  expect(api.start).not.toHaveBeenCalled();
});

it.each(["Desktop tab", "Show visual"])(
  "does not preempt %s when an old readiness read completes",
  async (control) => {
    const answer = Promise.withResolvers<Awaited<ReturnType<typeof api.refresh>>>();
    vi.mocked(api.refresh).mockReturnValue(answer.promise);
    useBrowserPanelStore.getState().open("owned-call", true);
    render(<Harness browses={activity("owned-call")} />);
    await userEvent.click(screen.getByRole("button", { name: control }));
    const owned = {
      ...environment,
      id: "22222222-2222-4222-8222-222222222222",
      state: "ready" as const,
    };
    await act(async () => answer.resolve(readResult([owned])));
    expect(screen.getByTestId("routing")).toHaveTextContent(
      control === "Desktop tab" ? "desktop:desktop" : "visuals:activity",
    );
    expect(api.start).not.toHaveBeenCalled();
  },
);

it("rechecks a new activity call and ignores the superseded result", async () => {
  const first = Promise.withResolvers<Awaited<ReturnType<typeof api.refresh>>>();
  vi.mocked(api.refresh).mockReturnValueOnce(first.promise).mockResolvedValue(readResult());
  useBrowserPanelStore.getState().open("first-call", true);
  render(<Harness browses={activity("first-call")} />);
  await act(async () => useBrowserPanelStore.getState().open("second-call", true));
  expect(api.refresh).toHaveBeenCalledTimes(2);
  const owned = {
    ...environment,
    id: "22222222-2222-4222-8222-222222222222",
    state: "ready" as const,
  };
  await act(async () => first.resolve(readResult([owned])));
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
  expect(api.start).not.toHaveBeenCalled();
});

it("keeps legacy activity when readiness fails despite a cached owned target", async () => {
  const owned = {
    ...environment,
    id: "22222222-2222-4222-8222-222222222222",
    state: "ready" as const,
  };
  api.items = [owned, { ...environment, kind: "desktop" }];
  vi.mocked(api.refresh).mockResolvedValue({
    ...readResult(),
    error: new Error("Controlled read refusal"),
  });
  useBrowserPanelStore.getState().open("legacy-call", true);
  render(<Harness browses={activity("legacy-call")} />);
  await act(async () => {});
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
  expect(api.start).not.toHaveBeenCalled();
});

it.each(["failed", "expired", "not_started"] as const)(
  "does not replace legacy activity with a %s owned target",
  async (state) => {
    const owned = { ...environment, id: "22222222-2222-4222-8222-222222222222", state };
    vi.mocked(api.refresh).mockResolvedValue(readResult([owned]));
    useBrowserPanelStore.getState().open("legacy-call", true);
    render(<Harness browses={activity("legacy-call")} />);
    await act(async () => {});
    expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
    expect(api.start).not.toHaveBeenCalled();
  },
);

it("refreshes an already selected owned browser when another activity call arrives", async () => {
  api.items = [
    { ...environment, id: ownedId, state: "ready" },
    { ...environment, kind: "desktop" },
  ];
  vi.mocked(api.refresh).mockResolvedValue(readResult());
  useBrowserPanelStore.getState().open("first-call", true);
  render(<Harness browses={activity("first-call")} />);
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  await act(async () => useBrowserPanelStore.getState().open("second-call", true));
  expect(api.refresh).toHaveBeenCalledTimes(2);
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:browser");
  expect(api.start).not.toHaveBeenCalled();
});

it("keeps legacy activity when the refresh was cancelled by a scope change", async () => {
  vi.mocked(api.refresh).mockResolvedValue(null);
  useBrowserPanelStore.getState().open("legacy-call", true);
  render(<Harness />);
  await act(async () => {});
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
  expect(api.start).not.toHaveBeenCalled();
});

it("falls back to legacy activity when the selected agent no longer offers the remembered browser", async () => {
  api.items = [
    { ...environment, id: ownedId, state: "ready" },
    { ...environment, kind: "desktop" },
  ];
  vi.mocked(api.refresh).mockResolvedValue(readResult());
  useBrowserPanelStore.getState().open("legacy-call", true);
  const view = render(<Harness browses={activity("legacy-call")} />);
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:browser");
  view.rerender(<Harness availablePanels={[]} />);
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
  expect(
    screen.queryByRole("button", { name: "Prepare test environment" }),
  ).not.toBeInTheDocument();
  expect(api.start).not.toHaveBeenCalled();
});

it("retains the same owned view mounts across tab changes and the next message", async () => {
  const desktop = {
    ...environment,
    kind: "desktop" as const,
    id: ownedId,
    state: "ready" as const,
  };
  api.items = [environment, desktop];
  const frames = activity("desktop-call").map((entry) => ({ ...entry, navigable: false }));
  vi.mocked(api.refresh).mockResolvedValue(readResult());
  const view = render(<Harness browses={frames} />);
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
  expect(lifetime.mounts).toEqual(["browser", "desktop"]);
  view.rerender(<Harness browses={[]} />);
  expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop");
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  await userEvent.click(screen.getByRole("button", { name: "Desktop tab" }));
  expect(lifetime.mounts).toEqual(["browser", "desktop"]);
  expect(lifetime.unmounts).toEqual([]);
  expect(api.start).not.toHaveBeenCalled();
});

it("does not replace a reader's selection while desktop authority is being checked", async () => {
  const answer = Promise.withResolvers<Awaited<ReturnType<typeof api.refresh>>>();
  vi.mocked(api.refresh).mockReturnValue(answer.promise);
  const frames = activity("desktop-call").map((entry) => ({ ...entry, navigable: false }));
  render(<Harness browses={frames} />);
  await userEvent.click(screen.getByRole("button", { name: "Show visual" }));
  await act(async () =>
    answer.resolve(readResult([{ ...environment, kind: "desktop", id: ownedId, state: "ready" }])),
  );
  expect(screen.getByTestId("routing")).toHaveTextContent("visuals:activity");
  expect(api.start).not.toHaveBeenCalled();
});

it("refuses an unrelated desktop environment identity", async () => {
  vi.mocked(api.refresh).mockResolvedValue(
    readResult([{ ...environment, kind: "desktop", id: "foreign", state: "ready" }]),
  );
  const frames = activity("desktop-call").map((entry) => ({ ...entry, navigable: false }));
  render(<Harness browses={frames} />);
  await act(async () => {});
  expect(screen.getByTestId("routing")).toHaveTextContent(":activity");
  expect(api.start).not.toHaveBeenCalled();
});

it.each(["failed", "expired", "not_started"] as const)(
  "does not auto-open a %s desktop",
  async (state) => {
    vi.mocked(api.refresh).mockResolvedValue(
      readResult([{ ...environment, kind: "desktop", id: ownedId, state }]),
    );
    render(
      <Harness
        browses={activity("desktop-call").map((entry) => ({ ...entry, navigable: false }))}
      />,
    );
    await act(async () => {});
    expect(screen.getByTestId("routing")).toHaveTextContent(":activity");
  },
);

it("does not reopen a dismissed desktop on the next tool action in the same environment", async () => {
  const owned = { ...environment, kind: "desktop" as const, id: ownedId, state: "ready" as const };
  api.items = [environment, owned];
  vi.mocked(api.refresh).mockResolvedValue(readResult());
  const frames = (id: string) => activity(id).map((entry) => ({ ...entry, navigable: false }));
  const view = render(<Harness browses={frames("first")} />);
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  view.rerender(<Harness browses={frames("second")} />);
  await act(async () => {});
  expect(screen.getByTestId("routing")).toHaveTextContent(":desktop");
  expect(api.refresh).toHaveBeenCalledOnce();
});

it("propagates an explicit refresh refusal to the view rather than reporting success", async () => {
  const error = new Error("Controlled refresh refusal");
  render(<Harness />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  vi.mocked(api.refresh).mockResolvedValue({ data: undefined, error });
  await userEvent.click(screen.getByRole("button", { name: "Refresh test state" }));
  await waitFor(() => expect(lifetime.errors).toEqual([error]));
});

it("keeps sources open when a desktop becomes ready in the background", async () => {
  const answer = Promise.withResolvers<Awaited<ReturnType<typeof api.refresh>>>();
  vi.mocked(api.refresh).mockReturnValue(answer.promise);
  const frames = activity("desktop-call").map((entry) => ({ ...entry, navigable: false }));
  render(<Harness browses={frames} />);
  await act(async () => useSourcesPanelStore.setState({ isOpen: true }));
  await act(async () =>
    answer.resolve(readResult([{ ...environment, kind: "desktop", id: ownedId, state: "ready" }])),
  );
  expect(useSourcesPanelStore.getState().isOpen).toBe(true);
  expect(screen.getByTestId("routing")).toHaveTextContent(":activity");
  expect(api.start).not.toHaveBeenCalled();
});

it("opens the live pane in one click and restores that last tab after hiding it", async () => {
  api.items = [environment, { ...environment, kind: "desktop", id: ownedId, state: "ready" }];
  render(<Harness />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  expect(api.start).not.toHaveBeenCalled();
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop");
  expect(api.refresh).toHaveBeenCalledOnce();
});

it("opens Files on a read error when the agent has no Browser or Desktop capability", async () => {
  vi.mocked(api.refresh).mockResolvedValue({ data: undefined, error: new Error("Offline") });
  render(<Harness availablePanels={[]} />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("files:activity"));
  expect(lifetime.mounts).toEqual([]);
  expect(api.start).not.toHaveBeenCalled();
});

it("keeps the empty Files-only workspace disabled", async () => {
  render(<Harness conversation={null} availablePanels={[]} />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  expect(screen.getByRole("button", { name: "Open workspace" })).toBeDisabled();
  expect(screen.getByTestId("routing")).toHaveTextContent(":activity");
  expect(lifetime.mounts).toEqual([]);
  expect(api.start).not.toHaveBeenCalled();
  expect(api.refresh).not.toHaveBeenCalled();
});

function liveActivity(
  panel: WorkspaceActivity["panel"],
  id = "call",
  runId?: string,
): WorkspaceActivity {
  const auth = useAuthStore.getState();
  return {
    id,
    runId,
    scope: workspaceActivityScope(
      auth.sessionOwnerId ?? auth.user?.id ?? null,
      auth.user?.id ?? null,
      useOrgStore.getState().activeOrgId,
      "chat",
      agent,
      "agent",
    ),
    panel,
    settled: false,
  };
}

it.each(["browser", "desktop"] as const)(
  "opens %s on live registry activity without starting it",
  async (panel) => {
    const view = render(<Harness />);
    await userEvent.click(screen.getByRole("button", { name: "Show visual" }));
    view.rerender(<Harness liveActivity={liveActivity(panel)} />);
    await waitFor(() =>
      expect(screen.getByTestId("routing")).toHaveTextContent(`${panel}:${panel}`),
    );
    expect(api.start).not.toHaveBeenCalled();
  },
);

it.each(["browser", "desktop"] as const)(
  "does not reopen dismissed %s on results, frames or a delayed readiness response",
  async (panel) => {
    const answer = Promise.withResolvers<Awaited<ReturnType<typeof api.refresh>>>();
    vi.mocked(api.refresh).mockReturnValue(answer.promise);
    const cue = liveActivity(panel, "call", "run-1");
    const view = render(<Harness liveActivity={cue} />);
    await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
    view.rerender(
      <Harness
        liveActivity={{ ...cue, settled: true }}
        browses={activity("frame").map((b) => ({ ...b, navigable: panel === "browser" }))}
      />,
    );
    await act(async () => answer.resolve(readResult()));
    expect(screen.getByTestId("routing")).toHaveTextContent(`:${panel}`);
    view.rerender(<Harness liveActivity={liveActivity(panel, "next-call", "run-1")} />);
    if (panel === "desktop") {
      expect(screen.getByTestId("routing")).toHaveTextContent(":desktop");
      view.rerender(<Harness liveActivity={liveActivity(panel, "new-call", "run-2")} />);
    }
    await waitFor(() =>
      expect(screen.getByTestId("routing")).toHaveTextContent(`${panel}:${panel}`),
    );
    expect(api.start).not.toHaveBeenCalled();
  },
);

it("opens a fast finished call even when its start and result share a render", async () => {
  render(<Harness liveActivity={{ ...liveActivity("browser"), settled: true }} />);
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("browser:browser"));
  expect(api.start).not.toHaveBeenCalled();
});

it("ignores activity from another actor, owner, organization, conversation, agent or target", async () => {
  const cue = liveActivity("browser");
  const parts: unknown = JSON.parse(cue.scope);
  if (!Array.isArray(parts)) throw new Error("Expected scope fields");
  const view = render(<Harness />);
  for (let i = 0; i < parts.length; i++) {
    const foreign = [...parts];
    foreign[i] = "other";
    view.rerender(<Harness liveActivity={{ ...cue, scope: JSON.stringify(foreign) }} />);
    await act(async () => {});
    expect(screen.getByTestId("routing")).toHaveTextContent(":activity");
  }
  expect(api.refresh).not.toHaveBeenCalled();
  expect(api.start).not.toHaveBeenCalled();
});

it("routes a fresh legacy browser frame to its run view without treating it as an owned environment", async () => {
  const cue = liveActivity("browser");
  const view = render(<Harness liveActivity={cue} />);
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:browser");
  view.rerender(
    <Harness
      liveActivity={{ ...cue, legacyBrowserCallId: "legacy" }}
      browses={activity("legacy", null)}
    />,
  );
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity"));
  expect(useBrowserPanelStore.getState().openCallId).toBe("legacy");
  expect(api.start).not.toHaveBeenCalled();
});

it("does not reopen a dismissed preview when its legacy frame arrives", async () => {
  const cue = liveActivity("browser");
  const view = render(<Harness liveActivity={cue} />);
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  view.rerender(
    <Harness
      liveActivity={{ ...cue, legacyBrowserCallId: "legacy", settled: true }}
      browses={activity("legacy", null)}
    />,
  );
  await act(async () => {});
  expect(screen.getByTestId("routing")).toHaveTextContent(":browser");
  expect(useBrowserPanelStore.getState().openCallId).toBeNull();
});

it("routes a fast legacy call when the tool and frame arrive in the same render", async () => {
  render(
    <Harness
      liveActivity={{ ...liveActivity("browser"), settled: true, legacyBrowserCallId: "legacy" }}
      browses={activity("legacy", null)}
    />,
  );
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity"));
  expect(useBrowserPanelStore.getState().openCallId).toBe("legacy");
  expect(api.start).not.toHaveBeenCalled();
});

it("toggles the whole workspace from the composer and reopens its last tab", async () => {
  render(<Harness />);
  const folder = screen.getByRole("button", { name: "Open workspace" });
  expect(folder).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(folder);
  expect(folder).toHaveAttribute("aria-expanded", "true");
  await userEvent.click(screen.getByRole("button", { name: "Desktop tab" }));
  expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop");
  await userEvent.click(folder);
  expect(folder).toHaveAttribute("aria-expanded", "false");
  expect(screen.getByTestId("routing")).toHaveTextContent(":desktop");
  await userEvent.click(folder);
  expect(folder).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop");
  expect(api.start).not.toHaveBeenCalled();
});

it("forgets the last toggled panel when the conversation changes", async () => {
  const view = render(<Harness />);
  await userEvent.click(screen.getByRole("button", { name: "Desktop tab" }));
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  view.rerender(<Harness conversation="another-chat" />);
  expect(screen.getByRole("button", { name: "Open workspace" })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  expect(screen.getByTestId("routing")).toHaveTextContent(":activity");
  expect(screen.getByTestId("routing")).not.toHaveTextContent("desktop");
  expect(api.start).not.toHaveBeenCalled();
});

it("restores an automatically opened legacy browser without provisioning or reading readiness", async () => {
  useBrowserPanelStore.getState().open("existing-browser-call", true);
  render(<Harness availablePanels={[]} />);
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  expect(screen.getByTestId("routing")).toHaveTextContent(":activity");
  vi.mocked(api.refresh).mockClear();
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:activity");
  expect(api.refresh).not.toHaveBeenCalled();
  expect(api.start).not.toHaveBeenCalled();
  expect(api.end).not.toHaveBeenCalled();
});

it("keeps Files reachable after readiness fails for an agent with no live environments", async () => {
  vi.mocked(api.refresh).mockRejectedValueOnce(new Error("offline"));
  render(<Harness availablePanels={[]} />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  expect(screen.getByTestId("routing")).toHaveTextContent("files:activity");
  expect(api.start).not.toHaveBeenCalled();
});

it("ignores readiness whose identity fence expired during opening", async () => {
  vi.mocked(api.refresh).mockResolvedValueOnce(null);
  render(<Harness />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  expect(screen.getByTestId("routing")).toHaveTextContent(":activity");
  expect(screen.getByRole("button", { name: "Open workspace" })).toBeEnabled();
  expect(api.start).not.toHaveBeenCalled();
});

it("does not replay a settled legacy activity over a later manual pane selection", async () => {
  useAuthStore.setState({
    user: { id: "actor", email: "actor@example.com", is_active: true, created_at: "2026-11-20" },
    sessionOwnerId: "owner",
  });
  useOrgStore.setState({ activeOrgId: "org" });
  const cue = { ...liveActivity("browser"), legacyBrowserCallId: "legacy" };
  const view = render(<Harness liveActivity={cue} />);
  await waitFor(() => expect(useBrowserPanelStore.getState().openCallId).toBe("legacy"));
  await userEvent.click(screen.getByRole("button", { name: "Desktop tab" }));
  const request = useBrowserPanelStore.getState().openRequest;
  view.rerender(<Harness liveActivity={{ ...cue, settled: true }} />);
  expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop");
  expect(useBrowserPanelStore.getState().openRequest).toBe(request);
});

it("opens the local desktop pane while the first screenshot is still waiting", async () => {
  render(
    <Harness availablePanels={["desktop"]} localDesktop browses={localOpened("desktop-call")} />,
  );
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
  expect(screen.getByText("Preparing environment")).toBeInTheDocument();
  expect(screen.queryByText("Environment not started")).not.toBeInTheDocument();
  expect(api.start).not.toHaveBeenCalled();
});

it.each([true, false])(
  "shows the paired screen and Take over with the Local computer toggle set to %s",
  async (localDesktop) => {
    render(
      <Harness
        availablePanels={["desktop"]}
        localDesktop={localDesktop}
        browses={localScreen("desktop-call")}
      />,
    );
    await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
    expect(screen.getByRole("heading", { name: "Desktop" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Take over" })).toBeEnabled();
    expect(
      screen.queryByRole("button", { name: "Prepare test environment" }),
    ).not.toBeInTheDocument();
    expect(api.start).not.toHaveBeenCalled();
  },
);

it("shows managed Desktop when a later managed run follows a local run", async () => {
  api.items = [environment, { ...environment, kind: "desktop", id: ownedId, state: "not_started" }];
  const frames = localScreen("desktop-call");
  const view = render(<Harness availablePanels={["desktop"]} localDesktop browses={frames} />);
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
  expect(screen.getByRole("button", { name: "Take over" })).toBeEnabled();
  view.rerender(<Harness availablePanels={["desktop"]} browses={frames} />);
  expect(screen.getByRole("button", { name: "Take over" })).toBeEnabled();
  const managed = activity("managed").map((entry) => ({ ...entry, navigable: false }));
  view.rerender(<Harness availablePanels={["desktop"]} browses={[...frames, ...managed]} />);
  await userEvent.click(screen.getByRole("button", { name: "Desktop tab" }));
  expect(screen.getByRole("button", { name: "Prepare test environment" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Take over" })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Desktop" })).not.toBeInTheDocument();
});

it("does not refetch readiness for every local desktop frame", async () => {
  const first = localScreen("desktop-call", "run-1");
  const cue = liveActivity("desktop", "desktop-call", "run-1");
  const desktopPanels = ["desktop"] as const;
  const view = render(
    <Harness availablePanels={desktopPanels} localDesktop browses={first} liveActivity={cue} />,
  );
  await waitFor(() => expect(api.refresh).toHaveBeenCalledOnce());
  vi.mocked(api.refresh).mockClear();
  const next = applyBrowserFrame(first, {
    kind: "browser_frame",
    call_id: "desktop-call",
    step: 2,
    image: "data:image/jpeg;base64,BB==",
  });
  view.rerender(
    <Harness availablePanels={desktopPanels} localDesktop browses={next} liveActivity={cue} />,
  );
  expect(api.refresh).not.toHaveBeenCalled();
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  const later = applyBrowserFrame(next, {
    kind: "browser_frame",
    call_id: "desktop-call",
    step: 3,
    image: "data:image/jpeg;base64,CC==",
  });
  view.rerender(
    <Harness availablePanels={desktopPanels} localDesktop browses={later} liveActivity={cue} />,
  );
  expect(api.refresh).not.toHaveBeenCalled();
});

it.each([
  [[], "Environment not started"],
  [
    localScreen("previous", "run-0").map((browse) => ({ ...browse, outcome: "done" as const })),
    "This computer",
  ],
] as const)(
  "reports a paired-computer disconnect when admission fails before a desktop frame",
  async (browses, stale) => {
    render(
      <Harness
        availablePanels={["desktop"]}
        localDesktop
        browses={[...browses]}
        localUnavailable="Your computer is not connected: open the AgenticOS app on it"
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
    expect(
      screen.getByText("Your computer is not connected: open the AgenticOS app on it"),
    ).toBeInTheDocument();
    expect(screen.queryByText(stale)).not.toBeInTheDocument();
  },
);

it("reports a disconnect even when readiness still asks for a paired device", async () => {
  api.items = [
    environment,
    {
      ...environment,
      kind: "desktop",
      refusal: {
        code: "local_device_required",
        message: "Open this computer through your paired desktop app.",
      },
    },
  ];
  render(
    <Harness
      availablePanels={["desktop"]}
      localDesktop
      localUnavailable="Your computer is not connected: open the AgenticOS app on it"
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  expect(
    screen.getByText("Your computer is not connected: open the AgenticOS app on it"),
  ).toBeInTheDocument();
  expect(
    screen.queryByText("Open this computer through your paired desktop app."),
  ).not.toBeInTheDocument();
  expect(screen.queryByText("Environment not started")).not.toBeInTheDocument();
});

it("opens the local desktop pane from Workspace without starting an environment", async () => {
  render(<Harness availablePanels={["desktop"]} localDesktop />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop");
  expect(screen.getByText("Environment not started")).toBeInTheDocument();
  expect(api.start).not.toHaveBeenCalled();
  expect(api.refresh).not.toHaveBeenCalled();
});

it("reopens a pinned local desktop when a later run starts", async () => {
  const view = render(<Harness localDesktop browses={localScreen("first")} />);
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
  await userEvent.click(screen.getByRole("button", { name: "Pin desktop" }));
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  expect(screen.getByTestId("routing")).toHaveTextContent(":desktop");
  view.rerender(
    <Harness
      localDesktop
      browses={localScreen("second", "run-2")}
      liveActivity={liveActivity("desktop", "second")}
    />,
  );
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
});

it("shows the paired-device instruction when readiness says a local device is required", async () => {
  api.items = [
    environment,
    {
      ...environment,
      kind: "desktop",
      refusal: {
        code: "local_device_required",
        message: "Open this computer through your paired desktop app.",
      },
    },
  ];
  render(<Harness availablePanels={["desktop"]} />);
  await userEvent.click(screen.getByRole("button", { name: "Desktop tab" }));
  expect(
    screen.getByText("Open this computer through your paired desktop app."),
  ).toBeInTheDocument();
  expect(screen.queryByText("Environment not started")).not.toBeInTheDocument();
  expect(api.start).not.toHaveBeenCalled();
});

it("keeps Desktop collapsed after the next computer call in the same run", async () => {
  const first = localScreen("desktop-call", "run-1");
  const view = render(
    <Harness
      availablePanels={["desktop"]}
      localDesktop
      browses={first}
      liveActivity={liveActivity("desktop", "desktop-call", "run-1")}
    />,
  );
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  expect(screen.getByTestId("routing")).toHaveTextContent(":desktop");
  const second = applyBrowserFrame(first, {
    kind: "browser_frame",
    call_id: "desktop-call",
    step: 2,
    image: "data:image/jpeg;base64,BB==",
  });
  view.rerender(
    <Harness
      availablePanels={["desktop"]}
      localDesktop
      browses={second}
      liveActivity={liveActivity("desktop", "desktop-act", "run-1")}
    />,
  );
  expect(screen.getByTestId("routing")).toHaveTextContent(":desktop");
  expect(screen.getByRole("button", { name: "Open workspace" })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
});

it("keeps Desktop collapsed when the next computer call has no run id", async () => {
  const first = localScreen("desktop-call", "run-1");
  const view = render(
    <Harness
      availablePanels={["desktop"]}
      localDesktop
      browses={first}
      liveActivity={liveActivity("desktop", "desktop-call")}
    />,
  );
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  const second = applyBrowserFrame(first, {
    kind: "browser_frame",
    call_id: "desktop-call",
    step: 2,
    image: "data:image/jpeg;base64,BB==",
  });
  view.rerender(
    <Harness
      availablePanels={["desktop"]}
      localDesktop
      browses={second}
      liveActivity={liveActivity("desktop", "desktop-act")}
    />,
  );
  expect(screen.getByTestId("routing")).toHaveTextContent(":desktop");
  expect(screen.getByRole("button", { name: "Open workspace" })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
});

it("keeps a pinned Desktop selected and honors collapse during tool activity", async () => {
  const frames = localScreen("desktop-call");
  const view = render(
    <Harness
      localDesktop
      browses={frames}
      liveActivity={liveActivity("desktop", "desktop-call", "run-1")}
    />,
  );
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
  await userEvent.click(screen.getByRole("button", { name: "Pin desktop" }));
  expect(screen.getByRole("button", { name: "Unpin desktop" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await userEvent.click(screen.getByRole("button", { name: "Unpin desktop" }));
  expect(screen.getByRole("button", { name: "Pin desktop" })).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  await userEvent.click(screen.getByRole("button", { name: "Pin desktop" }));
  const browserActivity = { ...liveActivity("browser", "browse"), legacyBrowserCallId: "legacy" };
  view.rerender(<Harness localDesktop browses={frames} liveActivity={browserActivity} />);
  expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop");
  expect(useBrowserPanelStore.getState().openCallId).toBeNull();
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  view.rerender(
    <Harness
      localDesktop
      browses={frames}
      liveActivity={liveActivity("desktop", "desktop-act", "run-1")}
    />,
  );
  expect(screen.getByTestId("routing")).toHaveTextContent(":desktop");
  expect(screen.getByRole("button", { name: "Open workspace" })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  act(() => useBrowserPanelStore.getState().open("automatic-browser", true));
  expect(screen.getByRole("button", { name: "Close workspace" })).toHaveAttribute(
    "aria-expanded",
    "true",
  );
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:");
});

it("lets a later managed Desktop open after an unpinned Desktop was collapsed", async () => {
  const first = {
    ...environment,
    kind: "desktop" as const,
    id: ownedId,
    state: "ready" as const,
  };
  api.items = [environment, first];
  vi.mocked(api.refresh).mockResolvedValue(readResult());
  const frames = (id: string, environmentId: string) =>
    activity(id, environmentId).map((entry) => ({ ...entry, navigable: false }));
  const view = render(<Harness browses={frames("first", ownedId)} />);
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  expect(screen.getByTestId("routing")).toHaveTextContent(":desktop");
  const nextId = "33333333-3333-4333-8333-333333333333";
  api.items = [environment, { ...first, id: nextId }];
  vi.mocked(api.refresh).mockResolvedValue(readResult());
  view.rerender(<Harness browses={frames("second", nextId)} />);
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
});

it("does not open a local desktop over sources, another pane, or a collapsed Desktop", async () => {
  await act(async () => useSourcesPanelStore.setState({ isOpen: true }));
  const sources = render(
    <Harness availablePanels={["desktop"]} localDesktop browses={localScreen("desktop-call")} />,
  );
  expect(screen.getByTestId("routing")).toHaveTextContent(":activity");
  sources.unmount();
  await act(async () => useSourcesPanelStore.setState({ isOpen: false }));

  const browser = render(
    <Harness availablePanels={["browser", "desktop"]} localDesktop browses={[]} />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Browser tab" }));
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:");
  browser.rerender(
    <Harness
      availablePanels={["browser", "desktop"]}
      localDesktop
      browses={localScreen("desktop-call")}
    />,
  );
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:");
  browser.unmount();

  const collapsed = render(<Harness localDesktop browses={localScreen("first")} />);
  await waitFor(() => expect(screen.getByTestId("routing")).toHaveTextContent("desktop:desktop"));
  await userEvent.click(screen.getAllByRole("button", { name: "Close workspace" })[0]!);
  expect(screen.getByTestId("routing")).toHaveTextContent(":desktop");
  collapsed.rerender(<Harness localDesktop browses={localScreen("second", "run-2")} />);
  expect(screen.getByTestId("routing")).toHaveTextContent(":desktop");
  expect(screen.getByRole("button", { name: "Open workspace" })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
});

it("keeps a visible browser error surface and offers Retry when readiness fails", async () => {
  vi.mocked(api.refresh).mockRejectedValueOnce(new Error("offline"));
  render(<Harness />);
  await userEvent.click(screen.getByRole("button", { name: "Open workspace" }));
  expect(screen.getByTestId("routing")).toHaveTextContent("browser:browser");
  expect(screen.getByRole("alert")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(api.refresh).toHaveBeenCalledTimes(2);
  expect(api.start).not.toHaveBeenCalled();
  expect(screen.queryByRole("alert")).toBeNull();
});

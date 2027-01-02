import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ChatMessage, ToolCall } from "@/types";
import type { ArtifactTheme } from "@/types/artifact";
import { useThemeStore } from "@/stores/theme-store";
import { useVisualStreamStore } from "@/stores/visual-stream-store";
import { ChatAppPanel } from "./chat-app-panel";
import { ChatAppCard } from "./tool-results/artifact";
import { latestApps, conversationApps } from "./chat-apps";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";

const details = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-artifacts", () => ({ useArtifactDetail: details }));
vi.mock("@/components/artifacts/artifact-frame", () => ({
  ArtifactFrame: ({
    versionId,
    theme,
    onPreviewSettled,
  }: {
    versionId: string;
    theme: ArtifactTheme;
    onPreviewSettled?: () => void;
  }) => (
    <div style={{ colorScheme: theme }}>
      Published {versionId}
      {onPreviewSettled && <button onClick={onPreviewSettled}>Version loaded</button>}
    </div>
  ),
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("id=b3b26d97-3bd8-461f-bd19-2f5a5b0e8280"),
  usePathname: () => "/chat",
}));

const call: ToolCall = { id: "c", name: "publish_artifact", args: {}, status: "pending" };
const agent = new Map([
  ["bot", { name: "Scribe", slug: "scribe", hasAvatar: false, colorSlot: 4 }],
]);
function message(toolCalls: ToolCall[], fields: Partial<ChatMessage> = {}): ChatMessage {
  return {
    id: "msg",
    role: "assistant",
    isStreaming: true,
    agentId: "bot",
    content: "",
    timestamp: new Date(),
    toolCalls,
    ...fields,
  };
}
function done(version: number, artifactId = "page", title = "History"): ToolCall {
  return {
    ...call,
    id: artifactId + "-" + version,
    status: "completed",
    result: JSON.stringify({
      kind: "artifact",
      artifact_id: artifactId,
      version_id: "v" + version,
      version,
      title,
    }),
  };
}
function Manual() {
  const { openPanel } = useRequiredChatWorkspace();
  return <button onClick={() => openPanel("apps")}>Manual</button>;
}
function view(messages: ChatMessage[], autoOpen = true, id = "conversation") {
  return (
    <ChatWorkspaceProvider shared conversationId={id} apps={conversationApps(messages)}>
      <Manual />
      <ChatAppPanel autoOpen={autoOpen} contained={false} agents={agent} />
    </ChatWorkspaceProvider>
  );
}
function PinDesktop() {
  const { openEnvironment, setDesktopPinned, activePanel, desktopPinned } =
    useRequiredChatWorkspace();
  return (
    <>
      <button
        onClick={() => {
          openEnvironment("desktop");
          setDesktopPinned(true);
        }}
      >
        Pin desktop
      </button>
      <span data-testid="workspace-panel">{activePanel ?? "none"}</span>
      <span data-testid="desktop-pinned">{desktopPinned ? "yes" : "no"}</span>
    </>
  );
}
afterEach(() => {
  vi.unstubAllGlobals();
  useVisualStreamStore.setState({ args: {} });
});
beforeEach(() => {
  details.mockReset().mockReturnValue({ data: undefined });
});

function connect(frame: HTMLIFrameElement) {
  const channel = frame.srcdoc.match(/data-channel="([^"]+)"/)?.[1];
  expect(channel).toBeTruthy();
  const { port1, port2 } = new MessageChannel();
  const send = vi.spyOn(port1, "postMessage");
  const close = vi.spyOn(port1, "close");
  const handshake = (
    data: string | undefined,
    origin = "null",
    source = frame.contentWindow,
    ports = [port1],
  ) => fireEvent(window, new MessageEvent("message", { source, origin, data, ports }));
  handshake("wrong");
  handshake(channel, "https://outside.test");
  handshake(channel, "null", window);
  handshake(channel, "null", frame.contentWindow, []);
  expect(send).not.toHaveBeenCalled();
  handshake(channel);
  return {
    send,
    close,
    reply: (data: unknown) => port2.postMessage(data),
    dispose: () => port2.close(),
  };
}

describe("Apps in the conversation workspace", () => {
  it("uses the last successful version, skips other tools, failed, hidden or stale calls", () => {
    const apps = conversationApps([
      message([call], { role: "user" }),
      message([call], { isStreaming: false }),
      message([
        done(1),
        done(2),
        { ...call, name: "other" },
        { ...call, ui_visibility: "private" },
        { ...call, presentation_kind: "generic" },
        { ...call, status: "error" },
        { ...call, status: "completed", result: "refusal" },
        { ...call, status: "unfinished" },
      ]),
    ]);
    expect(apps.map((a) => a.published?.version)).toEqual([2]);
    render(view([message([done(1)])]));
    expect(screen.queryByRole("tabpanel")).toBeNull();
    fireEvent.click(screen.getByText("Manual"));
    expect(screen.getByText("Published v1")).toBeVisible();
    expect(document.querySelector('[data-agent-avatar="bot"] g.mo-root path')).toHaveStyle({
      fill: "var(--avatar-4)",
    });
  });
  it("measures displayed content only, including a media-only page", async () => {
    const ui = render(view([message([call])]));
    const stream = (content: string) =>
      act(() =>
        useVisualStreamStore.setState({ args: { c: { title: "Test", format: "html", content } } }),
      );
    const cursor = () => ui.container.querySelector("[data-app-cursor]");
    stream("<head><title>History</title></head><body><style>.hidden{display:none}</style>");
    expect(ui.container.querySelector("[data-preview-skeleton]")).toBeInTheDocument();
    expect(cursor()).toBeNull();
    stream("<body><hr>");
    const preview = await screen.findByTitle<HTMLIFrameElement>("Live preview");
    const bridge = connect(preview);
    expect(bridge.send).toHaveBeenLastCalledWith([expect.objectContaining({ tag: "hr" })]);
    expect(cursor()).not.toBeVisible();
    bridge.reply([111, 82, false]);
    await waitFor(() => expect(cursor()).toBeVisible());
    expect(cursor()).toHaveStyle({ transform: "translate3d(111px,82px,0)" });
    expect(ui.container.querySelector("[data-preview-skeleton]")).toBeNull();
    stream("<body><h1>Title</h1><p>Hello");
    const source = preview.srcdoc;
    expect(screen.getByTitle("Live preview")).toBe(preview);
    stream(
      "<head><title>Changed</title></head><body><h1>Title</h1><p>Hello<script>other()</script><style>body{color:red}</style>",
    );
    expect(preview.srcdoc).toBe(source);
    expect(cursor()).toHaveStyle({ transform: "translate3d(111px,82px,0)" });
    bridge.reply([400, 201, true]);
    await waitFor(() => expect(cursor()).toHaveAttribute("data-end"));
    bridge.reply([Infinity, 0, false]);
    await waitFor(() => expect(cursor()).not.toBeVisible());
    stream("<head><style>p{color:red}</style></head><body> <script>alert(1)</script>");
    expect(screen.queryByTitle("Live preview")).toBeNull();
    expect(ui.container.querySelector("[data-preview-skeleton]")).toBeInTheDocument();
    expect(cursor()).toBeNull();
    expect(bridge.close).toHaveBeenCalledOnce();
    bridge.dispose();
  });
  it("opens on the first visible part, draws and then hands off to the published version", async () => {
    const ui = render(view([message([call])]));
    expect(screen.getByRole("tabpanel", { name: "Apps" })).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("Scribe · Writing");
    act(() =>
      useVisualStreamStore.setState({ args: { c: '{"title":"Polska","content":"# Warszawa' } }),
    );
    const preview = await screen.findByTitle<HTMLIFrameElement>("Live preview");
    const cursor = ui.container.querySelector("[data-app-cursor]");
    expect(cursor).toBeInTheDocument();
    const source = preview.srcdoc;
    expect(preview).toHaveAttribute("sandbox", "allow-scripts");
    expect(source).toMatch(
      /default-src 'none'.*script-src 'nonce-([^']+)'">[\s\S]*<script nonce="\1"/,
    );
    expect(source).not.toContain("Warszawa");
    const bridge = connect(preview);
    expect(bridge.send).toHaveBeenLastCalledWith([
      expect.objectContaining({ tag: "h1", children: ["Warszawa"] }),
      "\n",
    ]);
    expect(screen.getByRole("heading")).toHaveTextContent("Polska");
    act(() =>
      useVisualStreamStore.setState({
        args: {
          c: {
            format: "html",
            content:
              '<meta http-equiv="refresh" content="0"><script>external()</script><a href="https://out.test/">Text</a><img src="https://out.test/img"><p onclick="external()">Kraków',
          },
        },
      }),
    );
    expect(preview.srcdoc).toBe(source);
    const latest = JSON.stringify(bridge.send.mock.calls.at(-1));
    expect(latest).toContain("Kraków");
    expect(latest).not.toMatch(/external|out\.test|refresh|onclick/);
    ui.rerender(
      view([
        message([
          {
            ...call,
            status: "running",
            args: { name: "history", format: "markdown", content: "**Gdańsk**" },
          },
        ]),
      ]),
    );
    expect(screen.getByRole("status")).toHaveTextContent("Publishing");
    expect(preview.srcdoc).toBe(source);
    expect(bridge.send).toHaveBeenLastCalledWith([
      expect.objectContaining({
        tag: "p",
        children: [expect.objectContaining({ tag: "strong", children: ["Gdańsk"] })],
      }),
      "\n",
    ]);
    bridge.reply([65, 72, false]);
    await waitFor(() => expect(cursor).toBeVisible());
    bridge.dispose();
    ui.rerender(view([message([{ ...done(3), id: "c" }], { isStreaming: false })]));
    expect(screen.getByTitle("Live preview")).toBe(preview);
    expect(ui.container.querySelector("[data-preview-skeleton]")).toBeNull();
    fireEvent.click(screen.getByText("Version loaded"));
    expect(screen.getByText("Published v3")).toBeVisible();
    expect(ui.container.querySelector("[data-app-cursor]")).toBeNull();
    expect(screen.getByTitle("Scribe")).toBeVisible();
    expect(screen.getByRole("link", { name: "Open the app" }).getAttribute("href")).toContain(
      "/apps/page?version=v3",
    );
    expect(screen.queryByTitle("Live preview")).toBeNull();
  });
  it("leaves a dismissed preview closed, opens the next call and releases an interrupted preview", () => {
    const ui = render(view([message([call])]));
    fireEvent.click(screen.getByRole("button", { name: "Close workspace" }));
    ui.rerender(view([message([{ ...call, status: "running" }])]));
    expect(screen.queryByRole("tabpanel")).toBeNull();
    ui.rerender(view([message([{ ...call, id: "new" }])]));
    expect(screen.getByRole("tabpanel")).toBeVisible();
    ui.rerender(view([message([{ ...call, id: "new", status: "unfinished" }])]));
    expect(screen.queryByRole("tabpanel")).toBeNull();
  });
  it("does not present an older report as the result of a refusal", () => {
    const ui = render(view([message([done(1), call])]));
    expect(screen.getByRole("status")).toHaveTextContent("Writing");
    ui.rerender(view([message([done(1), { ...call, status: "error" }])]));
    expect(screen.queryByRole("tabpanel")).toBeNull();
    fireEvent.click(screen.getByText("Manual"));
    expect(screen.getByText("Published v1")).toBeVisible();
  });
  it("does not replace a pinned Desktop when a new App starts streaming", () => {
    const ui = render(
      <ChatWorkspaceProvider
        shared
        conversationId="conversation"
        apps={conversationApps([])}
        environmentPanels={["desktop"]}
      >
        <PinDesktop />
        <ChatAppPanel autoOpen contained={false} agents={agent} />
      </ChatWorkspaceProvider>,
    );
    fireEvent.click(screen.getByText("Pin desktop"));
    expect(screen.getByTestId("workspace-panel")).toHaveTextContent("desktop");
    ui.rerender(
      <ChatWorkspaceProvider
        shared
        conversationId="conversation"
        apps={conversationApps([message([call])])}
        environmentPanels={["desktop"]}
      >
        <PinDesktop />
        <ChatAppPanel autoOpen contained={false} agents={agent} />
      </ChatWorkspaceProvider>,
    );
    expect(screen.getByTestId("desktop-pinned")).toHaveTextContent("yes");
    expect(screen.getByTestId("workspace-panel")).toHaveTextContent("desktop");
    expect(screen.queryByRole("tabpanel", { name: "Apps" })).toBeNull();
  });
  it("does not reopen the other parallel call when one ends", () => {
    const ui = render(view([message([call, { ...call, id: "later" }])]));
    fireEvent.click(screen.getByRole("button", { name: "Close workspace" }));
    ui.rerender(view([message([call, { ...done(1), id: "later" }])]));
    expect(screen.queryByRole("tabpanel")).toBeNull();
  });
  it("keeps a small chat readable and supports explicit opening and a conversation switch", () => {
    const ui = render(view([message([call], { agentId: undefined })], false));
    expect(screen.queryByRole("tabpanel")).toBeNull();
    fireEvent.click(screen.getByText("Manual"));
    expect(screen.getByRole("status")).toHaveTextContent("Writing");
    ui.rerender(view([message([done(4)])], false, "another"));
    expect(screen.queryByRole("tabpanel")).toBeNull();
  });
});

function transcript(messages: ChatMessage[]) {
  const apps = conversationApps(messages);
  return (
    <ChatWorkspaceProvider shared apps={apps}>
      {apps.map((app) => (
        <ChatAppCard key={app.id} app={app} />
      ))}
      <ChatAppPanel autoOpen contained={false} agents={agent} />
    </ChatWorkspaceProvider>
  );
}

it("keeps a compact card and a single themed preview from draft to publication", async () => {
  const initialTheme = useThemeStore.getState().theme;
  useThemeStore.setState({ theme: "dark" });
  try {
    const ui = render(transcript([message([call])]));
    const trigger = screen.getByRole("button", { name: /Preview · Live preview/ });
    const region = screen.getByRole("region");
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(trigger).toHaveAttribute("aria-controls", screen.getByRole("tabpanel").id);
    expect(region.querySelector("[data-preview-skeleton]")).toBeNull();
    fireEvent.click(trigger);
    act(() =>
      useVisualStreamStore.setState({ args: { c: { title: "History", content: "# Chapter 1" } } }),
    );
    expect(region).toHaveTextContent("History");
    expect(region).toHaveTextContent("Writing");
    expect(ui.container.querySelector("iframe")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
    fireEvent.click(trigger);
    const draft = await screen.findByTitle<HTMLIFrameElement>("Live preview");
    expect(screen.getByRole("tabpanel")).toContainElement(draft);
    expect(draft).toHaveStyle({ colorScheme: "dark" });
    const source = draft.srcdoc;
    const bridge = connect(draft);
    expect(bridge.send).toHaveBeenCalledWith([
      expect.objectContaining({ tag: "h1", children: ["Chapter 1"] }),
      "\n",
    ]);
    bridge.reply(null);
    await waitFor(() => expect(ui.container.querySelector("[data-preview-skeleton]")).toBeNull());
    act(() => useThemeStore.setState({ theme: "light" }));
    expect(screen.getByTitle("Live preview")).toBe(draft);
    expect(draft.srcdoc).toBe(source);
    expect(draft).toHaveStyle({ colorScheme: "light" });
    bridge.dispose();

    ui.rerender(
      transcript([message([{ ...done(1), id: "c" }], { id: "saved", renderKey: "msg" })]),
    );
    expect(screen.getByRole("region")).toBe(region);
    expect(region.querySelector("iframe")).toBeNull();
    expect(screen.getByTitle("Live preview")).toBe(draft);
    fireEvent.click(screen.getByText("Version loaded"));
    expect(screen.queryByTitle("Live preview")).toBeNull();
    const published = screen.getByText("Published v1");
    expect(published).toHaveStyle({ colorScheme: "light" });
    act(() => useThemeStore.setState({ theme: "dark" }));
    expect(published).toHaveStyle({ colorScheme: "dark" });
    expect(within(region).getByRole("link")).toHaveAttribute(
      "href",
      expect.stringContaining("version=v1"),
    );
    fireEvent.click(trigger);
    expect(screen.queryByRole("tabpanel")).toBeNull();
  } finally {
    act(() => useThemeStore.setState({ theme: initialTheme }));
  }
});

it("switches between pinned cards and only offers editing and sharing on the current version", () => {
  const history = [message([done(1)]), message([done(2)], { id: "next" })];
  expect(latestApps(conversationApps(history)).map((x) => x.call.id)).toEqual(["page-2"]);
  details.mockReturnValue({
    data: { current_version: { id: "v2" }, archived_at: null, can_edit: true, discussion: "edit" },
  });
  render(transcript(history));
  const first = screen.getByRole("button", { name: /Preview · History · Version 1/ });
  const second = screen.getByRole("button", { name: /Preview · History · Version 2/ });
  fireEvent.click(first);
  expect(screen.getByRole("tabpanel")).toHaveTextContent("Published v1");
  expect(screen.queryByRole("button", { name: /Switch app/ })).toBeNull();
  expect(screen.queryByRole("link", { name: "Edit draft" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Share" })).toBeNull();
  fireEvent.click(second);
  expect(screen.getByRole("tabpanel")).toHaveTextContent("Published v2");
  expect(first).toHaveAttribute("aria-expanded", "false");
  expect(second).toHaveAttribute("aria-expanded", "true");
  for (const [label, target] of [
    ["Edit draft", "draft=1"],
    ["Comments", "version=v2&comments=open"],
    ["Share", "version=v2&requests=open"],
  ]) {
    const link = screen.getByRole("link", { name: label });
    expect(link.getAttribute("href")).toContain(target + "&returnTo=%2Fchat");
  }
  fireEvent.click(second);
  expect(screen.queryByRole("tabpanel")).toBeNull();
});

it("switches Apps in place, keeping the pinned version checked and each other App listed once", async () => {
  const user = userEvent.setup();
  render(
    transcript([
      message([done(1)]),
      message([done(2), done(3, "plan", "Sprint plan")], { id: "next" }),
    ]),
  );
  const first = screen.getByRole("button", { name: /Preview · History · Version 1/ });
  const plan = screen.getByRole("button", { name: /Preview · Sprint plan/ });
  await user.click(first);
  const panel = screen.getByRole("tabpanel");
  const trigger = within(panel).getByRole("button", { name: /Switch app/ });
  await user.click(trigger);
  expect(screen.getAllByRole("menuitemradio")).toHaveLength(2);
  expect(screen.getByRole("menuitemradio", { name: /History.*Version 1/ })).toBeChecked();
  expect(details.mock.calls.every(([id]) => id === "page")).toBe(true);
  await user.click(screen.getByRole("menuitemradio", { name: /Sprint plan/ }));
  expect(screen.getByRole("tabpanel")).toBe(panel);
  expect(panel).toHaveTextContent("Published v3");
  expect(first).toHaveAttribute("aria-expanded", "false");
  expect(plan).toHaveAttribute("aria-expanded", "true");
  expect(within(panel).getByRole("link", { name: "Open the app" })).toHaveAttribute(
    "href",
    expect.stringContaining("/apps/plan?version=v3"),
  );
  await waitFor(() => expect(trigger).toHaveFocus());
  await user.keyboard("{Enter}");
  expect(screen.getByRole("menuitemradio", { name: /Sprint plan/ })).toBeChecked();
  await user.click(screen.getByRole("menuitemradio", { name: /History.*Version 2/ }));
  expect(panel).toHaveTextContent("Published v2");
  await user.click(within(panel).getByRole("button", { name: "Close workspace" }));
  await waitFor(() => expect(first).toHaveFocus());
});

it("selects just one App when two messages reuse a provider call id", async () => {
  const user = userEvent.setup();
  render(
    transcript([
      message([{ ...done(1, "one", "First"), id: "call_0" }], { id: "m1" }),
      message([{ ...done(2, "two", "Second"), id: "call_0" }], { id: "m2" }),
    ]),
  );
  const first = screen.getByRole("button", { name: /Preview · First/ });
  const second = screen.getByRole("button", { name: /Preview · Second/ });
  await user.click(second);
  const panel = within(screen.getByRole("tabpanel"));
  await user.click(panel.getByRole("button", { name: /Switch app/ }));
  expect(screen.getAllByRole("menuitemradio", { checked: true })).toHaveLength(1);
  await user.click(screen.getByRole("menuitemradio", { name: /First/ }));
  expect(first).toHaveAttribute("aria-expanded", "true");
  expect(second).toHaveAttribute("aria-expanded", "false");
  expect(panel.getByRole("link", { name: "Open the app" })).toHaveAttribute(
    "href",
    expect.stringContaining("/apps/one?version=v1"),
  );
});

it("keeps focus on the title when publication removes the focused switcher", async () => {
  const user = userEvent.setup();
  const history = message([done(1)]);
  const ui = render(view([history, message([call], { id: "next" })]));
  const switcher = screen.getByRole("button", { name: /Switch app/ });
  await user.click(switcher);
  await user.click(screen.getByRole("menuitemradio", { name: /History/ }));
  await waitFor(() => expect(switcher).toHaveFocus());
  ui.rerender(view([history, message([{ ...done(2), id: "c" }], { id: "next" })]));
  expect(screen.queryByRole("button", { name: /Switch app/ })).toBeNull();
  await waitFor(() => expect(screen.getByRole("heading", { name: "History" })).toHaveFocus());
});

it("restores focus to the card when another App starts while the menu has focus", async () => {
  const user = userEvent.setup();
  const history = message([done(1), done(2, "plan", "Plan")]);
  const ui = render(transcript([history]));
  const opener = screen.getByRole("button", { name: /Preview · History/ });
  await user.click(opener);
  screen.getByRole("button", { name: /Switch app/ }).focus();
  await user.keyboard("{ArrowDown}");
  const plan = screen.getByRole("menuitemradio", { name: /Plan/ });
  await waitFor(() => expect(plan).toHaveFocus());
  ui.rerender(transcript([history, message([call], { id: "next" })]));
  await user.click(plan);
  expect(screen.getByRole("tabpanel")).toHaveTextContent("Published v2");
  await user.click(screen.getByRole("button", { name: "Close workspace" }));
  await waitFor(() => expect(opener).toHaveFocus());
});

it("keeps a reader's selection when a parallel App publishes and clears it on a chat change", async () => {
  const user = userEvent.setup();
  const ui = render(view([message([done(1), call])]));
  act(() => useVisualStreamStore.setState({ args: { c: { title: "Sprint plan" } } }));
  const switcher = () => screen.getByRole("button", { name: /Switch app/ });
  await user.click(switcher());
  expect(screen.getByRole("menuitemradio", { name: /Sprint plan.*Writing/ })).toBeChecked();
  await user.click(screen.getByRole("menuitemradio", { name: /History/ }));
  const preview = screen.getByText("Published v1");
  ui.rerender(view([message([done(1), { ...done(2, "plan", "Sprint plan"), id: "c" }])]));
  expect(screen.getByText("Published v1")).toBe(preview);
  await user.click(switcher());
  expect(screen.getByRole("menuitemradio", { name: /Sprint plan.*Version 2/ })).not.toBeChecked();
  await user.keyboard("{Escape}");
  expect(screen.getByText("Published v1")).toBe(preview);
  ui.rerender(view([message([done(3)])], false, "another"));
  expect(screen.queryByRole("tabpanel")).toBeNull();
  await user.click(screen.getByText("Manual"));
  expect(screen.getByText("Published v3")).toBeVisible();
  expect(screen.queryByRole("button", { name: /Switch app/ })).toBeNull();
});

it("offers the same switcher on a phone and returns to chat from the labelled tab bar", async () => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query === "(max-width: 767px)",
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  const user = userEvent.setup();
  render(view([message([done(1), done(2, "plan", "Sprint plan")])]));
  await user.click(screen.getByText("Manual"));
  const tabs = screen.getByRole("tablist");
  expect(tabs).toHaveAttribute("aria-orientation", "horizontal");
  expect(within(tabs).getByRole("tab", { name: "Apps" })).toHaveTextContent("Apps");
  await user.click(screen.getByRole("button", { name: /Switch app/ }));
  expect(screen.getByRole("menu")).toHaveAttribute("data-phone-actions");
  await user.click(screen.getByRole("menuitemradio", { name: /History/ }));
  expect(screen.getByText("Published v1")).toBeVisible();
  await user.click(screen.getByRole("button", { name: /^Chat.*Close workspace/ }));
  expect(screen.queryByRole("tabpanel")).toBeNull();
});

it("honors discussion access, revoked grants and pending calls listed in Files", () => {
  expect(latestApps(conversationApps([message([call])]))).toHaveLength(1);
  const page = {
    current_version: { id: "v1" },
    archived_at: null,
    can_edit: false,
    discussion: "hidden",
  };
  details.mockReturnValue({ data: page });
  const ui = render(view([message([done(1)])]));
  fireEvent.click(screen.getByText("Manual"));
  expect(screen.queryByRole("link", { name: "Comments" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Edit draft" })).toBeNull();
  details.mockReturnValue({ data: { ...page, discussion: "comment" } });
  ui.rerender(view([message([done(1)])]));
  expect(screen.getByRole("link", { name: "Comments" })).toBeVisible();
  details.mockReturnValue({ data: page, isError: true });
  ui.rerender(view([message([done(1)])]));
  expect(screen.queryByRole("link", { name: "Share" })).toBeNull();
});

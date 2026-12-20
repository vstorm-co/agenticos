import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ChatMessage, ToolCall } from "@/types";
import { useVisualStreamStore } from "@/stores/visual-stream-store";
import { ChatAppPanel } from "./chat-app-panel";
import { ChatAppCard } from "./tool-results/artifact";
import { latestApps, conversationApps } from "./chat-apps";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";

const details = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-artifacts", () => ({ useArtifactDetail: details }));
vi.mock("@/components/artifacts/artifact-thumbnail", () => ({
  ArtifactThumbnail: ({ onPreviewSettled }: { onPreviewSettled?: () => void }) =>
    onPreviewSettled ? <button onClick={onPreviewSettled}>Thumbnail loaded</button> : null,
}));
vi.mock("@/components/artifacts/artifact-frame", () => ({
  ArtifactFrame: ({
    versionId,
    onPreviewSettled,
  }: {
    versionId: string;
    onPreviewSettled?: () => void;
  }) => (
    <div>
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
const agent = new Map([["bot", { name: "Scribe", slug: "scribe", hasAvatar: false }]]);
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
function done(version: number): ToolCall {
  return {
    ...call,
    id: "done-" + version,
    status: "completed",
    result: JSON.stringify({
      kind: "artifact",
      artifact_id: "page",
      version_id: "v" + version,
      version,
      title: "History",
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
afterEach(() => {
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

it("mounts the card with the sidebar, toggles it while writing and retains the card on publication", async () => {
  const ui = render(transcript([message([call])]));
  const trigger = screen.getByRole("button", { name: /Preview · Live preview/ });
  const region = screen.getByRole("region");
  expect(region.querySelector("[data-preview-skeleton]")).toBeInTheDocument();
  expect(trigger).toHaveAttribute("aria-expanded", "true");
  expect(trigger).toHaveAttribute("aria-controls", screen.getByRole("tabpanel").id);
  fireEvent.click(trigger);
  expect(screen.queryByRole("tabpanel")).toBeNull();
  act(() =>
    useVisualStreamStore.setState({
      args: {
        c: { format: "html", title: "History", content: "<html><head><title>History</title>" },
      },
    }),
  );
  expect(region.querySelector("[data-preview-skeleton]")).toBeInTheDocument();
  act(() =>
    useVisualStreamStore.setState({ args: { c: { title: "History", content: "# Chapter 1" } } }),
  );
  const card = await screen.findByTitle<HTMLIFrameElement>("Live preview");
  const bridge = connect(card);
  expect(card.srcdoc).not.toContain("data-panel>");
  expect(bridge.send).toHaveBeenCalledWith([
    expect.objectContaining({ tag: "h1", children: ["Chapter 1"] }),
    "\n",
  ]);
  bridge.reply(null);
  await waitFor(() => expect(region.querySelector("[data-preview-skeleton]")).toBeNull());
  bridge.dispose();
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("link")).toBeNull();
  ui.rerender(transcript([message([{ ...done(1), id: "c" }])]));
  expect(screen.getByTitle("Live preview")).toBe(card);
  expect(region.querySelector("[data-preview-skeleton]")).toBeNull();
  fireEvent.click(screen.getByText("Thumbnail loaded"));
  expect(screen.queryByTitle("Live preview")).toBeNull();
  expect(screen.getByRole("region")).toBe(region);
  expect(screen.queryByRole("tabpanel")).toBeNull();
  fireEvent.click(trigger);
  expect(screen.getByRole("tabpanel")).toHaveTextContent("Published v1");
  expect(screen.getByRole("region").querySelector("a")).toHaveAttribute(
    "href",
    expect.stringContaining("version=v1"),
  );
  fireEvent.click(trigger);
  expect(screen.queryByRole("tabpanel")).toBeNull();
});

it("switches between pinned cards and only offers editing and sharing on the current version", () => {
  const history = [message([done(1)]), message([done(2)], { id: "next" })];
  expect(latestApps(conversationApps(history)).map((x) => x.id)).toEqual(["done-2"]);
  details.mockReturnValue({
    data: { current_version: { id: "v2" }, archived_at: null, can_edit: true, discussion: "edit" },
  });
  render(transcript(history));
  const first = screen.getByRole("button", { name: /Preview · History · Version 1/ });
  const second = screen.getByRole("button", { name: /Preview · History · Version 2/ });
  fireEvent.click(first);
  expect(screen.getByRole("tabpanel")).toHaveTextContent("Published v1");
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

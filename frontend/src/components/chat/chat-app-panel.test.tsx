import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ChatMessage, ToolCall } from "@/types";
import { useVisualStreamStore } from "@/stores/visual-stream-store";
import { ChatAppPanel } from "./chat-app-panel";
import { conversationApps } from "./chat-apps";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";

vi.mock("@/components/artifacts/artifact-frame", () => ({
  ArtifactFrame: ({ versionId }: { versionId: string }) => <div>Published {versionId}</div>,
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
afterEach(() => useVisualStreamStore.setState({ args: {} }));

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
  it("opens on the first visible part, draws and then hands off to the published version", async () => {
    const ui = render(view([message([call])]));
    expect(screen.getByRole("tabpanel", { name: "Apps" })).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("Scribe · Writing");
    act(() =>
      useVisualStreamStore.setState({ args: { c: '{"title":"Polska","content":"# Warszawa' } }),
    );
    const preview = await screen.findByTitle("Live preview");
    expect(preview).toHaveAttribute("sandbox", "");
    expect(preview.getAttribute("srcdoc")).toMatch(/<h1[^>]*>Warszawa<\/h1>/);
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
    expect(preview.getAttribute("srcdoc")).toContain("Kraków");
    expect(preview.getAttribute("srcdoc")).not.toMatch(/external|out\.test|refresh/);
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
    expect(preview.getAttribute("srcdoc")).toMatch(/<strong[^>]*>Gdańsk<\/strong>/);
    ui.rerender(view([message([{ ...done(3), id: "c" }], { isStreaming: false })]));
    expect(screen.getByText("Published v3")).toBeVisible();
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

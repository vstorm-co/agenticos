import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { ChatMessage, ToolCall } from "@/types";
import { ChatOverview } from "./chat-overview";
import { ChatPanelRail } from "./chat-panel-rail";
import { conversationVisuals, type ChatVisual } from "./chat-visuals";
import { ChatVisualsPanel } from "./chat-visuals-panel";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";
import { VisualWorkspace } from "./visual-workspace";

const svg = (mark: string) => `<svg viewBox="0 0 10 10"><title>${mark}</title></svg>`;
const drawing = (id: string, over: Partial<ToolCall> = {}): ToolCall =>
  ({
    id,
    name: "draw",
    status: "completed",
    args: { title: id, kind: "svg", content: svg(id) },
    ...over,
  }) as ToolCall;
const answer = (id: string, toolCalls: ToolCall[], role = "assistant") =>
  ({ id, role, content: "", timestamp: new Date(0), toolCalls }) as ChatMessage;

it("lists the finished drawings newest first, a revision in place of what it revised", () => {
  const revision = drawing("house-2", {
    name: "revise_visual",
    args: { visual_id: "house", edits: [{ find: "house", replace: "home" }] },
  });
  const messages = [
    answer("ask", [], "user"),
    answer("one", [drawing("first"), { ...drawing("search"), name: "web_search" }]),
    answer("two", [drawing("house"), revision, drawing("failed", { status: "error" })]),
    answer("three", [drawing("still", { status: "running" })]),
  ];
  const ids = conversationVisuals(messages).map((visual) => visual.id);
  expect(ids.at(-1)).toBe("first");
  expect(ids).not.toContain("house");
  expect(ids).not.toContain("failed");
  expect(ids).not.toContain("still");
  expect(ids).not.toContain("search");
});

const visuals: ChatVisual[] = ["e", "d", "c", "b", "a"].map((id) => ({
  id,
  title: `Drawing ${id}`,
  kind: id === "d" ? "mermaid" : "svg",
  content: svg(id),
}));

function Drawing({ id }: { id: string }) {
  return (
    <VisualWorkspace
      visualId={id}
      title={`Drawing ${id}`}
      content={svg(id)}
      language="svg"
      code={false}
      onCodeChange={() => {}}
      actions={null}
    >
      {id}
    </VisualWorkspace>
  );
}
function Home() {
  const { activePanel, openHome } = useRequiredChatWorkspace();
  return (
    <>
      <button onClick={openHome}>Home</button>
      <output>{activePanel}</output>
      <ChatOverview />
    </>
  );
}
function show(list: ChatVisual[]) {
  return render(
    <ChatWorkspaceProvider shared visuals={list}>
      {list.map(({ id }) => (
        <Drawing key={id} id={id} />
      ))}
      <Home />
      <ChatVisualsPanel contained={false} />
    </ChatWorkspaceProvider>,
  );
}

beforeEach(() => {
  Object.assign(HTMLElement.prototype, { showPopover: vi.fn(), hidePopover: vi.fn() });
});

it("shows the latest drawings at once, all of them in a list, and each on its own", () => {
  show(visuals);
  const latest = screen.getByRole("region", { name: "Visuals" });
  expect(within(latest).getAllByRole("listitem")).toHaveLength(4);
  fireEvent.click(within(latest).getByRole("button", { name: "All 5" }));
  const list = screen.getByRole("complementary", { name: "Visuals" });
  expect(within(list).getAllByRole("listitem")).toHaveLength(5);

  fireEvent.click(within(list).getByRole("button", { name: "Drawing a" }));
  expect(screen.queryByRole("complementary", { name: "Visuals" })).toBeNull();
  const open = screen.getByRole("region", { name: "Visual: Drawing a" });
  fireEvent.click(within(open).getByRole("button", { name: "Back" }));
  expect(screen.getByRole("complementary", { name: "Visuals" })).toBeInTheDocument();
});

it("leads from the only drawing back to the panel it was opened from", () => {
  show(visuals.slice(0, 1));
  expect(screen.queryByRole("button", { name: /^All/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Drawing e" }));
  const open = screen.getByRole("region", { name: "Visual: Drawing e" });
  fireEvent.click(within(open).getByRole("button", { name: "Back" }));
  expect(screen.getByRole("status")).toHaveTextContent("files");
});

it("opens the list, not a drawing, from the icons along the foot", async () => {
  render(
    <ChatWorkspaceProvider shared visuals={visuals}>
      <ChatPanelRail active="files" />
      <ChatVisualsPanel contained={false} />
    </ChatWorkspaceProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Visuals" }));
  const list = screen.getByRole("complementary", { name: "Visuals" });
  await act(() => new Promise((resolve) => requestAnimationFrame(() => resolve(undefined))));
  expect(list).toHaveFocus();
});

import { act, fireEvent, render, screen } from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { CHAT_PANEL_INITIAL_WIDTH, ChatPanelResize } from "./chat-panel-resize";
import { ChatWorkspaceFrame } from "./chat-workspace-frame";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";
import { MainChatContext } from "./main-chat-context";
import { useSourcesPanelStore } from "@/stores/sources-panel-store";

function panel() {
  return render(
    <ChatWorkspaceFrame>
      <button>Content</button>
    </ChatWorkspaceFrame>,
  );
}
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
it("resizes by keyboard within bounds and resets on double-click", () => {
  panel();
  const resize = screen.getByRole("separator");
  expect(resize).toHaveAttribute("aria-valuenow", "55");
  fireEvent.keyDown(resize, { key: "ArrowLeft" });
  expect(resize).toHaveAttribute("aria-valuenow", "57");
  fireEvent.keyDown(resize, { key: "ArrowRight" });
  expect(resize).toHaveAttribute("aria-valuenow", "55");
  fireEvent.keyDown(resize, { key: "Home" });
  fireEvent.keyDown(resize, { key: "ArrowRight" });
  expect(resize).toHaveAttribute("aria-valuenow", "35");
  fireEvent.keyDown(resize, { key: "End" });
  fireEvent.keyDown(resize, { key: "ArrowLeft" });
  expect(resize).toHaveAttribute("aria-valuenow", "65");
  fireEvent.keyDown(resize, { key: "Enter" });
  expect(resize).toHaveAttribute("aria-valuenow", "65");
  fireEvent(screen.getByRole("separator"), new MouseEvent("dblclick", { bubbles: true }));
  expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", "55");
});
it("goes back to half the window on double-click where the pane keeps no width of its own", () => {
  const change = vi.fn();
  render(
    <ChatPanelResize
      label="Resize"
      controls="pane"
      width={40}
      onWidthChange={change}
      getBounds={() => undefined}
    />,
  );
  fireEvent(screen.getByRole("separator"), new MouseEvent("dblclick", { bubbles: true }));
  expect(change).toHaveBeenCalledExactlyOnceWith(CHAT_PANEL_INITIAL_WIDTH);
});
it("bounds pointer resizing and removes the native blocker when the drag ends", () => {
  vi.stubGlobal("PointerEvent", MouseEvent);
  const capture = vi.fn();
  const view = panel();
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue(
    new DOMRect(0, 0, 1000, 700),
  );
  const resize = screen.getByRole("separator");
  Object.defineProperty(resize, "setPointerCapture", { value: capture });
  fireEvent.pointerMove(resize, { clientX: 0 });
  fireEvent.pointerDown(resize, { button: 2 });
  expect(capture).not.toHaveBeenCalled();
  fireEvent.pointerDown(resize, { button: 0 });
  expect(view.container.querySelector("[data-native-browser-blocked]")).toBeInTheDocument();
  fireEvent.pointerMove(resize, { clientX: 500 });
  expect(resize).toHaveAttribute("aria-valuenow", "50");
  fireEvent.pointerMove(resize, { clientX: -500 });
  expect(resize).toHaveAttribute("aria-valuenow", "65");
  vi.mocked(Element.prototype.getBoundingClientRect).mockReturnValue(new DOMRect());
  fireEvent.pointerMove(resize, { clientX: 500 });
  expect(resize).toHaveAttribute("aria-valuenow", "65");
  for (const end of ["pointerUp", "pointerCancel", "lostPointerCapture"] as const) {
    fireEvent.pointerDown(resize, { button: 0 });
    act(() => fireEvent[end](resize));
    expect(view.container.querySelector("[data-native-browser-blocked]")).toBeNull();
  }
  vi.unstubAllGlobals();
});

function Opener() {
  const workspace = useRequiredChatWorkspace();
  return (
    <>
      <button onClick={() => workspace.openPanel("files")}>Open files</button>
      <button onClick={() => workspace.openEnvironment("desktop")}>Open desktop</button>
      <button onClick={workspace.close}>Close workspace</button>
    </>
  );
}
it("slides a panel in when the workspace opens, and not when it moves between panels", () => {
  const view = render(
    <MainChatContext.Provider value>
      <ChatWorkspaceProvider shared environmentPanels={["desktop"]}>
        <Opener />
        <ChatWorkspaceFrame panel="files">files</ChatWorkspaceFrame>
        <ChatWorkspaceFrame panel="desktop" environment>
          desktop
        </ChatWorkspaceFrame>
      </ChatWorkspaceProvider>
    </MainChatContext.Provider>,
  );
  const frame = (kind: string) =>
    view.container.querySelector(`[data-workspace-panel="${kind}"]`) as HTMLElement;
  expect(view.container.querySelector(".workspace-arrive")).toBeNull();

  fireEvent.click(screen.getByText("Open files"));
  expect(frame("files")).toHaveClass("workspace-arrive");

  fireEvent.click(screen.getByText("Open desktop"));
  expect(frame("desktop")).not.toHaveClass("workspace-arrive");
  expect(view.container.querySelector(".workspace-arrive")).toBeNull();

  fireEvent.click(screen.getByText("Close workspace"));
  fireEvent.click(screen.getByText("Open desktop"));
  expect(frame("desktop")).toHaveClass("workspace-arrive");
});

it("trades places with Sources without sliding in again", () => {
  useSourcesPanelStore.setState({ isOpen: true });
  const view = render(
    <MainChatContext.Provider value>
      <ChatWorkspaceProvider shared>
        <Opener />
        <ChatWorkspaceFrame panel="files">files</ChatWorkspaceFrame>
      </ChatWorkspaceProvider>
    </MainChatContext.Provider>,
  );
  fireEvent.click(screen.getByText("Open files"));
  expect(useSourcesPanelStore.getState().isOpen).toBe(false);
  expect(view.container.querySelector('[data-workspace-panel="files"]')).toHaveClass(
    "workspace-swap",
  );
  expect(view.container.querySelector(".workspace-arrive")).toBeNull();
});

function Thread() {
  const { setThread } = useRequiredChatWorkspace();
  useEffect(() => setThread(true), [setThread]);
  return null;
}
it("stands in the thread's place in a room, and gives it back from its rail", () => {
  const view = render(
    <MainChatContext.Provider value>
      <ChatWorkspaceProvider shared room>
        <Thread />
        <Opener />
        <ChatWorkspaceFrame panel="files">files</ChatWorkspaceFrame>
      </ChatWorkspaceProvider>
    </MainChatContext.Provider>,
  );
  fireEvent.click(screen.getByText("Open files"));
  const frame = view.container.querySelector("[data-workspace-panel=files]");
  // The column is already open: only what it holds changes.
  expect(frame).toHaveClass("workspace-swap");
  const resize = screen.getByRole("separator");
  expect(resize).toHaveAttribute("aria-valuenow", "40");
  fireEvent.keyDown(resize, { key: "End" });
  fireEvent(resize, new MouseEvent("dblclick", { bubbles: true }));
  expect(resize).toHaveAttribute("aria-valuenow", "40");
  fireEvent.click(screen.getByRole("button", { name: "Back to the thread" }));
  expect(frame).not.toBeVisible();
});

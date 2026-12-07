import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MainChatContext } from "@/components/chat/main-chat-context";
import {
  ChatWorkspaceProvider,
  useRequiredChatWorkspace,
} from "@/components/chat/chat-workspace-context";
import { useSidebarStore } from "@/stores/sidebar-store";
import { ResponsiveChatShell, useResponsiveChatShell } from "./responsive-chat-shell";

let pathname = "/chat";
vi.mock("next/navigation", () => ({ usePathname: () => pathname }));
let width = 1600;
let resize = () => {};
const disconnect = vi.fn();
function State() {
  const layout = useResponsiveChatShell();
  return (
    <output>{JSON.stringify([layout?.collapseConversations, layout?.collapseNavigation])}</output>
  );
}
function Rail() {
  const layout = useResponsiveChatShell();
  return <span data-testid="rail">{String(layout?.preferNavigationRail)}</span>;
}
function Controls() {
  const workspace = useRequiredChatWorkspace();
  return (
    <>
      <button onClick={() => workspace.openEnvironment("browser")}>Browser</button>
      <button onClick={() => workspace.openEnvironment("desktop")}>Desktop</button>
      <button onClick={() => workspace.openPanel("files")}>Files</button>
      <button onClick={workspace.close}>Close</button>
    </>
  );
}
function mount(main = true) {
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(
    () => new DOMRect(0, 0, width, 800),
  );
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resize = callback;
      }
      observe() {}
      disconnect = disconnect;
    },
  );
  return render(
    <ResponsiveChatShell>
      <State />
      <Rail />
      <MainChatContext.Provider value={main}>
        <ChatWorkspaceProvider shared environmentPanels={["browser", "desktop"]}>
          <Controls />
        </ChatWorkspaceProvider>
      </MainChatContext.Provider>
    </ResponsiveChatShell>,
  );
}
function narrow(next: number) {
  act(() => {
    width = next;
    resize();
  });
}
afterEach(() => {
  width = 1600;
  pathname = "/chat";
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("gives up the conversation list before navigation and restores both without changing preferences", () => {
  const preference = useSidebarStore.getState().isCollapsed;
  mount();
  fireEvent.click(screen.getByText("Browser"));
  expect(screen.getByRole("status")).toHaveTextContent("[false,false]");
  narrow(1340);
  expect(screen.getByRole("status")).toHaveTextContent("[true,false]");
  narrow(1100);
  expect(screen.getByRole("status")).toHaveTextContent("[true,true]");
  for (const panel of ["Desktop", "Files", "Browser"]) {
    fireEvent.click(screen.getByText(panel));
    expect(screen.getByRole("status")).toHaveTextContent("[true,true]");
  }
  narrow(1600);
  expect(screen.getByRole("status")).toHaveTextContent("[false,false]");
  narrow(1100);
  fireEvent.click(screen.getByText("Close"));
  expect(screen.getByRole("status")).toHaveTextContent("[true,false]");
  expect(useSidebarStore.getState().isCollapsed).toBe(preference);
});
it("does not reserve split view space for embedded workspaces", () => {
  mount(false);
  fireEvent.click(screen.getByText("Desktop"));
  expect(screen.getByRole("status")).toHaveTextContent("[false,false]");
});
it("disconnects the observer and leaves other pages' navigation alone", () => {
  pathname = "/en/agents";
  const view = mount();
  narrow(800);
  expect(screen.getByRole("status")).toHaveTextContent("[false,false]");
  view.unmount();
  expect(disconnect).toHaveBeenCalled();
});
it("starts the chat's navigation as icons below a wide desktop, and only on the chat", () => {
  mount();
  expect(screen.getByTestId("rail")).toHaveTextContent("false");
  narrow(1439);
  expect(screen.getByTestId("rail")).toHaveTextContent("true");
  expect(screen.getByRole("status")).toHaveTextContent("[false,false]");
  narrow(1440);
  expect(screen.getByTestId("rail")).toHaveTextContent("false");
});
it("leaves other pages' navigation as it was in a laptop window", () => {
  pathname = "/en/agents";
  mount();
  narrow(1200);
  expect(screen.getByTestId("rail")).toHaveTextContent("false");
});

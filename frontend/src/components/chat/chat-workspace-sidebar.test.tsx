import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";
import { useBrowserPanelStore } from "@/stores/browser-panel-store";
import { useSidebarStore } from "@/stores/sidebar-store";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";
import { ChatWorkspaceFrame } from "./chat-workspace-frame";

function Controls() {
  const workspace = useRequiredChatWorkspace();
  return (
    <>
      <button onClick={() => workspace.openEnvironment("browser")}>Open Browser</button>
      <button onClick={() => workspace.openEnvironment("desktop")}>Open Desktop</button>
      <button onClick={() => workspace.openPanel("files")}>Open Files</button>
      <button onClick={workspace.close}>Close panel</button>
      {(["browser", "desktop", "files"] as const).map((kind) => (
        <ChatWorkspaceFrame key={kind} panel={kind} environment={kind !== "files"}>
          <span>{kind}</span>
        </ChatWorkspaceFrame>
      ))}
    </>
  );
}

beforeEach(() => {
  useBrowserPanelStore.setState({ openCallId: null });
});

it("shares width, resize choice and containment across Browser, Desktop and Files", async () => {
  const navigation = useSidebarStore.getState().isCollapsed;
  render(
    <ChatWorkspaceProvider shared environmentPanels={["browser", "desktop"]}>
      <Controls />
    </ChatWorkspaceProvider>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Open Browser" }));
  const browser = screen.getByRole("complementary", { name: "Browser" });
  expect(browser).toHaveStyle({ "--browser-panel-width": "55%" });
  fireEvent.keyDown(screen.getByRole("separator"), { key: "ArrowLeft" });
  for (const name of ["Desktop", "Files", "Browser"]) {
    await userEvent.click(screen.getByRole("button", { name: `Open ${name}` }));
    const panel = screen.getByRole("complementary", { name });
    expect(panel).toHaveStyle({ "--browser-panel-width": "57%" });
    expect(panel).toHaveClass("fixed", "md:absolute", "@min-[880px]/browser-layout:relative");
    expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", "57");
    expect(screen.queryByRole("button", { name: "Expand workspace" })).toBeNull();
  }
  await userEvent.click(screen.getByRole("button", { name: "Close panel" }));
  await userEvent.click(screen.getByRole("button", { name: "Open Files" }));
  expect(screen.getByRole("complementary", { name: "Files" })).toHaveStyle({
    "--browser-panel-width": "57%",
  });
  expect(useSidebarStore.getState().isCollapsed).toBe(navigation);
});

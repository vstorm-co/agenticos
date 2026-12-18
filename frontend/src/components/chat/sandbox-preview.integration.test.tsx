import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { it, expect, vi, afterEach } from "vitest";
import { PublicConfigProvider } from "@/components/public-config/public-config-provider";
import { DEFAULT_PUBLIC_CONFIG } from "@/lib/public-config";
import { ApiError, apiClient } from "@/lib/api-client";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";
import { ChatWorkspaceFrame } from "./chat-workspace-frame";
import { SandboxPreviewProvider } from "./sandbox-preview-context";
import { SandboxPreviewPanel } from "./sandbox-preview-panel";
import { TurnProducedOutputs } from "./turn-produced-outputs";

const app = { id: "aa-bb", title: "Demo", state: "ready", port: 5173, path: "/", reason: null };
const old = { ...app, id: "cc", title: "Old", state: "expired", reason: "Time limit" };
const root = "/conversations/chat/sandbox-previews";
const entry = root + "/aa-bb/entry";
const url = "https://aabb.preview.example.net/__agenticos/enter?token=";
const button = (name: string) => screen.getByRole("button", { name });
// The card offers Open once the list has the preview, as the person may open only that.
const listed = () => screen.findByRole("button", { name: "Open" });
function Files() {
  const workspace = useRequiredChatWorkspace();
  return (
    <>
      <button onClick={() => workspace.openPanel("files")}>Show files</button>
      <ChatWorkspaceFrame panel="files">Files</ChatWorkspaceFrame>
    </>
  );
}
function setup(items = [old, app], card = true, enabled = true) {
  const client = new QueryClient();
  let n = 0;
  const get = vi
    .spyOn(apiClient, "get")
    .mockImplementation(async (path) =>
      path === entry ? { url: url + ++n } : { items, total: items.length },
    );
  function tree(conversationId = "chat", show = card) {
    return (
      <QueryClientProvider client={client}>
        <PublicConfigProvider
          config={{
            ...DEFAULT_PUBLIC_CONFIG,
            previewBaseUrl: enabled ? "https://preview.example.net" : undefined,
          }}
        >
          <ChatWorkspaceProvider conversationId={conversationId} shared>
            <SandboxPreviewProvider conversationId={conversationId}>
              <Files />
              {show && (
                <TurnProducedOutputs
                  calls={[JSON.stringify({ sandbox_preview: app }), "unsupported", "{}"].map(
                    (result, i) => ({
                      name: "open_preview",
                      id: String(i),
                      args: {},
                      result,
                      status: "completed",
                    }),
                  )}
                />
              )}
              <SandboxPreviewPanel contained={false} />
            </SandboxPreviewProvider>
          </ChatWorkspaceProvider>
        </PublicConfigProvider>
      </QueryClientProvider>
    );
  }
  return { ...render(tree()), tree, get };
}
afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

it("opens the card selection, preserves the frame across keyboard tab switches and mints fresh entries", async () => {
  const { get, rerender, tree } = setup();
  fireEvent.click(await listed());
  const frame = await screen.findByTitle("Demo");
  expect(frame).toHaveAttribute("src", url + "1");
  expect(frame).toHaveAttribute(
    "sandbox",
    "allow-scripts allow-same-origin allow-forms allow-modals",
  );
  expect(frame).toHaveAttribute("referrerpolicy", "no-referrer");
  expect(get).toHaveBeenCalledWith(entry, { cache: "no-store" });
  fireEvent.keyDown(screen.getByRole("tab", { name: "Preview" }), { key: "End" });
  expect(frame).not.toBeVisible();
  fireEvent.keyDown(screen.getByRole("tab", { name: "Files" }), { key: "Home" });
  expect(screen.getByTitle("Demo")).toBe(frame);
  expect(frame).toBeVisible();
  fireEvent.click(button("Refresh"));
  await waitFor(() => expect(screen.getByTitle("Demo")).toHaveAttribute("src", url + "2"));
  const tab = { location: { replace: vi.fn() }, close: vi.fn(), opener: window };
  const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
  fireEvent.click(button("Open in new tab"));
  await waitFor(() => expect(tab.location.replace).toHaveBeenCalledWith(url + "3"));
  expect(tab.opener).toBeNull();
  get.mockRejectedValueOnce(new ApiError(404, "gone"));
  fireEvent.click(button("Open in new tab"));
  await waitFor(() => expect(tab.close).toHaveBeenCalled());
  expect(screen.getByRole("alert")).toHaveTextContent("unavailable");
  tab.close.mockClear();
  get.mockRejectedValueOnce(new ApiError(409, "This preview was closed."));
  fireEvent.click(button("Open in new tab"));
  await waitFor(() => expect(tab.close).toHaveBeenCalled());
  expect(screen.getByRole("alert")).toHaveTextContent("unavailable");
  open.mockReturnValue(null);
  fireEvent.click(button("Open in new tab"));
  expect(screen.getByRole("alert")).toHaveTextContent("failed");
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "cc" } });
  expect(screen.getByText("Time limit")).toBeVisible();
  expect(screen.getByText(/Ask the agent/)).toBeVisible();
  rerender(tree("another", false));
  expect(screen.queryByText("Time limit")).toBeNull();
});

it("discovers without a card and confirms closing, including a failed attempt", async () => {
  const items = [app];
  const { get } = setup(items, false);
  fireEvent.click(button("Show files"));
  fireEvent.click(await screen.findByRole("tab", { name: "Preview" }));
  await screen.findByTitle("Demo");
  const remove = vi
    .spyOn(apiClient, "delete")
    .mockRejectedValueOnce(new Error())
    .mockResolvedValue(undefined);
  fireEvent.click(button("Close preview"));
  expect(remove).not.toHaveBeenCalled();
  const dialog = within(screen.getByRole("dialog"));
  fireEvent.click(dialog.getByText("Close preview"));
  await dialog.findByRole("alert");
  items[0] = { ...app, state: "closed" };
  fireEvent.click(dialog.getByText("Close preview"));
  await screen.findByText("Closed");
  expect(remove).toHaveBeenCalledWith(root + "/aa-bb");
  expect(get).toHaveBeenCalledWith(root, { signal: expect.any(AbortSignal) });
  expect(screen.queryByTitle("Demo")).toBeNull();
});
it("does nothing without the setting", () => {
  const { get } = setup([], true, false);
  fireEvent.click(button("Show files"));
  expect(get).not.toHaveBeenCalled();
  expect(screen.queryByText("Open")).toBeNull();
  expect(screen.queryByRole("tab", { name: "Preview" })).toBeNull();
});
it("refetches on card arrival and handles missing previews, refused lists and invalid entry origins", async () => {
  const { get, tree, rerender } = setup([app], false);
  await waitFor(() => expect(get).toHaveBeenCalled());
  get.mockClear();
  rerender(tree("chat", true));
  expect(get).toHaveBeenCalled();
  fireEvent.click(await listed());
  await screen.findByTitle("Demo");
  get.mockImplementation(async () => ({ items: [old], total: 1 }));
  fireEvent.click(button("Refresh"));
  expect(await screen.findByRole("alert")).toHaveTextContent("unavailable");
  get.mockRejectedValueOnce(new Error("404"));
  fireEvent.click(button("Refresh"));
  await waitFor(() => expect(screen.queryByRole("combobox")).toBeNull());
  get.mockImplementation(async (path) =>
    path === entry ? { url: "https://console.example.net" } : { items: [app], total: 1 },
  );
  fireEvent.click(button("Refresh"));
  await waitFor(() => expect(get).toHaveBeenCalledWith(entry, { cache: "no-store" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("unavailable");
  expect(screen.queryByTitle("Demo")).toBeNull();
});
it("offers no Open on a card whose preview the list does not return", async () => {
  const { get } = setup([old]);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(await screen.findByText("Demo")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Open" })).toBeNull();
});
it("polls starting previews every five seconds only while shown", async () => {
  vi.useFakeTimers();
  const items = [{ ...app, state: "starting" }];
  const { get } = setup(items);
  const tick = async (ms: number) => {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
  };
  await tick(10);
  fireEvent.click(button("Open"));
  await tick(10);
  expect(screen.getByRole("status")).toHaveTextContent("Starting");
  get.mockClear();
  await tick(4900);
  expect(get).not.toHaveBeenCalled();
  await tick(110);
  expect(get).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("tab", { name: "Files" }));
  await tick(6000);
  expect(get).toHaveBeenCalledTimes(1);
});

it("removes a revoked preview after a refused close", async () => {
  const { get } = setup([app]);
  fireEvent.click(await listed());
  await screen.findByTitle("Demo");
  vi.spyOn(apiClient, "delete").mockRejectedValue(new ApiError(404, "gone"));
  get.mockRejectedValue(new ApiError(404, "gone"));
  fireEvent.click(button("Close preview"));
  fireEvent.click(within(screen.getByRole("dialog")).getByText("Close preview"));
  await waitFor(() => expect(screen.queryByTitle("Demo")).toBeNull());
  expect(screen.getByRole("alert")).toHaveTextContent("unavailable");
});

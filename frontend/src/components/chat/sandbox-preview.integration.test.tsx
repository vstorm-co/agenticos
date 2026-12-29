import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { it, expect, vi, afterEach } from "vitest";
import { PublicConfigProvider } from "@/components/public-config/public-config-provider";
import { DEFAULT_PUBLIC_CONFIG } from "@/lib/public-config";
import { ApiError, apiClient } from "@/lib/api-client";
import type { ReactNode } from "react";
import { ChatInput } from "./chat-input";
import { ComposerDraftContext, useComposerDraftSlot } from "./composer-draft-context";
import { messageOf } from "./composer-editor";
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
// A chat's message box with its draft slot, as ChatUI wires it.
function Composed({ onSend, children }: { onSend: () => void; children: ReactNode }) {
  const [compose, composerDraft] = useComposerDraftSlot();
  return (
    <ComposerDraftContext value={compose}>
      {children}
      <ChatInput onSend={onSend} composerDraft={composerDraft} />
    </ComposerDraftContext>
  );
}
type Item = Omit<typeof app, "reason"> & { reason: string | null; expires_at?: string };
function setup(items: Item[] = [old, app], card = true, enabled = true, failures: Error[] = []) {
  const client = new QueryClient();
  let n = 0;
  const get = vi
    .spyOn(apiClient, "get")
    .mockImplementation(async (path) =>
      path === entry ? { url: url + ++n } : { items, total: items.length },
    );
  for (const error of failures) get.mockRejectedValueOnce(error);
  function tree(conversationId: string | null = "chat", show = card, onSend?: () => void) {
    const body = (
      <>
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
      </>
    );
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
              <div className="chat-surface">
                {onSend ? <Composed onSend={onSend}>{body}</Composed> : body}
              </div>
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
  get.mockRejectedValueOnce(new ApiError(502, "gateway"));
  fireEvent.click(button("Open in new tab"));
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("failed"));
  open.mockReturnValue(null);
  fireEvent.click(button("Open in new tab"));
  expect(screen.getByRole("alert")).toHaveTextContent("failed");
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "cc" } });
  expect(screen.getByText("Time limit")).toBeVisible();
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
  // A gateway failure is worth another try, not a restart of the app.
  get.mockImplementation(async (path) => {
    if (path === entry) throw new ApiError(502, "gateway");
    return { items: [app], total: 1 };
  });
  fireEvent.click(button("Refresh"));
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("failed"));
  expect(screen.queryByTitle("Demo")).toBeNull();
});
it("offers no Open on a card whose preview the list does not return", async () => {
  const { get } = setup([old]);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(await screen.findByText("Demo")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Open" })).toBeNull();
});
const tick = async (ms: number) => {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
};

it("polls starting previews every five seconds only while shown", async () => {
  vi.useFakeTimers();
  const items = [{ ...app, state: "starting" }];
  const { get } = setup(items);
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

it.each(["expired", "stopped"])(
  "keeps a ready iframe until the server reports %s",
  async (state) => {
    vi.useFakeTimers();
    const expires_at = new Date(
      Date.now() + (state === "expired" ? 45000 : 3_000_000_000),
    ).toISOString();
    const ready = { ...app, expires_at };
    const { get } = setup([ready]);
    await tick(10);
    fireEvent.click(button("Open"));
    await tick(10);
    const frame = screen.getByTitle("Demo");
    get.mockClear();
    await tick(29900);
    expect(get).not.toHaveBeenCalled();
    await tick(110);
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith(root, { signal: expect.any(AbortSignal) });
    expect(screen.getByTitle("Demo")).toBe(frame);
    expect(frame).toHaveAttribute("src", url + "1");
    const reason = state === "expired" ? "Lifetime reached" : "Server exited";
    get.mockResolvedValue({ items: [{ ...ready, state, reason }], total: 1 });
    await tick(state === "expired" ? 15000 : 30000);
    expect(get).toHaveBeenCalledTimes(2);
    expect(screen.queryByTitle("Demo")).toBeNull();
    expect(screen.getByText(reason)).toBeVisible();
    await tick(60000);
    expect(get).toHaveBeenCalledTimes(2);
  },
);

it("keeps polling a server that stopped listening and shows it again once it answers", async () => {
  vi.useFakeTimers();
  const ready = { ...app, expires_at: new Date(Date.now() + 3_000_000_000).toISOString() };
  const { get } = setup([ready]);
  await tick(10);
  fireEvent.click(button("Open"));
  await tick(10);
  expect(screen.getByTitle("Demo")).toBeVisible();
  let listed: Item = { ...ready, state: "error", reason: "The server stopped listening." };
  get.mockImplementation(async (path) =>
    path === entry ? { url: url + "2" } : { items: [listed], total: 1 },
  );
  await tick(30000);
  expect(screen.queryByTitle("Demo")).toBeNull();
  expect(screen.getByText("The server stopped listening.")).toBeVisible();
  get.mockClear();
  await tick(15000);
  expect(get).toHaveBeenCalledTimes(1);
  listed = ready;
  await tick(15000);
  expect(screen.getByTitle("Demo")).toHaveAttribute("src", url + "2");
});

it("cancels the ready poll and expiry timer when the panel is hidden", async () => {
  vi.useFakeTimers();
  const { get } = setup([{ ...app, expires_at: new Date(Date.now() + 45000).toISOString() }]);
  await tick(10);
  fireEvent.click(button("Open"));
  await tick(10);
  fireEvent.click(screen.getByRole("tab", { name: "Files" }));
  get.mockClear();
  await tick(60000);
  expect(get).not.toHaveBeenCalled();
});

it("recovers from a transient 502 on discovery without another card", async () => {
  vi.useFakeTimers();
  const { get } = setup([app], true, true, [new ApiError(502, "gateway")]);
  await tick(900);
  expect(screen.queryByText("Open")).toBeNull();
  await tick(150);
  expect(get).toHaveBeenCalledTimes(2);
  expect(button("Open")).toBeVisible();
});

it("offers manual recovery after bounded retries and gates Open on a successful list", async () => {
  vi.useFakeTimers();
  const { get } = setup([app], true, true, [
    new ApiError(502, "gateway"),
    new TypeError("offline"),
  ]);
  await tick(5000);
  expect(get).toHaveBeenCalledTimes(2);
  expect(screen.queryByText("Open")).toBeNull();
  get.mockRejectedValueOnce(new ApiError(403, "denied"));
  fireEvent.click(button("Retry"));
  await tick(5000);
  expect(get).toHaveBeenCalledTimes(3);
  expect(screen.queryByText("Open")).toBeNull();
  fireEvent.click(button("Retry"));
  await tick(10);
  expect(button("Open")).toBeVisible();
  expect(screen.queryByText("Retry")).toBeNull();
});

it("shows the full output and appends a restart request to this chat without sending it", async () => {
  const reason = "Build failed\n  src/main.ts:12\n" + "x".repeat(3000);
  const { tree, rerender } = setup([{ ...app, state: "error", reason }]);
  const send = vi.fn();
  rerender(tree("chat", true, send));
  fireEvent.click(await listed());
  const panel = screen.getByRole("tabpanel");
  expect(panel.querySelector("pre")?.textContent).toBe(reason);
  const editor = screen.getByRole("textbox");
  editor.append("Keep this");
  fireEvent.input(editor);
  fireEvent.click(within(panel).getByRole("button", { name: /Ask the agent/ }));
  await waitFor(() => expect(editor).toHaveFocus());
  expect(messageOf(editor)).toBe(
    "Keep this\nPreview “Demo” on port 5173 (Error). Please restart the dev server and open the preview again.\n" +
      reason,
  );
  expect(panel).not.toBeVisible();
  expect(send).not.toHaveBeenCalled();
});

it("offers the same draft from a stopped card and leaves other chats alone", async () => {
  const send = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatInput onSend={send} />
    </QueryClientProvider>,
  );
  const other = screen.getByRole("textbox");
  const { tree, rerender, container } = setup([{ ...app, state: "stopped" }]);
  await listed();
  // A chat with no message box of its own has nowhere to write the request.
  expect(screen.queryByRole("button", { name: /Ask the agent/ })).toBeNull();
  rerender(tree("chat", true, send));
  fireEvent.click(await screen.findByRole("button", { name: /Ask the agent/ }));
  const editor = within(container).getByRole("textbox");
  await waitFor(() => expect(editor).toHaveFocus());
  expect(messageOf(editor)).toBe(
    "Preview “Demo” on port 5173 (Stopped). Please restart the dev server and open the preview again.",
  );
  expect(within(container).getByRole("button", { name: "Send message" })).toBeEnabled();
  expect(messageOf(other)).toBe("");
  expect(send).not.toHaveBeenCalled();
});

it("drops discovery and the selected app when returning to a new conversation", async () => {
  const { get, tree, rerender } = setup([app]);
  fireEvent.click(await listed());
  await screen.findByTitle("Demo");
  get.mockClear();
  rerender(tree(null));
  expect(screen.queryByTitle("Demo")).toBeNull();
  expect(screen.queryByText("Open")).toBeNull();
  expect(get).not.toHaveBeenCalled();
});

it.each(["success", "failure"])(
  "ignores an entry %s after the ready app stops",
  async (outcome) => {
    vi.useFakeTimers();
    const { get } = setup([app]);
    await tick(10);
    const pending = Promise.withResolvers<{ url: string }>();
    get.mockImplementation(async (path) =>
      path === entry ? pending.promise : { items: [app], total: 1 },
    );
    fireEvent.click(button("Open"));
    await tick(10);
    expect(get).toHaveBeenCalledWith(entry, { cache: "no-store" });
    get.mockResolvedValue({
      items: [{ ...app, state: "stopped", reason: "Server exited" }],
      total: 1,
    });
    await tick(30000);
    expect(screen.getByText("Server exited")).toBeVisible();
    if (outcome === "success") pending.resolve({ url: url + "1" });
    else pending.reject(new ApiError(409, "gone"));
    await tick(10);
    expect(screen.queryByTitle("Demo")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  },
);

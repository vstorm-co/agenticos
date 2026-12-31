import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { conversationApps } from "./chat-apps";
import { TurnFileLink, TurnFileLinks } from "./turn-file-links";
import { TurnFiles } from "./turn-files";
import { TurnProducedOutputs } from "./turn-produced-outputs";
import { WorkspaceFiles } from "./workspace-files";
import { useConversationWorkspace } from "@/hooks/use-conversation-workspace";
import { ChatWorkspaceProvider, useRequiredChatWorkspace } from "./chat-workspace-context";
import { useFilePreviewStore } from "@/stores/file-preview-store";
import { useBrowserPanelStore } from "@/stores/browser-panel-store";

import { useSourcesPanelStore } from "@/stores/sources-panel-store";
import { useWorkOnStore } from "@/stores/work-on-store";
const localInvoke = vi.hoisted(() => vi.fn());
vi.mock("@/lib/desktop/shell", async (original) => ({
  ...(await original<typeof import("@/lib/desktop/shell")>()),
  invokeShell: localInvoke,
}));
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { useAuthStore } from "@/stores/auth-store";
import {
  readConversationWorkspaceOrigins,
  type ConversationWorkspaceOrigin,
} from "@/lib/conversation-workspace-api";
vi.mock("@/lib/conversation-workspace-api", async (original) => ({
  ...(await original<typeof import("@/lib/conversation-workspace-api")>()),
  readConversationWorkspaceOrigins: vi.fn(),
}));

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn(), raw: vi.fn() },
}));

vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => false }) }));

vi.mock("@/components/chat/markdown-content", () => ({
  MarkdownContent: ({ content }: { content: string }) => (
    <div data-testid="rendered">{content}</div>
  ),
}));

function FilesWithSummary(props: React.ComponentProps<typeof WorkspaceFiles>) {
  const { workspace } = useConversationWorkspace(props.conversationId);
  return <WorkspaceFiles {...props} defaultItems={workspace?.items} />;
}

function draw(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ChatWorkspaceProvider shared>{node}</ChatWorkspaceProvider>
    </QueryClientProvider>,
  );
}

/** The panel is closed by default; every test about its contents opens it. */
/** The tree, which keeps the folders: the panel opens on its tiles. */
async function asList() {
  await userEvent.click(await screen.findByRole("button", { name: "Show as a list" }));
}

async function openPanel() {
  await userEvent.click(await screen.findByRole("button", { name: /^Show the files/ }));
  await waitFor(() => expect(screen.getByRole("complementary", { name: "Files" })).toBeVisible());
}

function workspace(overrides: Record<string, unknown> = {}) {
  return {
    scope: "conversation",
    unreadable_reason: null,
    truncated: false,
    backend: "state",
    owner_label: "This conversation",
    items: [
      { path: "/report.csv", size: 2048, is_dir: false, modified_at: "2026-08-16T11:58:00Z" },
      { path: "/out", size: null, is_dir: true, modified_at: null },
    ],
    total: 2,
    bytes_total: 2048,
    ...overrides,
  };
}

beforeEach(() => {
  useSourcesPanelStore.getState().close();
  useFilePreviewStore.setState({ openId: null, available: [] });
  useBrowserPanelStore.setState({ openCallId: null });
  vi.clearAllMocks();
  useAuthStore.setState({ sessionOwnerId: "files-reader" });
  vi.mocked(readConversationWorkspaceOrigins).mockResolvedValue({
    default_origin: null,
    default_workspace_id: null,
    items: [],
    truncated: false,
  });
  vi.mocked(apiClient.get).mockResolvedValue(workspace());
});

/**
 * The panel beside the transcript.
 * Main-chat callers can disable it until their first message; embedded callers retain access.
 *
 * Two properties carry it. It is always reachable - one icon among the composer's controls,
 * because hiding it until a workspace row exists made it unreachable for the whole
 * of a parked turn and for every upload that arrived before the agent did anything.
 * And it says whose files these are, because under `agent` scope one workspace is
 * shared and finding a file you did not create reads as a leak until something on
 * screen explains it.
 *
 * It lists both directions: what the agent wrote, and what people attached. Those
 * are not the same thing - an agent with no workspace can be shown an attachment and
 * cannot open it - so they are separate groups, and an attachment the agent already
 * has a copy of is one file rather than two.
 */
describe("the workspace panel", () => {
  it("docks in the shared workspace profile and hides its view on close", async () => {
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        revision={0}
        attachments={[]}
      />,
    );
    await openPanel();
    expect(screen.getByRole("complementary", { name: "Files" })).toHaveStyle({
      "--browser-panel-width": "55%",
    });
    const panel = screen.getByRole("complementary", { name: "Files" });
    expect(panel).toHaveClass("md:absolute");
    await userEvent.click(screen.getByRole("button", { name: "Close workspace" }));
    expect(panel).not.toBeVisible();
  });

  it("keeps an embedded overlay from folding the main conversation list", async () => {
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        revision={0}
        attachments={[]}
        overlay
      />,
    );
    await openPanel();
    const panel = screen.getByRole("complementary", { name: "Files" });
    expect(panel).toHaveClass("absolute");
    expect(panel).not.toHaveClass("fixed");
    expect(within(panel).queryByRole("separator")).toBeNull();
    expect(within(panel).queryByRole("button", { name: "Expand workspace" })).toBeNull();
  });

  it("does not open or fetch files before the first message", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const view = render(
      <QueryClientProvider client={client}>
        <ChatWorkspaceProvider shared>
          <WorkspaceFiles
            buttonSlot={document.body}
            conversationId="c1"
            attachments={[]}
            revision={0}
            beforeFirstMessage
          />
        </ChatWorkspaceProvider>
      </QueryClientProvider>,
    );
    const button = screen.getByRole("button", { name: /^Show the files/ });
    expect(button).toBeDisabled();
    await userEvent.click(button);
    expect(screen.queryByRole("complementary", { name: "Files" })).not.toBeInTheDocument();
    expect(apiClient.get).not.toHaveBeenCalled();
    view.rerender(
      <QueryClientProvider client={client}>
        <ChatWorkspaceProvider shared>
          <WorkspaceFiles
            buttonSlot={document.body}
            conversationId="c1"
            attachments={[]}
            revision={0}
            beforeFirstMessage={false}
          />
        </ChatWorkspaceProvider>
      </QueryClientProvider>,
    );
    expect(button).toBeEnabled();
    await openPanel();
    expect(await screen.findByText("report.csv")).toBeVisible();
  });

  it("draws its button only once the composer has a place for it", () => {
    draw(<WorkspaceFiles buttonSlot={null} conversationId="c1" revision={0} attachments={[]} />);

    expect(screen.queryByRole("button", { name: /^Show the files/ })).toBeNull();
  });

  it("lists what the agent is keeping as compact rows, with what each file weighs", async () => {
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();

    // The name, not the path: a 288-pixel column of monospace paths is unreadable,
    // and the whole path is on the tile's title and in the viewer it opens.
    await waitFor(() => expect(screen.getByText("report.csv")).toBeVisible());
    // Type and size on one line, which is what the shared card shows wherever a file
    // is shown without being opened, and after them when it was written.
    expect(screen.getByText(/^CSV · 2\.0 KB · /)).toBeVisible();
  });

  it("keeps excerpts out of the narrow listing while retaining the file action", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(
      workspace({
        items: [
          {
            path: "/report.csv",
            size: 2048,
            is_dir: false,
            modified_at: null,
            preview: "month,total",
            thumbnail: null,
          },
        ],
        total: 1,
      }),
    );
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    await asList();

    await waitFor(() => expect(screen.getByRole("button", { name: /report.csv/ })).toBeVisible());
    expect(screen.queryByText("month,total")).toBeNull();
  });

  it("opens on tiles that peek at each file, with the folders as chips", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(
      workspace({
        items: [
          {
            path: "/out",
            size: null,
            is_dir: true,
            modified_at: null,
            preview: null,
            thumbnail: null,
          },
          {
            path: "/out/report.csv",
            size: 2048,
            is_dir: false,
            modified_at: null,
            preview: "month,total",
            thumbnail: null,
          },
          {
            path: "/notes/plan.md",
            size: 12,
            is_dir: false,
            modified_at: null,
            preview: null,
            thumbnail: null,
          },
        ],
        total: 3,
      }),
    );
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();

    const tiles = await waitFor(() => {
      const found = document.querySelector("[data-workspace-tiles]");
      expect(found).not.toBeNull();
      return found as HTMLElement;
    });
    expect(within(tiles).getByText("month,total")).toBeInTheDocument();
    // The folder is a chip to narrow by, never a tile of its own.
    expect(within(tiles).getAllByRole("listitem")).toHaveLength(2);
    await userEvent.click(within(tiles).getByRole("button", { name: "notes" }));
    expect(within(tiles).queryByText("report.csv")).toBeNull();
    expect(within(tiles).getByText("plan.md")).toBeVisible();
    await userEvent.click(within(tiles).getByRole("button", { name: "All" }));
    expect(within(tiles).getByText("report.csv")).toBeVisible();
  });

  it("peeks at a picture by its thumbnail and at markdown by its first lines", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(
      workspace({
        items: [
          {
            path: "/chart.png",
            size: 900,
            is_dir: false,
            modified_at: null,
            preview: null,
            thumbnail: "data:image/png;base64,AAAA",
          },
          {
            path: "/plan.md",
            size: 12,
            is_dir: false,
            modified_at: null,
            preview: "# Launch plan",
            thumbnail: null,
          },
          { path: "/LICENSE", size: null, is_dir: false, modified_at: null },
        ],
        total: 3,
      }),
    );
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();

    const tiles = await waitFor(() => {
      const found = document.querySelector("[data-workspace-tiles]");
      expect(found).not.toBeNull();
      return found as HTMLElement;
    });
    expect(tiles.querySelector('img[src^="data:image/png"]')).not.toBeNull();
    expect(within(tiles).getByText(/Launch plan/)).toBeInTheDocument();

    // Listed, a file with no suffix is named by its kind and shows no weight it lacks.
    await asList();
    const row = await screen.findByRole("treeitem", { name: /LICENSE/ });
    expect(row).not.toHaveTextContent("B");
  });

  it("says whose files these are", async () => {
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();

    await waitFor(() => expect(screen.getByText(/This conversation/)).toBeVisible());
  });

  it("lists the chat's App even when only reserved resources use quota", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(
      workspace({
        items: [{ path: "/workspace", is_dir: true, size: 0, modified_at: null }],
        total: 1,
        bytes_total: 1381139,
      }),
    );
    const apps = conversationApps([
      {
        id: "m",
        role: "assistant",
        content: "",
        timestamp: new Date(),
        toolCalls: [
          {
            id: "p",
            name: "publish_artifact",
            args: {},
            status: "completed",
            result: JSON.stringify({
              kind: "artifact",
              artifact_id: "id",
              version_id: "v",
              version: 1,
              title: "Historia Polski",
            }),
          },
        ],
      },
    ]);
    function CurrentApp() {
      const host = useRequiredChatWorkspace();
      return host.activePanel === "apps" ? <div>{host.selectedApp?.call.id}</div> : null;
    }
    const client = new QueryClient();
    render(
      <QueryClientProvider client={client}>
        <ChatWorkspaceProvider shared apps={apps}>
          <WorkspaceFiles
            buttonSlot={document.body}
            conversationId="c1"
            attachments={[]}
            revision={0}
          />
          <CurrentApp />
        </ChatWorkspaceProvider>
      </QueryClientProvider>,
    );
    await openPanel();
    expect(await screen.findByText("This conversation")).toBeVisible();
    expect(screen.queryByText(/stored/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Show as a list" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Historia Polski/ }));
    expect(screen.getByText("p")).toBeVisible();
  });

  it("reports only the bytes of listed files, excluding the internal part of the quota", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(workspace({ bytes_total: 1381139 }));
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();

    await waitFor(() => expect(screen.getByText(/2\.0 KB stored/)).toBeVisible());
  });

  it("is still reachable for an agent that keeps no files, and says so inside", async () => {
    // It used to be absent, on the grounds that a box saying "nothing yet" beside
    // every chat is furniture. But the strip is one icon, and hiding it meant the
    // panel could not be opened at the two moments somebody wants it: a turn that
    // writes a file and then parks for approval has flushed no row, and an upload
    // arrives before the agent has done anything at all. Both looked like an agent
    // with no workspace, and a page reload was the only way back.
    //
    // "No workspace" and "empty workspace" are two answers now, because a wait that
    // will never end is not the same as one that will.
    vi.mocked(apiClient.get).mockResolvedValue(
      workspace({ backend: "none", items: [], total: 0, bytes_total: 0 }),
    );

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();

    expect(screen.getByText(/keeps no files/)).toBeVisible();
    expect(screen.queryByText(/Nothing yet/)).toBeNull();
  });

  it("draws the button while the listing is still in flight, and never takes it away", async () => {
    // The old behaviour waited for the answer, to stop the button flickering: it
    // used to appear as the id arrived, vanish when the listing said there was no
    // workspace yet - there is no row until a turn flushes one - and come back when
    // the turn ended.
    //
    // Waiting solved the flicker by making the panel unreachable for the length of
    // the round trip and for the whole of a parked turn. The flicker is solved at
    // the source instead: the button's shape never depends on the listing, only the
    // count does, and a count appears when there is something to count.
    let answer: (value: unknown) => void = () => {};
    vi.mocked(apiClient.get).mockImplementation(() => new Promise((resolve) => (answer = resolve)));

    draw(
      <FilesWithSummary
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );

    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    expect(screen.getByRole("button", { name: /^Show the files/ })).toBeVisible();

    answer(workspace());
    expect(await screen.findByRole("button", { name: /Show the files \(1\)/ })).toBeVisible();
  });

  it("is there before a conversation exists, saying what will land in it", async () => {
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId={null}
        attachments={[]}
        revision={0}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Show the files" }));
    expect(
      screen.getByText(
        "Files you attach and files the agent writes appear here once the conversation starts.",
      ),
    ).toBeInTheDocument();
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("lies over a narrow window's conversation instead of taking a column from it", async () => {
    // A column of its own squeezed the Architect's composer until its buttons
    // fell out of the box.
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId={null}
        attachments={[]}
        revision={0}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Show the files" }));
    expect(screen.getByRole("complementary", { name: "Files" })).toHaveClass("fixed");
  });

  it("does not list a directory as a file", async () => {
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    await asList();

    await waitFor(() => expect(screen.getByText("report.csv")).toBeVisible());
    expect(screen.getByRole("button", { name: "out" })).toBeVisible();
  });

  it("says the workspace is empty when it is, rather than showing nothing", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(workspace({ items: [], total: 0, bytes_total: 0 }));

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();

    await waitFor(() => expect(screen.getByText(/Nothing yet/)).toBeVisible());
  });

  it("does not call a workspace that holds only folders empty, and counts no files on its button", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(
      workspace({
        items: [
          { path: "/workspace", size: null, is_dir: true, modified_at: null },
          { path: "/workspace/drafts", size: null, is_dir: true, modified_at: null },
        ],
        total: 2,
        bytes_total: 137_216,
      }),
    );

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    expect(await screen.findByRole("button", { name: "Show the files" })).toBeVisible();
    await openPanel();
    await asList();

    expect(await screen.findByRole("button", { name: "drafts" })).toBeVisible();
    expect(screen.getByRole("button", { name: "workspace" })).toBeVisible();
    expect(screen.queryByText(/Nothing yet/)).toBeNull();
  });

  it.each(["/", "."])(
    "calls a listing of only its own root %s empty, since the tree draws nothing for it",
    async (root) => {
      vi.mocked(apiClient.get).mockResolvedValue(
        workspace({
          items: [{ path: root, size: null, is_dir: true, modified_at: null }],
          total: 1,
          bytes_total: 0,
        }),
      );

      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[]}
          revision={0}
        />,
      );
      await openPanel();

      await waitFor(() => expect(screen.getByText(/Nothing yet/)).toBeVisible());
      expect(screen.queryByRole("tree")).toBeNull();
    },
  );

  it("names a folder in full on hover when the narrow panel cuts it", async () => {
    const long = "/workspace-of-the-quarterly-revenue-reconciliation";
    vi.mocked(apiClient.get).mockResolvedValue(
      workspace({
        items: [
          { path: long, size: null, is_dir: true, modified_at: null },
          { path: `${long}/q3.csv`, size: 10, is_dir: false, modified_at: null },
        ],
        total: 2,
      }),
    );

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    await asList();

    const folder = await screen.findByRole("button", { name: long.slice(1) });
    expect(folder).toHaveAttribute("title", long.slice(1));
    expect(screen.getByRole("button", { name: /q3\.csv/ })).toHaveAttribute(
      "title",
      `${long}/q3.csv`,
    );
  });

  it("reports a workspace it could not read", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("The sandbox service is unreachable"));

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();

    expect(await screen.findByText("Could not load these files")).toBeVisible();
    expect(screen.getByText("The sandbox service is unreachable")).not.toBeVisible();
    await userEvent.click(screen.getByText("Technical details"));
    expect(screen.getByText("The sandbox service is unreachable")).toBeVisible();
  });

  it("defers file locations and listings across closed turns and refreshes on reopen", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const view = (revision: number) => (
      <QueryClientProvider client={client}>
        <ChatWorkspaceProvider shared>
          <WorkspaceFiles
            buttonSlot={document.body}
            conversationId="c1"
            revision={revision}
            attachments={[]}
          />
        </ChatWorkspaceProvider>
      </QueryClientProvider>
    );
    const { rerender } = render(view(0));
    for (let revision = 1; revision <= 5; revision++) rerender(view(revision));
    expect(readConversationWorkspaceOrigins).not.toHaveBeenCalled();
    expect(apiClient.get).not.toHaveBeenCalled();
    await openPanel();
    expect(await screen.findByText("report.csv")).toBeVisible();
    expect(readConversationWorkspaceOrigins).toHaveBeenCalledTimes(1);
    expect(apiClient.get).toHaveBeenCalledTimes(1);
    await userEvent.keyboard("{Escape}");
    await screen.findByRole("button", { name: /^Show the files/ });
    for (let revision = 6; revision <= 10; revision++) rerender(view(revision));
    expect(readConversationWorkspaceOrigins).toHaveBeenCalledTimes(1);
    expect(apiClient.get).toHaveBeenCalledTimes(1);
    vi.mocked(apiClient.get).mockResolvedValue(
      workspace({
        items: [{ path: "/new.csv", size: 2, is_dir: false, modified_at: null }],
      }),
    );
    await openPanel();
    expect(await screen.findByText("new.csv")).toBeVisible();
    expect(readConversationWorkspaceOrigins).toHaveBeenCalledTimes(2);
    expect(apiClient.get).toHaveBeenCalledTimes(2);
  });

  it("re-reads when a turn ends", async () => {
    // The whole reason the panel takes a revision rather than polling: the chat
    // knows when the files could have changed, and a timer is wrong nearly every
    // time it fires.
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { rerender } = render(
      <QueryClientProvider client={client}>
        <ChatWorkspaceProvider shared>
          <WorkspaceFiles
            buttonSlot={document.body}
            conversationId="c1"
            attachments={[]}
            revision={0}
          />
        </ChatWorkspaceProvider>
      </QueryClientProvider>,
    );
    await openPanel();
    await waitFor(() => expect(screen.getByText("report.csv")).toBeVisible());
    const before = vi.mocked(apiClient.get).mock.calls.length;

    rerender(
      <QueryClientProvider client={client}>
        <ChatWorkspaceProvider shared>
          <WorkspaceFiles
            buttonSlot={document.body}
            conversationId="c1"
            attachments={[]}
            revision={1}
          />
        </ChatWorkspaceProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => expect(vi.mocked(apiClient.get).mock.calls.length).toBeGreaterThan(before));
  });

  it("opens a file into the viewer, and closes it again", async () => {
    // A `<pre>` under the row was the panel showing a report as the first sixty
    // characters of a line. The viewer is shared with the Workspaces screen, so a
    // file means the same thing wherever it was clicked.
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path.includes("/file")
        ? { path: "/report.csv", content: "month,total", truncated: false }
        : workspace(),
    );

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();

    await userEvent.click(await screen.findByRole("button", { name: /report\.csv/ }));
    // The viewer opens on the source now, so the characters are what lands
    // first - and the table, which is what the panel could never do, is one tab
    // away. A CSV an agent wrote used to render as a wall of commas here and as
    // bytes-and-a-download for every other kind.
    expect(await screen.findByRole("heading", { name: "report.csv" })).toBeVisible();
    await waitFor(() => expect(screen.getByRole("columnheader", { name: "month" })).toBeVisible());

    await userEvent.click(screen.getByRole("button", { name: "Back to all files" }));
    expect(await screen.findByRole("button", { name: /report\.csv/ })).toBeVisible();
  });

  it("says when the file changed, which only the listing knows (#500)", async () => {
    // The viewer's header read `MD · 3 B` and stopped: `ViewerFile.modifiedAt`
    // existed and the header rendered it, but the workspace listing had no time
    // to give. Now it does, and the panel passes it through.
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path.includes("/file")
        ? { path: "/report.csv", content: "month,total", truncated: false }
        : workspace(),
    );

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    await userEvent.click(await screen.findByRole("button", { name: /report\.csv/ }));

    const dialog = await screen.findByRole("complementary", { name: "Files" });
    await waitFor(() => expect(within(dialog).getByText(/modified/i)).toBeVisible());
  });

  it("reads a file through its conversation, which is what a shared chat can do", async () => {
    // Not through the workspace's own id: that route is scoped to conversations the
    // caller owns, so a chat somebody shared would list files it could not open.
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path.includes("/file")
        ? { path: "/report.csv", content: "month,total", truncated: false }
        : workspace(),
    );

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    await userEvent.click(await screen.findByRole("button", { name: /report\.csv/ }));

    await waitFor(() =>
      expect(vi.mocked(apiClient.get).mock.calls.map(([url]) => url)).toContain(
        "/conversations/c1/workspace/file?path=%2Freport.csv",
      ),
    );
  });

  it("offers the file as a download, asking the route for it as an attachment", async () => {
    Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: vi.fn() });
    // A stub rather than a real `Response`: jsdom's `Blob` is not the one its
    // `Response` constructor accepts, and this call only ever reads `blob()`.
    vi.mocked(apiClient.raw).mockResolvedValue({
      blob: async () => new Blob(["month,total"]),
    } as unknown as Response);
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path.includes("/file")
        ? { path: "/report.csv", content: "month,total", truncated: false }
        : workspace(),
    );

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    await userEvent.click(await screen.findByRole("button", { name: /report\.csv/ }));
    await userEvent.click(await screen.findByRole("button", { name: "Download" }));

    expect(vi.mocked(apiClient.raw).mock.calls[0]?.[0]).toBe(
      "/conversations/c1/workspace/raw?path=%2Freport.csv&download=true",
    );
  });

  it("says a file was shortened, because the agent read all of it", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path.includes("/file")
        ? { path: "/report.csv", content: "month", truncated: true }
        : workspace(),
    );

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    await userEvent.click(await screen.findByRole("button", { name: /report\.csv/ }));

    await waitFor(() =>
      expect(
        screen.getByText("This has been shortened. The agent reads the whole file."),
      ).toBeVisible(),
    );
  });

  it("reports a file it could not read where the file was", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path.includes("/file")) throw new Error("That file is not text");
      return workspace();
    });

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    await userEvent.click(await screen.findByRole("button", { name: /report\.csv/ }));

    await waitFor(() => expect(screen.getByText("That file is not text")).toBeVisible());
  });

  it("shows nothing for a file the route answered nothing for", async () => {
    // A 204 or an empty body is not an empty file; an empty `<pre>` would say the
    // file is blank when what happened is that nobody answered.
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path.includes("/file") ? null : workspace(),
    );

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    await userEvent.click(await screen.findByRole("button", { name: /report\.csv/ }));

    await screen.findByRole("heading", { name: "report.csv" });
    expect(screen.queryByRole("figure")).toBeNull();
  });

  it("reads bytes and megabytes in the units a person uses", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(
      workspace({
        items: [
          { path: "/small.txt", size: 12, is_dir: false },
          { path: "/big.csv", size: 2_097_152, is_dir: false },
          { path: "/unmeasured.bin", size: null, is_dir: false },
        ],
        bytes_total: 2_097_164,
      }),
    );

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();

    await waitFor(() => expect(screen.getByText("TXT · 12 B")).toBeVisible());
    expect(screen.getByText("CSV · 2.0 MB")).toBeVisible();
    expect(screen.getByRole("button", { name: /unmeasured\.bin/ })).toBeVisible();
  });

  it("is a button in the corner until somebody opens it", async () => {
    // A permanent third column took space from every conversation, including the
    // ones where the agent keeps nothing worth looking at.
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );

    expect(await screen.findByRole("button", { name: /^Show the files/ })).toBeVisible();
    await waitFor(() => expect(screen.queryByText("report.csv")).toBeNull());
  });

  it("says on the button how many files there are to see", async () => {
    draw(
      <FilesWithSummary
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );

    expect(await screen.findByRole("button", { name: "Show the files (1)" })).toBeVisible();
  });

  it("still offers to open when the workspace is empty", async () => {
    // The count is what says there is something to look at; its absence must not
    // take the control away, or a workspace that fills up later is unreachable.
    vi.mocked(apiClient.get).mockResolvedValue(workspace({ items: [], total: 0 }));

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );

    expect(await screen.findByRole("button", { name: "Show the files" })).toBeVisible();
  });

  it("keeps the composer toggle present while open and closes from that toggle", async () => {
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    const toggle = screen.getByRole("button", { name: "Files" });
    expect(toggle).toBeVisible();
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(toggle);
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "Files" })).toBeNull());
    expect(screen.getByRole("button", { name: /^Show the files/ })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("closes again", async () => {
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    await waitFor(() => expect(screen.getByText("report.csv")).toBeVisible());

    await userEvent.click(screen.getByRole("button", { name: "Close workspace" }));

    await waitFor(() => expect(screen.getByText("report.csv")).not.toBeVisible());
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /^Show the files/ })).toHaveFocus(),
    );
  });

  it("explains a host that keeps no files on disk instead of alarming somebody", async () => {
    // Not red, and not beside "nothing yet": a service started with no
    // `workspace_root` is a configuration somebody chose, with a one-line fix the
    // message names. Saying "no files" as well would be the second wrong answer.
    vi.mocked(apiClient.get).mockResolvedValue(
      workspace({
        items: [],
        total: 0,
        backend: "service",
        unreadable_reason: "This host's files could not be read. No workspace root.",
      }),
    );

    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();

    expect(await screen.findByText("Files are not available right now")).toBeVisible();
    await userEvent.click(screen.getByText("Technical details"));
    expect(screen.getByText(/No workspace root/)).toBeVisible();
    expect(screen.queryByText(/Nothing yet/)).toBeNull();
  });

  describe("downloading a folder as a zip (#2479)", () => {
    // The anchor's `click` and the toast are spied on; nothing else here is.
    afterEach(() => vi.restoreAllMocks());

    const repo = () =>
      workspace({
        items: [
          { path: "/uploads/aaaaaaaa-repo", size: null, is_dir: true, modified_at: null },
          { path: "/uploads/aaaaaaaa-repo/app.py", size: 8, is_dir: false, modified_at: null },
        ],
        total: 2,
      });

    function saved(): string[] {
      const names: string[] = [];
      Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: vi.fn() });
      vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
        this: HTMLAnchorElement,
      ) {
        names.push(this.download);
      });
      vi.mocked(apiClient.raw).mockResolvedValue({
        blob: async () => new Blob(["PK"]),
      } as unknown as Response);
      return names;
    }

    it("offers a folder as a zip, through the conversation", async () => {
      vi.mocked(apiClient.get).mockResolvedValue(repo());
      const names = saved();

      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[]}
          revision={0}
        />,
      );
      await openPanel();
      await asList();
      await userEvent.click(
        await screen.findByRole("button", { name: "Download aaaaaaaa-repo as .zip" }),
      );

      await waitFor(() => expect(names).toEqual(["aaaaaaaa-repo.zip"]));
      expect(vi.mocked(apiClient.raw).mock.calls.at(-1)?.[0]).toBe(
        "/conversations/c1/workspace/archive?path=uploads%2Faaaaaaaa-repo",
      );
    });

    it("offers the whole workspace as one zip", async () => {
      vi.mocked(apiClient.get).mockResolvedValue(repo());
      const names = saved();

      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[]}
          revision={0}
        />,
      );
      await openPanel();
      await userEvent.click(await screen.findByRole("button", { name: "Download as .zip" }));

      await waitFor(() => expect(names).toEqual(["workspace.zip"]));
      expect(vi.mocked(apiClient.raw).mock.calls.at(-1)?.[0]).toBe(
        "/conversations/c1/workspace/archive?path=",
      );
    });

    it.each([
      [
        new ApiError(413, "This folder is too large to download as one zip."),
        "This folder is too large to download as one zip.",
      ],
      [new TypeError("network error"), "The folder could not be downloaded."],
    ])(
      "says why a download failed: the server's reason, else a translated one (%s)",
      async (failure, said) => {
        const { toast } = await import("sonner");
        const error = vi.spyOn(toast, "error");
        vi.mocked(apiClient.get).mockResolvedValue(repo());
        vi.mocked(apiClient.raw).mockRejectedValue(failure);

        draw(
          <WorkspaceFiles
            buttonSlot={document.body}
            conversationId="c1"
            attachments={[]}
            revision={0}
          />,
        );
        await openPanel();
        await userEvent.click(await screen.findByRole("button", { name: "Download as .zip" }));

        await waitFor(() => expect(error).toHaveBeenCalledWith(said));
      },
    );

    it("offers an empty folder as a zip, which the server answers with that folder", async () => {
      vi.mocked(apiClient.get).mockResolvedValue(
        workspace({
          items: [
            { path: "/uploads/aaaaaaaa-repo/empty", size: null, is_dir: true, modified_at: null },
          ],
          total: 1,
        }),
      );
      const names = saved();

      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[]}
          revision={0}
        />,
      );
      await openPanel();
      await asList();
      await userEvent.click(await screen.findByRole("button", { name: "Download empty as .zip" }));

      await waitFor(() => expect(names).toEqual(["empty.zip"]));
      expect(vi.mocked(apiClient.raw).mock.calls.at(-1)?.[0]).toBe(
        "/conversations/c1/workspace/archive?path=uploads%2Faaaaaaaa-repo%2Fempty",
      );
      expect(screen.getByRole("button", { name: "Download as .zip" })).toBeVisible();
    });

    it("offers nothing to zip in a workspace with no files", async () => {
      vi.mocked(apiClient.get).mockResolvedValue(workspace({ items: [], total: 0 }));

      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[]}
          revision={0}
        />,
      );
      await openPanel();

      expect(screen.queryByRole("button", { name: "Download as .zip" })).toBeNull();
    });

    it("counts an unpacked archive's folder as the attachment's copy", async () => {
      vi.mocked(apiClient.get).mockResolvedValue(repo());

      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[
            {
              id: "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
              filename: "repo.zip",
              mime_type: "application/zip",
              file_type: "archive",
            },
          ]}
          revision={0}
        />,
      );
      await openPanel();

      expect(screen.queryByText("Attached to the chat")).toBeNull();
    });
  });

  describe("files people attached", () => {
    const attachment = (overrides: Record<string, unknown> = {}) => ({
      id: "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
      filename: "invoice.pdf",
      mime_type: "application/pdf",
      file_type: "pdf",
      ...overrides,
    });

    it("keeps attachments available while explaining an archive that has not been retained", async () => {
      vi.mocked(apiClient.get).mockResolvedValue(
        workspace({
          backend: "service",
          items: [],
          total: 0,
          bytes_total: 0,
          unreadable_reason: "This host's files could not be read. No workspace for session: c1",
          unreadable_code: "workspace_not_retained",
        }),
      );
      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[attachment()]}
          revision={0}
        />,
      );
      await openPanel();
      expect(
        await screen.findByText("Workspace has not been created yet or is no longer retained"),
      ).toBeVisible();
      expect(screen.getByText("Attached to the chat")).toBeVisible();
      expect(screen.getByText("invoice.pdf")).toBeVisible();
      expect(screen.queryByText(/Nothing yet/)).toBeNull();
      expect(screen.queryByText("Files are not available right now")).toBeNull();
    });

    it("lists one the agent has no copy of", async () => {
      // The case with no workspace at all: the agent cannot open it, and the person
      // who dragged it in still looks for it here.
      vi.mocked(apiClient.get).mockResolvedValue(
        workspace({ backend: "none", items: [], total: 0, bytes_total: 0 }),
      );

      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[attachment()]}
          revision={0}
        />,
      );
      await openPanel();

      expect(screen.getByText("Attached to the chat")).toBeVisible();
      expect(screen.getByText("invoice.pdf")).toBeVisible();
      expect(screen.queryByText(/keeps no files/)).toBeNull();
      expect(screen.queryByText(/Nothing yet/)).toBeNull();
    });

    it("draws a thumbnail for a render-safe image but not for a TIFF", async () => {
      // A TIFF is an `image` kind no browser can draw inline, so it must get its
      // glyph rather than a broken thumbnail; a PNG behind the same authenticated
      // address is drawn (#1591).
      vi.mocked(apiClient.get).mockResolvedValue(
        workspace({ backend: "none", items: [], total: 0, bytes_total: 0 }),
      );

      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[
            attachment({
              id: "p",
              filename: "shot.png",
              mime_type: "image/png",
              sent: { by: "Grace", at: "2026-08-16T11:58:00Z" },
            }),
            attachment({ id: "t", filename: "scan.tiff", mime_type: "image/tiff" }),
          ]}
          revision={0}
        />,
      );
      await openPanel();

      // `hidden`: the thumbnail sits in the card's decorative peek, which is
      // out of the accessibility tree - the card's own name is what is read.
      expect(screen.getByRole("img", { name: "shot.png", hidden: true })).toBeVisible();
      expect(screen.queryByRole("img", { name: "scan.tiff", hidden: true })).toBeNull();
    });

    it("counts them on the button beside the agent's own", async () => {
      draw(
        <FilesWithSummary
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[attachment()]}
          revision={0}
        />,
      );

      // One workspace file (the directory does not count) plus one attachment.
      expect(await screen.findByRole("button", { name: /Show the files \(2\)/ })).toBeVisible();
    });

    it("does not list one twice when the workspace already holds it", async () => {
      // `workspace_path` names it `<first eight hex of the id>-<safe name>`, so
      // the prefix is what says these are the same file. A name match would collide
      // the moment two people attach `report.csv`, which is what the id is there for.
      vi.mocked(apiClient.get).mockResolvedValue(
        workspace({
          items: [{ path: "/uploads/aaaaaaaa-invoice.pdf", size: 120, is_dir: false }],
          total: 1,
        }),
      );

      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[attachment()]}
          revision={0}
        />,
      );
      await openPanel();

      expect(screen.queryByText("Attached to the chat")).toBeNull();
      expect(screen.getByText("aaaaaaaa-invoice.pdf")).toBeVisible();
    });

    it("recognises it however the backend spells the path", async () => {
      // A listing spells a path as its backend does: `./uploads/x` from a shell,
      // `uploads/x` from a glob, `/uploads/x` from a stored workspace. Anchored
      // on one of those, the same file appeared twice under the others (#1039).
      for (const path of ["./uploads/aaaaaaaa-invoice.pdf", "uploads/aaaaaaaa-invoice.pdf"]) {
        vi.mocked(apiClient.get).mockResolvedValue(
          workspace({ items: [{ path, size: 120, is_dir: false }], total: 1 }),
        );

        const view = draw(
          <WorkspaceFiles
            buttonSlot={document.body}
            conversationId="c1"
            attachments={[attachment()]}
            revision={0}
          />,
        );
        await openPanel();

        expect(screen.queryByText("Attached to the chat")).toBeNull();
        view.unmount();
      }
    });

    it("still lists a different file whose name happens to match", async () => {
      // Two people attaching `invoice.pdf` are two files, and the workspace holds one
      // of them. Matching on the name alone would have hidden the other.
      vi.mocked(apiClient.get).mockResolvedValue(
        workspace({
          items: [{ path: "/uploads/99999999-invoice.pdf", size: 120, is_dir: false }],
          total: 1,
        }),
      );

      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[attachment()]}
          revision={0}
        />,
      );
      await openPanel();

      expect(screen.getByText("Attached to the chat")).toBeVisible();
      expect(screen.getByText("invoice.pdf")).toBeVisible();
    });

    it("opens one into the shared preview rather than the workspace viewer", async () => {
      // The workspace viewer reads through the conversation's workspace, which for an
      // attachment the agent never got is a request for a file that is not there. The
      // preview panel serves it from `/files/{id}`, which is what the attachment chips
      // on the messages already use.
      const { useFilePreviewStore } = await import("@/stores");
      vi.mocked(apiClient.get).mockResolvedValue(
        workspace({ backend: "none", items: [], total: 0, bytes_total: 0 }),
      );

      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          attachments={[attachment()]}
          revision={0}
        />,
      );
      await openPanel();
      await userEvent.click(screen.getByRole("button", { name: "Open invoice.pdf" }));

      expect(useFilePreviewStore.getState().openId).toBe(attachment().id);
    });
  });
});

it("lists the granted desktop folder rather than the server workspace", async () => {
  window.__AGENTICOS_SHELL__ = {
    platform: "macos",
    version: "0.2.0",
    window: "main",
    vibrancy: true,
  };
  useWorkOnStore.getState().set("c1", { folder: "/approved", mode: "read_only" });
  localInvoke.mockResolvedValue([]);
  try {
    draw(
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        attachments={[]}
        revision={0}
      />,
    );
    await openPanel();
    await waitFor(() =>
      expect(localInvoke).toHaveBeenCalledWith("local_files", { root: "/approved" }),
    );
    expect(apiClient.get).not.toHaveBeenCalled();
  } finally {
    delete window.__AGENTICOS_SHELL__;
    useWorkOnStore.setState({ byConversation: {}, draft: null });
  }
});

it.each([
  { conversationId: "c1", from: null, to: "/approved" },
  { conversationId: "c1", from: "/approved", to: "/another" },
  { conversationId: "c1", from: "/approved", to: null },
  { conversationId: null, from: "/approved", to: "/another" },
])(
  "clears an open file reader when Work on changes from $from to $to",
  async ({ conversationId, from, to }) => {
    window.__AGENTICOS_SHELL__ = {
      platform: "macos",
      version: "0.2.0",
      window: "main",
      vibrancy: true,
    };
    const file = { path: "/report.csv", size: 30, is_dir: false, modified_at: null };
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path.includes("/workspace/file?")
        ? { content: "location,value\ncloud,1", truncated: false }
        : workspace({ items: [file] }),
    );
    localInvoke.mockImplementation(async (command: string) =>
      command === "local_files" ? [{ ...file, modified: null }] : btoa("location,value\nlocal,2"),
    );
    const choose = (folder: string | null) =>
      useWorkOnStore
        .getState()
        .set(conversationId, folder === null ? null : { folder, mode: "read_only" }, false);
    choose(from);
    try {
      draw(
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId={conversationId}
          attachments={[]}
          revision={0}
        />,
      );
      await openPanel();
      await userEvent.click(await screen.findByRole("button", { name: /report.csv/ }));
      expect(await screen.findByRole("heading", { name: "report.csv" })).toBeVisible();
      expect(await screen.findByRole("columnheader", { name: "location" })).toBeVisible();

      act(() => choose(to));

      expect(screen.queryByRole("heading", { name: "report.csv" })).toBeNull();
      expect(await screen.findByRole("button", { name: /report.csv/ })).toBeVisible();
      await userEvent.click(screen.getByRole("button", { name: /report.csv/ }));
      expect(await screen.findByRole("heading", { name: "report.csv" })).toBeVisible();
      if (to === null) expect(await screen.findByRole("cell", { name: "cloud" })).toBeVisible();
      else {
        expect(await screen.findByRole("cell", { name: "local" })).toBeVisible();
        expect(localInvoke).toHaveBeenCalledWith("local_file", { root: to, path: "/report.csv" });
      }
    } finally {
      delete window.__AGENTICOS_SHELL__;
      useWorkOnStore.setState({ byConversation: {}, draft: null });
    }
  },
);

it("groups duplicate file names under their actual folders and opens the full path", async () => {
  const entries = ["index.html", "site/index.html", "site/style.css"].map((path) => ({
    path,
    size: 12,
    is_dir: false,
    modified_at: null,
    preview: null,
    thumbnail: null,
  }));
  vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
    path.includes("/workspace/file?")
      ? { content: "<h1>Hello</h1>", truncated: false }
      : workspace({ items: entries }),
  );
  draw(
    <WorkspaceFiles buttonSlot={document.body} conversationId="c1" revision={0} attachments={[]} />,
  );
  await openPanel();
  await asList();
  const folder = await screen.findByRole("button", { name: "site" });
  const group = folder.closest("li")!;
  expect(within(group).getByText("index.html")).toBeVisible();
  await userEvent.click(folder);
  expect(within(group).queryByText("index.html")).toBeNull();
  await userEvent.click(folder);
  await userEvent.click(within(group).getByRole("button", { name: /index.html/ }));
  await waitFor(() =>
    expect(vi.mocked(apiClient.get).mock.calls.map(([url]) => url)).toContain(
      "/conversations/c1/workspace/file?path=site%2Findex.html",
    ),
  );
});

it("retains the listing node, scroll position and collapsed folders behind the reader", async () => {
  const entries = ["report.csv", "folder/child.csv"].map((path) => ({
    path,
    size: 12,
    is_dir: false,
    modified_at: null,
  }));
  vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
    path.includes("/workspace/file?")
      ? { content: "month,total\nJan,10", truncated: false }
      : workspace({ items: entries }),
  );
  draw(
    <WorkspaceFiles buttonSlot={document.body} conversationId="c1" revision={0} attachments={[]} />,
  );
  await openPanel();
  await asList();
  const folder = await screen.findByRole("button", { name: "folder" });
  const group = folder.closest("li")!;
  await userEvent.click(folder);
  expect(within(group).queryByText("child.csv")).toBeNull();
  const listing = folder.closest<HTMLElement>(".overflow-y-auto")!;
  listing.scrollTop = 320;
  await userEvent.click(screen.getByRole("button", { name: /^report\.csv/ }));
  const back = await screen.findByRole("button", { name: "Back to all files" });
  expect(listing.isConnected).toBe(true);
  expect(listing).not.toBeVisible();
  await userEvent.click(back);
  expect(screen.getByRole("button", { name: "folder" })).toBe(folder);
  expect(listing).toBeVisible();
  expect(listing.scrollTop).toBe(320);
  expect(within(group).queryByText("child.csv")).toBeNull();
});

it("switches between files and sources without keeping both panels open", async () => {
  draw(
    <WorkspaceFiles buttonSlot={document.body} conversationId="c1" revision={0} attachments={[]} />,
  );
  await openPanel();
  act(() =>
    useSourcesPanelStore
      .getState()
      .open([{ index: 1, type: "web", title: "Source", url: "https://example.org" }]),
  );
  await waitFor(() => expect(screen.queryByRole("complementary", { name: "Files" })).toBeNull());
  await openPanel();
  expect(useSourcesPanelStore.getState().isOpen).toBe(false);
});

describe("files produced in the transcript", () => {
  const fileSource = { kind: "conversation", id: "original" } as const;
  const write = {
    id: "write",
    name: "write_file",
    args: { path: "out/report.md", content: "# Report" },
    status: "completed",
    result: "Wrote 1 lines to /workspace/out/report.md",
  } as const;

  it("uses the recorded origin and folder for cards and links, even with a namesake in the listing", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path.includes("/workspace/file?")
        ? { content: "# Report", truncated: false }
        : workspace({ items: [{ path: "archive/report.md", is_dir: false, size: 9 }] }),
    );
    draw(
      <>
        <TurnProducedOutputs calls={[write]} fileSource={fileSource} />
        <TurnFileLinks calls={[write]} fileSource={fileSource}>
          <TurnFileLink href="/workspace/out/report.md" label="See report">
            Fallback
          </TurnFileLink>
        </TurnFileLinks>
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          revision={0}
          attachments={[]}
        />
      </>,
    );
    const card = screen.getByRole("button", { name: "Open report.md" });
    vi.mocked(apiClient.raw).mockRejectedValueOnce(new Error("offline"));
    await userEvent.click(screen.getByRole("button", { name: "Download report.md" }));
    expect(vi.mocked(apiClient.raw).mock.calls[0]?.[0]).toBe(
      "/conversations/original/workspace/raw?path=out%2Freport.md&download=true",
    );
    expect(card).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(card);
    const panel = await screen.findByRole("complementary", { name: "Files" });
    expect(card).toHaveAttribute("aria-controls", panel.id);
    expect(await within(panel).findByText("# Report")).toBeVisible();
    expect(vi.mocked(apiClient.get).mock.calls.map(([url]) => url)).toContain(
      "/conversations/original/workspace/file?path=out%2Freport.md",
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(card);
    expect(card).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(screen.getByRole("button", { name: "See report" }));
    expect(await screen.findByRole("heading", { name: "report.md" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Back to all files" }));
    expect(screen.queryByRole("heading", { name: "report.md" })).toBeNull();
    expect(screen.getByRole("complementary", { name: "Files" })).toBeVisible();
  });

  it("switches between a project file and an attachment with the same name", async () => {
    const attachment = {
      id: "first",
      filename: "plan.md",
      mime_type: "text/markdown",
      file_type: "text",
    };
    useFilePreviewStore.getState().setAvailable([attachment]);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, text: async () => "# Attached" }));
    vi.mocked(apiClient.get).mockResolvedValue(
      workspace({
        items: [{ path: "Quotes/plan.md", is_dir: false, size: 10 }],
      }),
    );
    vi.mocked(apiClient.raw).mockImplementation(async () => new Response("# Project"));
    const presented = {
      origin: { kind: "project", project_id: "p-1" },
      name: "plan.md",
      path: "Quotes/plan.md",
      size: 10,
    };
    draw(
      <>
        <TurnProducedOutputs
          calls={[
            {
              id: "show",
              name: "present_project_file",
              args: {},
              status: "completed",
              result: JSON.stringify({ presented_file: presented }),
            },
          ]}
        />
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          revision={0}
          attachments={[attachment]}
        />
      </>,
    );
    const card = await screen.findByRole("button", { name: "Open plan.md" });
    await userEvent.click(card);
    const panel = await screen.findByRole("complementary", { name: "Files" });
    expect(await within(panel).findByText("# Project")).toBeVisible();
    expect(vi.mocked(apiClient.raw).mock.calls[0]?.[0]).toBe(
      "/projects/p-1/files/raw?path=Quotes%2Fplan.md",
    );
    act(() => useFilePreviewStore.getState().open(attachment));
    expect(await within(panel).findByText("# Attached")).toBeVisible();
    expect(card).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(card);
    expect(await within(panel).findByText("# Project")).toBeVisible();
    expect(useFilePreviewStore.getState().openId).toBeNull();
    act(() => useAuthStore.setState({ sessionOwnerId: "another-reader" }));
    expect(screen.queryByRole("heading", { name: "plan.md" })).toBeNull();
  });

  it("keeps the changed-file group navigable in the same panel while the file loads", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path.includes("/workspace/file?") ? new Promise(() => {}) : workspace(),
    );
    draw(
      <>
        <TurnFiles
          message={{
            id: "m",
            role: "assistant",
            content: "Done",
            timestamp: new Date(),
            fileSource,
            toolCalls: [
              {
                id: "tc",
                name: "run_coding_agent",
                args: {},
                status: "completed",
                result: JSON.stringify({ files_changed: ["site/a.md", "site/b.md"] }),
              },
            ],
          }}
        />
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          revision={0}
          attachments={[]}
        />
      </>,
    );
    await userEvent.click(screen.getByRole("button", { name: "site/a.md" }));
    const panel = within(await screen.findByRole("complementary", { name: "Files" }));
    expect(panel.getByRole("heading", { name: "a.md" })).toBeVisible();
    expect(panel.getByRole("status")).toHaveClass("skeleton-sheen");
    await userEvent.click(panel.getByRole("button", { name: "Next file" }));
    expect(panel.getByRole("heading", { name: "b.md" })).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

it("opens transcript attachments in Files, retains the reader across tabs and supports paging", async () => {
  const first = {
    id: "first",
    filename: "first.md",
    mime_type: "text/markdown",
    file_type: "text",
  };
  const second = { ...first, id: "second", filename: "second.md" };
  useFilePreviewStore.getState().setAvailable([first, second]);
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({ ok: true, text: async () => "# Attached file" }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  function Files({ conversationId }: { conversationId: string | null }) {
    return (
      <QueryClientProvider client={client}>
        <ChatWorkspaceProvider shared conversationId={conversationId}>
          <WorkspaceFiles
            buttonSlot={document.body}
            conversationId={conversationId}
            attachments={[first, second]}
            revision={0}
          />
        </ChatWorkspaceProvider>
      </QueryClientProvider>
    );
  }
  const view = render(<Files conversationId={null} />);
  act(() => useFilePreviewStore.getState().open(first));
  expect(await screen.findByRole("heading", { name: "first.md" })).toBeVisible();
  view.rerender(<Files conversationId="created" />);
  expect(screen.getByRole("heading", { name: "first.md" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Source" }));
  const source = await screen.findByText(
    (_, element) => element?.tagName === "PRE" && element.textContent === "# Attached file",
  );
  await userEvent.click(screen.getByRole("button", { name: "Close workspace" }));
  await openPanel();
  expect(
    screen.getByText(
      (_, element) => element?.tagName === "PRE" && element.textContent === "# Attached file",
    ),
  ).toBe(source);
  expect(source).toHaveTextContent("# Attached file");
  await userEvent.click(screen.getByRole("button", { name: "Next file" }));
  expect(await screen.findByRole("heading", { name: "second.md" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Back to all files" }));
  expect(await screen.findByRole("button", { name: /first.md/ })).toBeVisible();
  // Its message is taken back while it is read; opened again, it is another conversation's end.
  act(() => useFilePreviewStore.getState().open(first));
  expect(await screen.findByRole("heading", { name: "first.md" })).toBeVisible();
  act(() => useFilePreviewStore.getState().setAvailable([second]));
  expect(screen.queryByRole("heading", { name: "first.md" })).toBeNull();
  act(() => useFilePreviewStore.getState().open(first));
  expect(await screen.findByRole("heading", { name: "first.md" })).toBeVisible();
  view.rerender(<Files conversationId="other" />);
  expect(screen.queryByRole("heading", { name: "first.md" })).toBeNull();
  expect(screen.queryByRole("complementary", { name: "Files" })).toBeNull();
  vi.unstubAllGlobals();
});

it("ignores a stale attachment request and lets Escape close Files after nested dialogs", async () => {
  draw(
    <WorkspaceFiles buttonSlot={document.body} conversationId="c1" attachments={[]} revision={0} />,
  );
  act(() => useFilePreviewStore.setState({ openId: "not-in-this-conversation", openRequest: 99 }));
  expect(screen.queryByRole("complementary", { name: "Files" })).toBeNull();
  await openPanel();
  const dialog = document.createElement("div");
  dialog.setAttribute("role", "dialog");
  document.body.append(dialog);
  fireEvent.keyDown(dialog, { key: "Escape" });
  expect(screen.getByRole("complementary", { name: "Files" })).toBeVisible();
  dialog.remove();
  fireEvent.keyDown(window, { key: "x" });
  fireEvent.keyDown(window, { key: "Escape" });
  expect(screen.queryByRole("complementary", { name: "Files" })).toBeNull();
  expect(screen.getByRole("button", { name: /^Show the files/ })).toHaveFocus();
});

it("closes the old file selection when navigating to another conversation", async () => {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
    path.includes("/file")
      ? { path: "/report.csv", content: "month,total", truncated: false }
      : workspace(),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const content = (id: string) => (
    <QueryClientProvider client={client}>
      <ChatWorkspaceProvider shared conversationId={id}>
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId={id}
          attachments={[]}
          revision={0}
        />
      </ChatWorkspaceProvider>
    </QueryClientProvider>
  );
  const view = render(content("c1"));
  await openPanel();
  await userEvent.click(await screen.findByRole("button", { name: /report\.csv/ }));
  await waitFor(() =>
    expect(vi.mocked(apiClient.get).mock.calls.map(([url]) => url)).toContain(
      "/conversations/c1/workspace/file?path=%2Freport.csv",
    ),
  );
  view.rerender(content("c2"));
  expect(screen.queryByRole("complementary", { name: "Files" })).toBeNull();
  await openPanel();
  expect(vi.mocked(apiClient.get).mock.calls.map(([url]) => url)).not.toContain(
    "/conversations/c2/workspace/file?path=%2Freport.csv",
  );
});

it("chooses exact project or agent files without borrowing a same-named path or archive", async () => {
  const agent = {
    kind: "agent" as const,
    workspace_id: "a-space",
    project_id: null,
    scope: "agent",
    backend: "state",
    owner_label: "Analyst",
  };
  const project = {
    kind: "project" as const,
    workspace_id: "p-space",
    project_id: "p1",
    scope: "project",
    backend: "state",
    owner_label: "Launch",
  };
  vi.mocked(readConversationWorkspaceOrigins).mockResolvedValue({
    default_origin: "project",
    default_workspace_id: "p-space",
    items: [agent, project],
    truncated: true,
  });
  vi.mocked(apiClient.get).mockImplementation(async (url) =>
    url.includes("/file?")
      ? { path: "/report.csv", content: "agent-only preview", truncated: false }
      : workspace({ truncated: true }),
  );
  draw(
    <WorkspaceFiles buttonSlot={document.body} conversationId="c1" revision={0} attachments={[]} />,
  );
  await openPanel();
  expect(await screen.findByRole("combobox", { name: "File location" })).toHaveTextContent(
    "Project files · Launch",
  );
  expect(apiClient.get).toHaveBeenCalledWith("/projects/p1/files");
  expect(screen.queryByRole("button", { name: "Download as .zip" })).toBeNull();
  expect(screen.getByText("Some file locations are omitted from this list.")).toBeVisible();
  expect(screen.getByText("This file list is incomplete.")).toBeVisible();
  await userEvent.click(screen.getByRole("combobox", { name: "File location" }));
  await userEvent.click(await screen.findByRole("option", { name: "Agent files · Analyst" }));
  await waitFor(() =>
    expect(apiClient.get).toHaveBeenCalledWith("/sandbox-workspaces/a-space/files"),
  );
  await userEvent.click(await screen.findByRole("button", { name: /report.csv/ }));
  expect(await screen.findByText("agent-only preview")).toBeVisible();
  expect(apiClient.get).toHaveBeenCalledWith("/sandbox-workspaces/a-space/file?path=%2Freport.csv");
  expect(apiClient.get).not.toHaveBeenCalledWith("/conversations/c1/workspace");
});

it("unmounts a preview when its project disappears instead of opening the agent's copy", async () => {
  const agent = {
    kind: "agent" as const,
    workspace_id: "a-space",
    project_id: null,
    scope: "agent",
    backend: "state",
    owner_label: "Analyst",
  };
  const project = {
    kind: "project" as const,
    workspace_id: "p-space",
    project_id: "p1",
    scope: "project",
    backend: "state",
    owner_label: "Launch",
  };
  vi.mocked(readConversationWorkspaceOrigins).mockResolvedValue({
    default_origin: "project",
    default_workspace_id: "p-space",
    items: [agent, project],
    truncated: false,
  });
  vi.mocked(apiClient.get).mockResolvedValue(workspace());
  vi.mocked(apiClient.raw).mockResolvedValue(new Response("project-private preview"));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = (revision: number) => (
    <QueryClientProvider client={client}>
      <ChatWorkspaceProvider shared conversationId="c1">
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          revision={revision}
          attachments={[]}
        />
      </ChatWorkspaceProvider>
    </QueryClientProvider>
  );
  const rendered = render(view(0));
  await openPanel();
  await userEvent.click(await screen.findByRole("button", { name: /report.csv/ }));
  expect(await screen.findByText("project-private preview")).toBeVisible();
  vi.mocked(readConversationWorkspaceOrigins).mockResolvedValue({
    default_origin: "agent",
    default_workspace_id: "a-space",
    items: [agent],
    truncated: false,
  });
  rendered.rerender(view(1));
  expect(
    await screen.findByText("This file location is no longer available. Choose another location."),
  ).toBeVisible();
  expect(screen.queryByText("project-private preview")).toBeNull();
  const reads = vi.mocked(readConversationWorkspaceOrigins).mock.calls.length;
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(readConversationWorkspaceOrigins).toHaveBeenCalledTimes(reads + 1));
  expect(apiClient.get).not.toHaveBeenCalledWith("/sandbox-workspaces/a-space/files");
  expect(apiClient.get).not.toHaveBeenCalledWith("/conversations/c1/workspace");
});

it("labels files without an extension in an explicit workspace", async () => {
  vi.mocked(readConversationWorkspaceOrigins).mockResolvedValue({
    default_origin: "agent",
    default_workspace_id: "a-space",
    truncated: false,
    items: [
      {
        kind: "agent",
        workspace_id: "a-space",
        project_id: null,
        scope: "agent",
        backend: "state",
        owner_label: "Analyst",
      },
    ],
  });
  vi.mocked(apiClient.get).mockResolvedValue(
    workspace({ items: [{ path: "/README", size: null, is_dir: false, modified_at: null }] }),
  );
  draw(
    <WorkspaceFiles buttonSlot={document.body} conversationId="c1" revision={0} attachments={[]} />,
  );
  await openPanel();
  expect(await screen.findByRole("button", { name: /README/ })).toBeVisible();
});

it("closes a standalone files panel and returns focus to its own opener", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <WorkspaceFiles
        buttonSlot={document.body}
        conversationId="c1"
        revision={0}
        attachments={[]}
      />
    </QueryClientProvider>,
  );
  const opener = await screen.findByRole("button", { name: /^Show the files/ });
  await userEvent.click(opener);
  expect(screen.queryByRole("button", { name: "Expand workspace" })).toBeNull();
  await userEvent.click(await screen.findByRole("button", { name: "Close workspace" }));
  await waitFor(() => expect(opener).toHaveFocus());
  expect(screen.queryByRole("complementary", { name: "Files" })).not.toBeInTheDocument();
});

it("uses the shared workspace tab as its Files heading and keeps ownership visible", async () => {
  draw(
    <WorkspaceFiles buttonSlot={document.body} conversationId="c1" attachments={[]} revision={0} />,
  );
  await openPanel();
  const panel = screen.getByRole("complementary", { name: "Files" });
  expect(within(panel).getAllByText("Files")).toHaveLength(1);
  expect(within(panel).getByText(/This conversation/)).toBeVisible();
});

it("selects a newly created workspace after a terminal turn instead of reporting a revoked location", async () => {
  vi.mocked(apiClient.get).mockResolvedValue(
    workspace({ backend: "none", items: [], total: 0, bytes_total: 0 }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = (revision: number) => (
    <QueryClientProvider client={client}>
      <ChatWorkspaceProvider shared conversationId="c1">
        <WorkspaceFiles
          buttonSlot={document.body}
          conversationId="c1"
          revision={revision}
          attachments={[]}
        />
      </ChatWorkspaceProvider>
    </QueryClientProvider>
  );
  const rendered = render(view(0));
  await openPanel();
  expect(await screen.findByText(/keeps no files/)).toBeVisible();
  const origin: ConversationWorkspaceOrigin = {
    kind: "agent",
    workspace_id: "created-space",
    project_id: null,
    scope: "conversation",
    backend: "state",
    owner_label: "Analyst",
  };
  vi.mocked(readConversationWorkspaceOrigins).mockResolvedValue({
    default_origin: "agent",
    default_workspace_id: "created-space",
    items: [origin],
    truncated: false,
  });
  vi.mocked(apiClient.get).mockResolvedValue(workspace());
  rendered.rerender(view(1));
  expect(await screen.findByRole("button", { name: /report.csv/ })).toBeVisible();
  expect(screen.queryByRole("combobox", { name: "File location" })).toBeNull();
  expect(
    screen.queryByText("This file location is no longer available. Choose another location."),
  ).not.toBeInTheDocument();
  expect(apiClient.get).toHaveBeenCalledWith("/sandbox-workspaces/created-space/files");
});

it.each(["environment", "tool call"] as const)(
  "does not reopen an old attachment when a browser %s opens",
  async (source) => {
    const file = {
      id: "first",
      filename: "first.md",
      mime_type: "text/markdown",
      file_type: "text",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: true, text: async () => "Attached file" }),
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    function BrowserActivity() {
      const workspace = useRequiredChatWorkspace();
      return (
        <>
          <button
            onClick={() => {
              if (source === "environment") workspace.openEnvironment("browser");
              else useBrowserPanelStore.getState().open("new-browser-call");
            }}
          >
            Open browser activity
          </button>
          <output data-testid="active-workspace-panel">{workspace.activePanel}</output>
        </>
      );
    }
    render(
      <QueryClientProvider client={client}>
        <ChatWorkspaceProvider shared conversationId="c1" environmentPanels={["browser"]}>
          <BrowserActivity />
          <WorkspaceFiles
            buttonSlot={document.body}
            conversationId="c1"
            attachments={[file]}
            revision={0}
          />
        </ChatWorkspaceProvider>
      </QueryClientProvider>,
    );
    act(() => useFilePreviewStore.getState().open(file));
    expect(await screen.findByRole("heading", { name: "first.md" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Open browser activity" }));
    expect(screen.getByTestId("active-workspace-panel")).toHaveTextContent("browser");
    expect(screen.queryByRole("complementary", { name: "Files" })).toBeNull();
    // A new explicit attachment request still opens the retained reader.
    act(() => useFilePreviewStore.getState().open(file));
    expect(await screen.findByRole("heading", { name: "first.md" })).toBeVisible();
    expect(screen.getByTestId("active-workspace-panel")).toHaveTextContent("files");
    vi.unstubAllGlobals();
  },
);

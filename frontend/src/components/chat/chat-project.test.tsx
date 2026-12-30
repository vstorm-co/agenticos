import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { getProject } from "@/lib/projects-api";
import { useAgentSelectionStore, useConversationStore } from "@/stores";
import { act } from "@testing-library/react";
import { useWorkOnStore, type LocalTarget } from "@/stores/work-on-store";
import { ChatProjectPanel, ChatProjectPicker, useChatProject } from "./chat-project";

const desktop = vi.hoisted(() => ({ enabled: false, folder: null as LocalTarget | null }));
vi.mock("@/hooks/use-shell", () => ({
  useShell: () => (desktop.enabled ? { platform: "macos" } : null),
}));
vi.mock("@/hooks/use-project-folder", () => ({
  useProjectFolder: (id: string | null) => ({
    target: desktop.folder,
    available: true,
    scopeKey: id ? `alice:org:${id}` : null,
  }),
}));
vi.mock("next/navigation", () => ({
  redirect: vi.fn(),
  permanentRedirect: vi.fn(),
}));
vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn() } }));
vi.mock("@/lib/projects-api", async (original) => ({
  ...(await original<typeof import("@/lib/projects-api")>()),
  getProject: vi.fn(),
}));
vi.mock("@/components/projects/create-project-dialog", () => ({
  CreateProjectDialog: ({
    open,
    onOpenChange,
    onCreated,
  }: {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    onCreated: (project: { id: string; default_agent_id: string | null }) => void;
  }) =>
    open ? (
      <div>
        <button onClick={() => onCreated({ id: "p-new", default_agent_id: null })}>made</button>
        <button onClick={() => onOpenChange(false)}>dismiss</button>
      </div>
    ) : null,
}));
vi.mock("./project-panel", () => ({
  ProjectPanel: ({
    onPick,
    onCreate,
  }: {
    onPick: (project: { id: string; default_agent_id: string | null }) => void;
    onCreate: () => void;
  }) => (
    <div>
      <button onClick={() => onPick({ id: "p-2", default_agent_id: null })}>choose</button>
      <button onClick={onCreate}>new</button>
    </div>
  ),
}));
vi.mock("@/components/projects/project-picker-dialog", () => ({
  ProjectPickerDialog: ({
    open,
    onPick,
  }: {
    open: boolean;
    onPick: (project: { id: string; default_agent_id: string | null } | null) => void;
  }) =>
    open ? (
      <div>
        <button onClick={() => onPick({ id: "p-2", default_agent_id: "a-9" })}>pick</button>
        <button onClick={() => onPick({ id: "p-3", default_agent_id: null })}>pick bare</button>
        <button onClick={() => onPick(null)}>none</button>
      </div>
    ) : null,
}));

function Harness({
  conversationId,
  pickerOpen,
  enabled,
}: {
  conversationId: string | null;
  pickerOpen: boolean;
  enabled?: boolean;
}) {
  const project = useChatProject(conversationId, enabled);
  return (
    <>
      {project && <a href={`/projects/${project.id}`}>{project.name}</a>}
      <ChatProjectPicker open={pickerOpen ? "pick" : null} onOpenChange={vi.fn()} />
    </>
  );
}

function chip(conversationId: string | null, pickerOpen = false, enabled?: boolean) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Harness conversationId={conversationId} pickerOpen={pickerOpen} enabled={enabled} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  desktop.enabled = false;
  desktop.folder = null;
  useWorkOnStore.setState({ byConversation: {}, draft: null, draftProjectKey: null });
  useConversationStore.getState().setPendingProjectId(null);
  useAgentSelectionStore.getState().select(null);
  vi.mocked(getProject).mockImplementation(
    async (id) =>
      ({
        id,
        can_use: true,
        name: id === "p-1" ? "Launch" : "Treasury",
        default_agent_id: id === "p-1" ? "a-1" : null,
      }) as never,
  );
});

describe("useChatProject", () => {
  it("drops a selected project that cannot be read", async () => {
    vi.mocked(getProject).mockRejectedValue(new Error("Project not found"));
    useConversationStore.getState().setPendingProjectId("p-gone");
    chip(null);

    await waitFor(() => expect(useConversationStore.getState().pendingProjectId).toBeNull());
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("names the project a new chat will start in", async () => {
    useConversationStore.getState().setPendingProjectId("p-1");
    chip(null);
    expect(await screen.findByRole("link", { name: "Launch" })).toBeInTheDocument();
  });

  it("names nothing where a chat cannot be in a project", async () => {
    useConversationStore.getState().setPendingProjectId("p-1");
    chip(null, false, false);
    await waitFor(() => expect(getProject).not.toHaveBeenCalled());
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("names the project an existing chat is in", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ id: "c-1", project_id: "p-2" });
    chip("c-1");
    expect(await screen.findByRole("link", { name: "Treasury" })).toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledWith("/conversations/c-1/metadata");
    expect(apiClient.get).not.toHaveBeenCalledWith("/conversations/c-1");
  });

  it("shows nothing for a chat outside any project", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ id: "c-1" });
    const { container } = chip("c-1");
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    expect(container.querySelector("a")).toBeNull();
  });

  it("puts a picked project's default agent in charge, and a cleared pick ends it", async () => {
    chip(null, true);
    await userEvent.click(screen.getByRole("button", { name: "pick" }));
    expect(useConversationStore.getState().pendingProjectId).toBe("p-2");
    expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-9");

    await userEvent.click(screen.getByRole("button", { name: "pick bare" }));
    expect(useAgentSelectionStore.getState().selectedAgentId).toBe("a-9");
    await userEvent.click(screen.getByRole("button", { name: "none" }));
    expect(useConversationStore.getState().pendingProjectId).toBeNull();
  });
});

it("inherits the approved folder for a new desktop project chat and keeps a manual Cloud override", async () => {
  desktop.enabled = true;
  desktop.folder = { folder: "/approved/project", mode: "read_only" };
  useConversationStore.getState().setPendingProjectId("p-1");
  const view = chip(null, true);
  await waitFor(() => expect(useWorkOnStore.getState().targetFor(null)).toEqual(desktop.folder));
  act(() => useWorkOnStore.getState().set(null, null));
  await userEvent.click(screen.getByRole("button", { name: "pick bare" }));
  await waitFor(() => expect(useWorkOnStore.getState().draftProjectKey).toBe("alice:org:p-3"));
  expect(useWorkOnStore.getState().targetFor(null)).toEqual(desktop.folder);
  act(() => useWorkOnStore.getState().set(null, null));
  view.rerender(
    <QueryClientProvider client={new QueryClient()}>
      <Harness conversationId={null} pickerOpen={false} />
    </QueryClientProvider>,
  );
  await screen.findByRole("link");
  expect(useWorkOnStore.getState().targetFor(null)).toBeNull();
});
it("does not apply a computer's project folder in a browser or to an existing conversation", async () => {
  desktop.folder = { folder: "/approved", mode: "read_only" };
  useConversationStore.getState().setPendingProjectId("p-1");
  const view = chip(null);
  await screen.findByRole("link");
  expect(useWorkOnStore.getState().targetFor(null)).toBeNull();
  view.unmount();
  desktop.enabled = true;
  vi.mocked(apiClient.get).mockResolvedValue({ id: "c-existing", project_id: "p-1" });
  chip("c-existing");
  await screen.findByRole("link");
  expect(useWorkOnStore.getState().targetFor("c-existing")).toBeNull();
});

it("clears the inherited folder when a desktop draft has no project", async () => {
  desktop.enabled = true;
  useWorkOnStore.getState().applyProject("alice:org:p-old", { folder: "/old", mode: "read_only" });
  chip(null);
  await waitFor(() => expect(useWorkOnStore.getState().draftProjectKey).toBeNull());
  expect(useWorkOnStore.getState().targetFor(null)).toBeNull();
});

it("starts the chat in a project made from the composer", async () => {
  const onOpenChange = vi.fn();
  render(<ChatProjectPicker open="create" onOpenChange={onOpenChange} />);
  await userEvent.click(screen.getByRole("button", { name: "dismiss" }));
  expect(useConversationStore.getState().pendingProjectId).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "made" }));
  expect(useConversationStore.getState().pendingProjectId).toBe("p-new");
  expect(onOpenChange).toHaveBeenLastCalledWith(null);
});

it("closes the list beside the menu once a project is picked or a new one asked for", async () => {
  const onClose = vi.fn();
  const onCreate = vi.fn();
  render(<ChatProjectPanel onClose={onClose} onCreate={onCreate} />);
  await userEvent.click(screen.getByRole("button", { name: "choose" }));
  expect(useConversationStore.getState().pendingProjectId).toBe("p-2");
  expect(onClose).toHaveBeenCalledTimes(1);
  await userEvent.click(screen.getByRole("button", { name: "new" }));
  expect(onClose).toHaveBeenCalledTimes(2);
  expect(onCreate).toHaveBeenCalledOnce();
});

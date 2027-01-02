import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as layout from "@/hooks/use-phone-layout";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";

import { ApiError } from "@/lib/api-error";
import type { LocalTarget } from "@/lib/desktop/commands";
import type { Project } from "@/types/projects";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores/org-store";
import { Perm } from "@/types/permissions";
import { CreateProjectDialog } from "./create-project-dialog";
import { ProjectApps } from "./project-apps";
import { ProjectCard } from "./project-card";
import { ProjectChats } from "./project-chats";
import { ProjectFiles } from "./project-files";
import { ProjectPickerDialog } from "./project-picker-dialog";
import { ProjectSettings } from "./project-settings";

const nativeProject = vi.hoisted(() => ({
  enabled: false,
  target: null as LocalTarget | null,
  bind: vi.fn(),
}));
vi.mock("@/hooks/use-shell", () => ({
  useShell: () =>
    nativeProject.enabled
      ? { platform: "macos", window: "main", version: "0.2.0", vibrancy: false }
      : null,
}));
vi.mock("@/hooks/use-project-folder", () => ({
  useProjectFolder: () => ({
    available: nativeProject.enabled,
    target: nativeProject.target,
    bind: nativeProject.bind,
  }),
}));
vi.mock("./project-folder-choice", () => ({
  ProjectFolderChoice: ({ onChange }: { onChange: (target: LocalTarget | null) => void }) => (
    <>
      <button onClick={() => onChange({ folder: "/approved", mode: "read_only" })}>
        Approve folder
      </button>
      <button onClick={() => onChange(null)}>Disconnect folder</button>
    </>
  ),
}));
vi.mock("./project-folder-explorer", () => ({
  ProjectFolderExplorer: ({ root }: { root: string }) => <p>Local root: {root}</p>,
}));

const push = vi.fn();
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// Ola is available, Anna in focus, nobody else is known yet.
vi.mock("@/hooks/use-presence", () => ({
  usePresence: (userId: string) =>
    userId === "r-2"
      ? { user_id: userId, state: "available" }
      : userId === "r-0"
        ? { user_id: userId, state: "focus", until: "2026-12-09T14:00:00Z", text: null }
        : null,
}));

const agents = vi.fn(() => [
  {
    id: "a-1",
    slug: "writer",
    name: "Writer",
    can_run: true,
    current_version_id: "v-1",
    status: "published",
  },
  { id: "a-2", slug: "draft", name: "Draft", can_run: true, current_version_id: null },
]);
vi.mock("@/hooks", async (original) => ({
  ...(await original<typeof import("@/hooks")>()),
  useAgents: () => ({ agents: agents() }),
}));
const assistant = vi.fn((): { status: string; agent_id: string | null } | null => null);
vi.mock("@/hooks/use-assistant", () => ({ useAssistant: () => ({ assistant: assistant() }) }));

const projects = {
  create: { mutateAsync: vi.fn(), isPending: false },
  list: vi.fn((): Project[] => []),
  loading: false,
  query: vi.fn(),
  error: null as Error | null,
  refetch: vi.fn(),
};
const project = {
  moveWorkspace: { isPending: false, mutateAsync: vi.fn() },
  update: { mutateAsync: vi.fn(), isPending: false },
  remove: { mutateAsync: vi.fn(), isPending: false },
};
const files = {
  listing: vi.fn(),
  upload: { mutate: vi.fn(), isPending: false },
  addFolder: { mutateAsync: vi.fn(), isPending: false },
  move: { mutateAsync: vi.fn(), isPending: false },
  remove: { mutateAsync: vi.fn(), isPending: false },
};
const chats = vi.fn();
const artifacts = vi.fn();
const lastArtifactsQuery = () => artifacts.mock.calls.at(-1)?.[0];
vi.mock("@/hooks/use-artifacts", () => ({
  useArtifacts: (query: unknown) => artifacts(query),
}));
vi.mock("@/components/artifacts/artifact-card", () => ({
  ArtifactCard: ({ artifact }: { artifact: { title: string } }) => <p>{artifact.title}</p>,
}));
vi.mock("@/hooks/use-projects", () => ({
  useProjects: (query: unknown) => {
    projects.query(query);
    return {
      projects: projects.list(),
      isLoading: projects.loading,
      create: projects.create,
      error: projects.error,
      refetch: projects.refetch,
    };
  },
  useProject: () => project,
  useProjectFiles: () => ({
    files: files.listing(),
    isLoading: false,
    error: null,
    upload: files.upload,
    uploads: [],
    addFolder: files.addFolder,
    move: files.move,
    remove: files.remove,
  }),
  useProjectChats: () => chats(),
}));

function wrap(node: ReactNode, availableSandbox = false) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, ...(availableSandbox ? { staleTime: Infinity } : {}) },
    },
  });
  if (availableSandbox) {
    client.setQueryData(
      qk.organizations.permissions(useOrgStore.getState().activeOrgId ?? "current"),
      { permissions: [{ permission: Perm.connectionsView, scope: "org" }] },
    );
    client.setQueryData(qk.sandboxConnections.list(), [
      { id: "host", name: "Build host", kind: "docker", is_active: true, is_default: true },
    ]);
  }
  return render(node, {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
}

function aProject(overrides: Partial<Project> = {}): Project {
  return {
    id: "p-1",
    name: "Launch",
    description: "The October launch",
    instructions: "Be brief.",
    default_agent_id: null,
    default_agent_name: null,
    owner_user_id: "u-1",
    visibility: "private",
    backend: "service",
    runtime: null,
    chat_count: 2,
    last_active_at: null,
    shared_groups: [],
    can_use: true,
    can_edit: true,
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  projects.create.isPending = false;
  useUnsavedChangesStore.setState({ sources: {}, prompt: null, saving: false });
  project.update.mutateAsync.mockReset().mockResolvedValue(undefined);
  nativeProject.enabled = false;
  nativeProject.target = null;
  projects.list.mockReturnValue([]);
  projects.loading = false;
  projects.error = null;
  files.listing.mockReturnValue({
    scope: "project",
    backend: "service",
    owner_label: "This project",
    items: [{ path: "brief.md", size: 66, is_dir: false, modified_at: null }],
    total: 1,
    bytes_total: 0,
    unreadable_reason: null,
    truncated: false,
  });
  chats.mockReturnValue({ chats: [], total: 0, isLoading: false, error: null });
});

describe("ProjectCard", () => {
  it("names the departments on a phone link", ({ onTestFinished }) => {
    const phone = vi.spyOn(layout, "usePhoneLayout").mockReturnValue(true);
    onTestFinished(() => phone.mockRestore());
    wrap(<ProjectCard project={aProject({ shared_groups: ["HR", "Sales", "Finance"] })} />);
    const row = screen.getByRole("link", { name: /Launch/ });
    expect(row).toHaveAttribute("href", "/projects/p-1");
    expect(row).toHaveTextContent(/HR, Sales \+1/);
  });

  it("names the project and counts its chats", () => {
    wrap(
      <ProjectCard
        project={aProject({
          default_agent_name: "Writer",
          last_active_at: new Date().toISOString(),
        })}
      />,
    );
    expect(screen.getByRole("link")).toHaveAttribute("href", "/projects/p-1");
    expect(screen.getByText("L").closest("[aria-hidden]")).not.toBeNull();
    expect(screen.getByText("2 chats")).toBeInTheDocument();
    expect(screen.getByText(/^Active/)).toBeInTheDocument();
  });

  it("leaves out what a bare project does not have", () => {
    wrap(<ProjectCard project={aProject({ description: null, created_at: null })} />);
    expect(screen.queryByText(/Active/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Starts with/)).not.toBeInTheDocument();
  });
});

describe("CreateProjectDialog", () => {
  it("disables pending creation fields and dismissal", async () => {
    projects.create.isPending = true;
    const onOpenChange = vi.fn();
    wrap(<CreateProjectDialog open onOpenChange={onOpenChange} onCreated={vi.fn()} />);
    expect(screen.getByLabelText("Name")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Instructions and defaults" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Close" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it("guards a new project draft and resets it after an explicit discard", async () => {
    const onOpenChange = vi.fn();
    wrap(<CreateProjectDialog open onOpenChange={onOpenChange} onCreated={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Name"), "Mobile workspace");
    await userEvent.click(screen.getByRole("button", { name: "Instructions and defaults" }));
    await userEvent.type(screen.getByLabelText("Instructions"), "Keep the draft.");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await act(() => useUnsavedChangesStore.getState().answer("stay"));
    expect(screen.getByLabelText("Instructions")).toHaveValue("Keep the draft.");
    await userEvent.keyboard("{Escape}");
    await act(() => useUnsavedChangesStore.getState().answer("discard"));
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(screen.getByLabelText("Name")).toHaveValue("");
    expect(screen.getByLabelText("Instructions")).toHaveValue("");
  });

  it("clears a name refusal when the rejected value changes", async () => {
    projects.create.mutateAsync.mockRejectedValueOnce(
      new ApiError(409, "Name already used", {
        error: {
          code: "ALREADY_EXISTS",
          message: "Name already used",
          details: { name: "Mobile workspace" },
        },
      }),
    );
    wrap(<CreateProjectDialog open onOpenChange={vi.fn()} onCreated={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Name"), "Mobile workspace");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() =>
      expect(screen.getByLabelText("Name")).toHaveAttribute("aria-invalid", "true"),
    );
    await userEvent.type(screen.getByLabelText("Name"), " revised");
    expect(screen.getByLabelText("Name")).not.toHaveAttribute("aria-invalid", "true");
  });

  it("creates a private project with the agent chosen, and hands it back", async () => {
    const created = aProject();
    projects.create.mutateAsync.mockResolvedValue(created);
    const onCreated = vi.fn();
    wrap(<CreateProjectDialog open onOpenChange={vi.fn()} onCreated={onCreated} />);

    await userEvent.type(screen.getByLabelText("Name"), " Launch ");
    await userEvent.click(screen.getByRole("button", { name: "Instructions and defaults" }));
    await userEvent.type(screen.getByLabelText("Description"), "Q3");
    await userEvent.type(screen.getByLabelText("Instructions"), "Be brief.");
    await userEvent.click(screen.getByLabelText("Default agent"));
    // Only a published agent the reader may run is offered.
    expect(screen.queryByRole("option", { name: /Draft/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("option", { name: /Writer/ }));
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(projects.create.mutateAsync).toHaveBeenCalledWith({
      name: "Launch",
      description: "Q3",
      instructions: "Be brief.",
      default_agent_id: "a-1",
      backend: "auto",
      visibility: "private",
      group_ids: [],
      user_ids: [],
    });
    expect(onCreated).toHaveBeenCalledWith(created);
  });

  it("marks the field a refusal names, and toasts one that names none", async () => {
    projects.create.mutateAsync.mockRejectedValueOnce(
      new ApiError(422, "Bad", {
        error: {
          code: "VALIDATION_ERROR",
          message: "Bad",
          details: { fields: [{ field: "default_agent_id", message: "You cannot run it" }] },
        },
      }),
    );
    wrap(<CreateProjectDialog open onOpenChange={vi.fn()} onCreated={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Name"), "Launch");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByText("You cannot run it")).toBeVisible();
    expect(screen.getByRole("button", { name: "Instructions and defaults" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );

    projects.create.mutateAsync.mockRejectedValueOnce(new Error("down"));
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(toast.error).toHaveBeenCalled();
  });

  it("offers no assistant the organization switched off as a default", async () => {
    // Saving it is refused: a chat started with it would get no answer.
    assistant.mockReturnValue({ status: "disabled", agent_id: "a-1" });
    wrap(<CreateProjectDialog open onOpenChange={vi.fn()} onCreated={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Instructions and defaults" }));
    await userEvent.click(screen.getByLabelText("Default agent"));
    expect(screen.queryByRole("option", { name: /Writer/ })).toBeNull();
    assistant.mockReturnValue(null);
  });

  it("closes on cancel, and choosing no default agent sends none", async () => {
    const onOpenChange = vi.fn();
    wrap(<CreateProjectDialog open onOpenChange={onOpenChange} onCreated={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Instructions and defaults" }));
    await userEvent.click(screen.getByLabelText("Default agent"));
    await userEvent.click(screen.getByRole("option", { name: /Writer/ }));
    await userEvent.click(screen.getByLabelText("Default agent"));
    await userEvent.click(screen.getByRole("option", { name: /No default/ }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});

const KACPER = { user_id: "u-1", name: "Kacper", has_avatar: false, avatar_color: null };

describe("ProjectChats", () => {
  it("lists everybody's chats without duplicating the page header's new-chat action", () => {
    chats.mockReturnValue({
      chats: [
        {
          id: "c-1",
          title: "Press release",
          created_at: new Date().toISOString(),
          updated_at: null,
          agents: [{ id: "a-1", slug: "writer", name: "Writer", has_avatar: false }],
          owner: KACPER,
          seen_by: [],
          working: null,
          here: [],
        },
        {
          id: "c-2",
          title: "",
          created_at: new Date().toISOString(),
          updated_at: null,
          owner: null,
          seen_by: [],
          working: null,
          here: [],
        },
      ],
      total: 2,
      isLoading: false,
      error: null,
    });
    wrap(<ProjectChats project={aProject()} />);
    expect(screen.getByRole("link", { name: /Press release/ })).toHaveAttribute(
      "href",
      "/chat?id=c-1",
    );
    // As the users list: who started it sits under the title, and the row opens it.
    const row = screen.getByRole("row", { name: /Press release/ });
    expect(row).toHaveTextContent("Kacper");
    expect(within(row).queryByRole("button")).toBeNull();
    expect(screen.getByText("Untitled chat")).toBeInTheDocument();
    expect(screen.queryByText("2 chats")).not.toBeInTheDocument();
    const table = screen.getByRole("table");
    const frame = table.closest('[data-list-layout="panel"]');
    // Fills the page from md up; a phone scrolls the page, not the card.
    expect(frame?.parentElement).toHaveClass("md:flex-1", "md:min-h-0");
    expect(table.parentElement).not.toHaveClass("flex-1");

    expect(screen.queryByRole("link", { name: /New chat/ })).not.toBeInTheDocument();
  });

  it("opens a chat from its row, sorts by any column and marks one unread", async () => {
    const anna = { ...KACPER, user_id: "u-2", name: "Anna" };
    const chat = (id: string, title: string, owner: typeof KACPER | null, at: string) => ({
      id,
      title,
      created_at: at,
      updated_at: null,
      owner,
      seen_by: [],
      working: null,
      here: [],
    });
    chats.mockReturnValue({
      chats: [
        { ...chat("c-1", "Budget", KACPER, "2026-10-01T00:00:00Z"), unread: true },
        chat("c-2", "", null, "2026-10-03T00:00:00Z"),
        chat("c-3", "Agenda", anna, "2026-10-02T00:00:00Z"),
      ],
      total: 3,
      isLoading: false,
      error: null,
    });
    wrap(<ProjectChats project={aProject()} />);
    const order = () =>
      screen
        .getAllByRole("row")
        .slice(1)
        .map((row) => row.textContent ?? "");

    expect(screen.getByRole("status", { name: "New answer" })).toBeInTheDocument();
    // The title is a link of its own, so following it is not also a row click.
    await userEvent.click(screen.getByRole("link", { name: /Agenda/ }));
    expect(push).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("row", { name: /Budget/ }));
    expect(push).toHaveBeenCalledWith("/chat?id=c-1");

    for (const [column, one, other] of [
      ["Chat", "A to Z", "Z to A"],
      ["Last activity", "Newest first", "Oldest first"],
    ] as const) {
      const sortBy = async (name: string) => {
        await userEvent.click(screen.getByRole("button", { name: column }));
        await userEvent.click(screen.getByRole("menuitemcheckbox", { name }));
        await userEvent.keyboard("{Escape}");
        return order();
      };
      const once = await sortBy(one);
      expect(await sortBy(other)).not.toEqual(once);
    }
  });

  it("offers the next page while there is one", async () => {
    const loadMore = vi.fn();
    chats.mockReturnValue({
      chats: [
        {
          id: "c-1",
          title: "Budget",
          created_at: new Date().toISOString(),
          updated_at: null,
          owner: KACPER,
          seen_by: [],
          working: null,
          here: [],
        },
      ],
      total: 120,
      isLoading: false,
      error: null,
      hasMore: true,
      loadingMore: false,
      loadMore,
    });
    wrap(<ProjectChats project={aProject()} />);
    await userEvent.click(screen.getByRole("button", { name: "Show more chats" }));
    expect(loadMore).toHaveBeenCalled();
  });

  it("says who is at work in a chat, and who has seen it", () => {
    const reader = (name: string, id: string) => ({
      ...KACPER,
      user_id: id,
      name,
      read_at: new Date().toISOString(),
    });
    chats.mockReturnValue({
      chats: [
        {
          id: "c-1",
          title: "Budget",
          created_at: new Date().toISOString(),
          updated_at: null,
          running_since: new Date().toISOString(),
          owner: KACPER,
          working: { ...KACPER, user_id: "u-2", name: "Anna" },
          seen_by: ["Anna", "Kacper", "Ola", "Piotr", "Ewa"].map((name, i) =>
            reader(name, `r-${i}`),
          ),
          here: [],
        },
      ],
      total: 1,
      isLoading: false,
      error: null,
    });
    wrap(<ProjectChats project={aProject()} />);
    expect(screen.getByText("Anna is working")).toBeInTheDocument();
    // Three faces and a count, with every name in the label.
    expect(
      screen.getByRole("img", { name: "Seen by Anna, Kacper, Ola, Piotr, Ewa" }),
    ).toBeInTheDocument();
    expect(screen.getByText("+2")).toBeInTheDocument();
  });

  it("puts who is in a chat now first, each face with their presence", () => {
    const ola = { ...KACPER, user_id: "r-2", name: "Ola" };
    chats.mockReturnValue({
      chats: [
        {
          id: "c-1",
          title: "Budget",
          created_at: new Date().toISOString(),
          updated_at: null,
          owner: KACPER,
          working: null,
          seen_by: [
            { ...KACPER, user_id: "r-0", name: "Anna", read_at: new Date().toISOString() },
            { ...ola, read_at: new Date().toISOString() },
          ],
          // Ola is in it now; Zofia opened it so recently it has not counted yet.
          here: [ola, { ...KACPER, user_id: "u-9", name: "Zofia" }],
        },
      ],
      total: 1,
      isLoading: false,
      error: null,
    });
    wrap(<ProjectChats project={aProject()} />);
    const people = screen.getByRole("img", { name: /Here now: Ola, Zofia/ });
    expect(people).toHaveAccessibleName("Here now: Ola, Zofia\nSeen by Anna, Ola");
    // Three faces - Ola and Zofia, then Anna - each wearing what they are doing.
    expect(
      [...people.querySelectorAll("[data-presence]")].map((face) =>
        face.getAttribute("data-presence"),
      ),
    ).toEqual(["available", "unknown", "focus"]);
    expect(screen.queryByText(/^\+/)).not.toBeInTheDocument();
  });

  it("tells a reader who cannot chat that they can read, and offers no new chat", () => {
    wrap(<ProjectChats project={aProject({ can_use: false })} />);
    expect(screen.getByText(/but not chat in it/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /New chat/ })).not.toBeInTheDocument();
  });

  it("invites a first chat, and says when the list failed", () => {
    const { unmount } = wrap(<ProjectChats project={aProject()} />);
    expect(screen.getByText(/Start one/)).toBeInTheDocument();
    unmount();

    chats.mockReturnValue({ chats: [], total: 0, isLoading: false, error: new Error("down") });
    wrap(<ProjectChats project={aProject()} />);
    expect(screen.queryByText(/Start one/)).not.toBeInTheDocument();
  });

  it("holds its place while loading", () => {
    chats.mockReturnValue({ chats: [], total: 0, isLoading: true, error: null });
    wrap(<ProjectChats project={aProject()} />);
    expect(screen.queryByText(/Start one/)).not.toBeInTheDocument();
  });
});

describe("ProjectFiles", () => {
  /** Everything that adds to a project stands behind one button. */
  const add = async (item: string) => {
    await userEvent.click(screen.getByRole("button", { name: "Add files" }));
    await userEvent.click(screen.getByRole("menuitem", { name: item }));
  };

  it("makes a folder from the Add files menu", async () => {
    files.addFolder.mutateAsync.mockResolvedValue({ path: "phone" });
    wrap(<ProjectFiles project={aProject()} />);
    await add("New folder");
    await userEvent.type(screen.getByLabelText("Folder name"), "phone");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(files.addFolder.mutateAsync).toHaveBeenCalledWith("phone");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("opens the folder picker from the Add files menu", async () => {
    const { container } = wrap(<ProjectFiles project={aProject()} />);
    const picker = container.querySelector<HTMLInputElement>("input[webkitdirectory]");
    if (!picker) throw new Error("Expected the folder picker");
    const click = vi.spyOn(picker, "click");
    await add("Upload folder");
    expect(click).toHaveBeenCalledOnce();
  });

  it("uploads picked files and folders, and clears the picker for the next pick", async () => {
    const { container } = wrap(<ProjectFiles project={aProject()} />);
    const [filesInput, folderInput] =
      container.querySelectorAll<HTMLInputElement>("input[type=file]");
    const file = new File(["a"], "a.md");
    await userEvent.upload(filesInput as HTMLInputElement, file);
    expect(files.upload.mutate).toHaveBeenCalledWith({ files: [file], folder: "" });
    await userEvent.upload(folderInput as HTMLInputElement, file);
    expect(files.upload.mutate).toHaveBeenCalledTimes(2);
    fireEvent.drop(screen.getByRole("tree"), { dataTransfer: { types: ["Files"], files: [file] } });
    expect(files.upload.mutate).toHaveBeenCalledTimes(3);

    await add("Upload files");
  });

  it("ignores a picker closed with nothing chosen", async () => {
    const { container } = wrap(<ProjectFiles project={aProject()} />);
    const input = container.querySelector<HTMLInputElement>("input[type=file]") as HTMLInputElement;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    fireEvent.change(input, { target: { files: null } });
    expect(files.upload.mutate).not.toHaveBeenCalled();
  });

  it("makes a folder by name", async () => {
    files.addFolder.mutateAsync.mockResolvedValue({ path: "docs" });
    wrap(<ProjectFiles project={aProject()} />);
    await add("New folder");
    await userEvent.type(screen.getByLabelText("Folder name"), " docs ");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(files.addFolder.mutateAsync).toHaveBeenCalledWith("docs");
    await waitFor(() => expect(screen.queryByLabelText("Folder name")).not.toBeInTheDocument());
  });

  it("closes the folder dialog on cancel", async () => {
    wrap(<ProjectFiles project={aProject()} />);
    await add("New folder");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(files.addFolder.mutateAsync).not.toHaveBeenCalled();
  });

  it("removes a file once confirmed, and not before", async () => {
    files.remove.mutateAsync.mockResolvedValue(undefined);
    wrap(<ProjectFiles project={aProject()} />);
    await userEvent.click(screen.getByRole("button", { name: "Actions for brief.md" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    expect(screen.getByText("Remove brief.md?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(files.remove.mutateAsync).toHaveBeenCalledWith("brief.md");

    await userEvent.click(screen.getByRole("button", { name: "Actions for brief.md" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    await userEvent.keyboard("{Escape}");
    expect(files.remove.mutateAsync).toHaveBeenCalledTimes(1);
  });

  it("accepts a folder on an empty project and preserves all batches of nested entries", async () => {
    files.listing.mockReturnValue({ ...files.listing(), items: [], total: 0 });
    wrap(<ProjectFiles project={aProject()} />);
    const first = new File(["a"], "first.txt");
    const last = new File(["b"], "last.txt");
    const loose = new File(["c"], "loose.txt");
    const entry = (file: File) => ({
      isFile: true,
      isDirectory: false,
      name: file.name,
      file: (done: (value: File) => void) => done(file),
    });
    function directory(name: string, ...batches: object[][]) {
      return {
        isDirectory: true,
        name,
        createReader: () => ({
          readEntries: (done: (batch: object[]) => void) => done(batches.shift() ?? []),
        }),
      };
    }
    const root = directory("example", [entry(first)], [directory("nested", [entry(last)])]);
    const target = screen.getByText("Nothing in this project yet");
    const drop = (folder: object) =>
      fireEvent.drop(target, {
        dataTransfer: {
          types: ["Files"],
          files: [],
          items: [
            { kind: "file", webkitGetAsEntry: () => folder },
            { kind: "file", getAsFile: () => loose },
          ],
        },
      });
    drop(root);
    await waitFor(() =>
      expect(files.upload.mutate).toHaveBeenCalledExactlyOnceWith({
        folder: "",
        files: [
          { file: first, relativePath: "example/first.txt" },
          { file: last, relativePath: "example/nested/last.txt" },
          loose,
        ],
      }),
    );
    drop({
      isDirectory: true,
      createReader: () => ({
        readEntries: () => {
          throw new Error("unreadable");
        },
      }),
    });
    drop(directory("unsupported", [{ name: "unreadable", isDirectory: false, isFile: false }]));
    fireEvent.drop(target, {
      dataTransfer: {
        types: ["Files"],
        files: [],
        items: [
          { kind: "file", webkitGetAsEntry: () => directory("empty") },
          { kind: "file", getAsFile: () => null },
        ],
      },
    });
    fireEvent.drop(target, {
      dataTransfer: {
        types: ["Files"],
        files: [],
        items: [{ kind: "file", webkitGetAsEntry: () => directory("empty") }],
      },
    });
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(4));
    expect(files.upload.mutate).toHaveBeenCalledTimes(1);
  });

  it("opens an empty project on a place to drop its first files", async () => {
    files.listing.mockReturnValue({ ...files.listing(), items: [], total: 0 });
    wrap(<ProjectFiles project={aProject()} />);
    expect(screen.getByText("Nothing in this project yet")).toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Search every folder")).not.toBeInTheDocument();
    const picker = vi.spyOn(HTMLInputElement.prototype, "click").mockImplementation(() => {});
    await userEvent.click(screen.getByRole("button", { name: "Upload files" }));
    await userEvent.click(screen.getByRole("button", { name: "Upload folder" }));
    expect(picker).toHaveBeenCalledTimes(2);
    picker.mockRestore();
  });

  it("tells a reader of an empty project that files will appear", () => {
    files.listing.mockReturnValue({ ...files.listing(), items: [], total: 0 });
    wrap(<ProjectFiles project={aProject({ can_use: false })} />);
    expect(screen.getByText("Files added to the project will appear here.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Upload files" })).not.toBeInTheDocument();
  });

  it("puts its actions in the page's heading, and removes everything ticked at once", async () => {
    files.remove.mutateAsync.mockClear().mockResolvedValue(undefined);
    const listing = files.listing();
    files.listing.mockReturnValue({
      ...listing,
      items: [...listing.items, { ...listing.items[0], path: "plan.md" }],
      total: 2,
    });
    const heading = document.createElement("div");
    document.body.append(heading);
    wrap(<ProjectFiles project={aProject()} actionsSlot={heading} />);
    expect(within(heading).getByRole("button", { name: "Add files" })).toBeVisible();
    expect(within(heading).getByRole("group", { name: "Show files as" })).toBeVisible();
    const boxes = screen.getAllByRole("checkbox");
    await userEvent.click(boxes[1] as HTMLElement);
    await userEvent.click(boxes[2] as HTMLElement);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(files.remove.mutateAsync).not.toHaveBeenCalled();
    expect(screen.getByText("Remove the selected items (2)?")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(files.remove.mutateAsync).toHaveBeenCalledTimes(2));
    heading.remove();
  });

  it("offers no writes to a reader who cannot work in it", () => {
    wrap(<ProjectFiles project={aProject({ can_use: false })} />);
    expect(screen.queryByRole("button", { name: "Add files" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove brief.md" })).not.toBeInTheDocument();
  });
});

describe("ProjectApps", () => {
  it("lists the apps the project's chats published, and says when there are none", () => {
    artifacts.mockReturnValue({
      artifacts: [{ id: "art-1", title: "Q3 cash report", current_version: null }],
      isLoading: false,
      error: null,
    });
    const { unmount } = wrap(<ProjectApps project={aProject()} />);
    expect(screen.getByText("Q3 cash report")).toBeInTheDocument();
    expect(lastArtifactsQuery()).toMatchObject({ projectId: "p-1" });
    unmount();

    artifacts.mockReturnValue({ artifacts: [], isLoading: false, error: null });
    wrap(<ProjectApps project={aProject()} />);
    expect(screen.getByText("No apps made in this project yet")).toBeInTheDocument();
  });

  it("pages a project with more apps than one page holds", async () => {
    artifacts.mockReturnValue({
      artifacts: [{ id: "art-1", title: "Q3 cash report", current_version: null }],
      total: 120,
      isLoading: false,
      error: null,
    });
    wrap(<ProjectApps project={aProject()} />);
    expect(lastArtifactsQuery()).toMatchObject({ skip: 0, limit: 50 });

    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(lastArtifactsQuery()).toMatchObject({ skip: 50, limit: 50 });
  });

  it("holds its place while loading, and says when the list failed", () => {
    artifacts.mockReturnValue({ artifacts: [], isLoading: true, error: null });
    const { container, unmount } = wrap(<ProjectApps project={aProject()} />);
    expect(container.querySelector(".animate-pulse")).not.toBeNull();
    unmount();

    artifacts.mockReturnValue({ artifacts: [], isLoading: false, error: new Error("down") });
    wrap(<ProjectApps project={aProject()} />);
    expect(screen.getByText("Something went wrong")).toBeInTheDocument();
  });
});

describe("ProjectSettings", () => {
  it("groups instructions, details and one Save above the shared workspace", () => {
    wrap(<ProjectSettings project={aProject()} />);
    const group = screen.getByRole("group", { name: "Details" });
    expect(group).toContainElement(screen.getByLabelText("Instructions"));
    expect(group).toContainElement(screen.getByLabelText("Name"));
    expect(group).toContainElement(screen.getByRole("button", { name: "Save" }));
    const workspace = screen.getByText("Shared project workspace");
    expect(group).not.toContainElement(workspace);
    expect(
      group.compareDocumentPosition(workspace) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("marks project deletion and its confirmation red while keeping Cancel neutral", async () => {
    wrap(<ProjectSettings project={aProject()} />);
    const remove = screen.getByRole("button", { name: "Delete" });
    expect(remove).toHaveClass("bg-destructive", "text-destructive-foreground");
    await userEvent.click(remove);
    const buttons = screen.getAllByRole("button", { name: "Delete" });
    expect(buttons[buttons.length - 1]).toHaveClass("bg-destructive");
    expect(buttons[buttons.length - 1]).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).not.toHaveClass("bg-destructive");
    expect(project.remove.mutateAsync).not.toHaveBeenCalled();
  });

  it("saves what changed, trimmed", async () => {
    wrap(<ProjectSettings project={aProject()} />);
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();

    await userEvent.clear(screen.getByLabelText("Description"));
    await userEvent.type(screen.getByLabelText("Name"), " v2");
    await userEvent.type(screen.getByLabelText("Instructions"), " Cite.");
    await userEvent.click(screen.getByLabelText("Default agent"));
    await userEvent.click(screen.getByRole("option", { name: /Writer/ }));
    await userEvent.click(save);

    expect(project.update.mutateAsync).toHaveBeenCalledWith({
      name: "Launch v2",
      description: null,
      instructions: "Be brief. Cite.",
      default_agent_id: "a-1",
    });
  });

  it("leaves a default agent it did not change alone, even one it cannot see", async () => {
    wrap(<ProjectSettings project={aProject()} />);
    await userEvent.type(screen.getByLabelText("Instructions"), " Cite.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(project.update.mutateAsync).toHaveBeenCalledWith({
      name: "Launch",
      description: expect.anything(),
      instructions: "Be brief. Cite.",
    });
  });

  it("keeps a failed save in the editor and prevents leaving", async () => {
    project.update.mutateAsync.mockRejectedValue(new ApiError(503, "Unavailable"));
    wrap(<ProjectSettings project={aProject()} />);
    await userEvent.type(screen.getByLabelText("Instructions"), " Cite.");
    const proceed = vi.fn();
    act(() => useUnsavedChangesStore.getState().leave(proceed));
    await act(() => useUnsavedChangesStore.getState().answer("save"));
    expect(proceed).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Instructions")).toHaveValue("Be brief. Cite.");
    expect(Object.keys(useUnsavedChangesStore.getState().sources)).toHaveLength(1);
  });

  it("discards all pending project fields before leaving", async () => {
    wrap(<ProjectSettings project={aProject()} />);
    await userEvent.type(screen.getByLabelText("Instructions"), " Cite.");
    await userEvent.type(screen.getByLabelText("Name"), " changed");
    await userEvent.clear(screen.getByLabelText("Description"));
    const proceed = vi.fn();
    act(() => useUnsavedChangesStore.getState().leave(proceed));
    await act(() => useUnsavedChangesStore.getState().answer("discard"));
    expect(proceed).toHaveBeenCalledOnce();
    expect(screen.getByLabelText("Instructions")).toHaveValue("Be brief.");
    expect(screen.getByLabelText("Name")).toHaveValue("Launch");
    expect(screen.getByLabelText("Description")).toHaveValue("The October launch");
    expect(project.update.mutateAsync).not.toHaveBeenCalled();
  });

  it("deletes after the name is typed, and goes back to the list", async () => {
    project.remove.mutateAsync.mockResolvedValue(undefined);
    wrap(<ProjectSettings project={aProject({ description: null })} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    await userEvent.type(screen.getByRole("textbox", { name: /Launch/ }), "Launch");
    const confirms = screen.getAllByRole("button", { name: "Delete" });
    await userEvent.click(confirms[confirms.length - 1] as HTMLElement);
    expect(project.remove.mutateAsync).toHaveBeenCalled();
    await waitFor(() => expect(push).toHaveBeenCalledWith("/projects"));
  });

  it("shows a reader who may not change it the instructions, rendered and read-only", async () => {
    wrap(<ProjectSettings project={aProject({ can_edit: false })} />);
    // Opened on the preview, as somebody who may only read them reads them.
    expect(screen.getByRole("button", { name: "Source" })).toBeInTheDocument();
    // Looked up and asserted in one step: the markdown renderer replaces its
    // loading fallback's paragraph, so an element found earlier can be detached.
    await waitFor(() => expect(screen.getByText(/Be brief/)).toBeInTheDocument());
    expect(screen.queryByRole("textbox", { name: "Instructions" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });
});

describe("ProjectPickerDialog", () => {
  it("offers the projects the reader may work in, and no project", async () => {
    projects.list.mockReturnValue([
      aProject(),
      aProject({ id: "p-2", name: "Archive", can_use: false }),
      aProject({ id: "p-3", name: "Treasury", description: null, chat_count: 0 }),
    ]);
    const onPick = vi.fn();
    const onOpenChange = vi.fn();
    wrap(<ProjectPickerDialog open onOpenChange={onOpenChange} selectedId="p-1" onPick={onPick} />);
    expect(screen.queryByText("Archive")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Launch/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("No chats yet")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Treasury/ }));
    expect(onPick).toHaveBeenLastCalledWith(expect.objectContaining({ id: "p-3" }));
    await userEvent.click(screen.getByRole("button", { name: /No project/ }));
    expect(onPick).toHaveBeenLastCalledWith(null);
    expect(onOpenChange).toHaveBeenCalledWith(false);
    // Three rows need no search field, and on a phone it would raise the keyboard.
    expect(screen.queryByPlaceholderText("Search projects")).toBeNull();
  });

  it("asks for the projects only once it is open", () => {
    const { rerender } = wrap(
      <ProjectPickerDialog
        open={false}
        onOpenChange={vi.fn()}
        selectedId={null}
        onPick={vi.fn()}
      />,
    );
    expect(projects.query).toHaveBeenLastCalledWith(expect.objectContaining({ enabled: false }));

    rerender(
      <QueryClientProvider client={new QueryClient()}>
        <ProjectPickerDialog open onOpenChange={vi.fn()} selectedId={null} onPick={vi.fn()} />
      </QueryClientProvider>,
    );
    expect(projects.query).toHaveBeenLastCalledWith(expect.objectContaining({ enabled: true }));
  });

  it("holds a row while the list loads", () => {
    projects.loading = true;
    wrap(<ProjectPickerDialog open onOpenChange={vi.fn()} selectedId={null} onPick={vi.fn()} />);
    expect(screen.getByRole("button", { name: /No project/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });
  it("explains the project choice when no usable projects exist", () => {
    wrap(<ProjectPickerDialog open onOpenChange={vi.fn()} selectedId={null} onPick={vi.fn()} />);
    expect(screen.getByText(/Keep related chats, files and instructions/)).toBeVisible();
  });
  it("shows a failed read as an error with retry, not an empty project list", async () => {
    projects.error = new Error("Service unavailable");
    wrap(<ProjectPickerDialog open onOpenChange={vi.fn()} selectedId={null} onPick={vi.fn()} />);
    expect(screen.getByRole("alert")).toBeVisible();
    expect(screen.queryByText(/Keep related chats, files and instructions/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(projects.refetch).toHaveBeenCalled();
  });
  it("explains a search with no results and closes when opening project management", async () => {
    const onOpenChange = vi.fn();
    const many = Array.from({ length: 8 }, (_, index) =>
      aProject({ id: `p-${index}`, name: `Project ${index}` }),
    );
    projects.list.mockImplementation(() => {
      const [query] = projects.query.mock.lastCall ?? [];
      return (query as { search?: string } | undefined)?.search ? [] : many;
    });
    wrap(
      <ProjectPickerDialog open onOpenChange={onOpenChange} selectedId={null} onPick={vi.fn()} />,
    );
    await userEvent.type(screen.getByPlaceholderText("Search projects"), "missing");
    expect(await screen.findByText(/No available project matches this search/)).toBeVisible();
    const link = screen.getByRole("link", { name: "New or all projects" });
    expect(link).toHaveAttribute("href", "/projects");
    await userEvent.click(link);
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});

describe("native project folders", () => {
  it("binds an approved folder only after creating the project", async () => {
    nativeProject.enabled = true;
    projects.create.mutateAsync.mockResolvedValue(aProject());
    const created = vi.fn();
    wrap(<CreateProjectDialog open onOpenChange={vi.fn()} onCreated={created} />);
    await userEvent.type(screen.getByLabelText("Name"), "Local project");
    await userEvent.click(screen.getByRole("button", { name: "Computer" }));
    expect(screen.getByRole("button", { name: "Create" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Approve folder" }));
    expect(nativeProject.bind).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(created).toHaveBeenCalled());
    expect(nativeProject.bind).toHaveBeenCalledWith("p-1", {
      folder: "/approved",
      mode: "read_only",
    });
  });
  it("switches between approved local files and shared files", async () => {
    nativeProject.enabled = true;
    nativeProject.target = { folder: "/approved", mode: "read_only" };
    wrap(<ProjectFiles project={aProject()} />);
    expect(screen.getByText("Local root: /approved")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Shared project files" }));
    expect(screen.queryByText("Local root: /approved")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "This computer" }));
    expect(screen.getByText("Local root: /approved")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Folder settings" }));
    await userEvent.click(screen.getByRole("button", { name: "Disconnect folder" }));
    expect(nativeProject.bind).toHaveBeenLastCalledWith("p-1", null);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Folder settings" }));
    await userEvent.click(screen.getByRole("button", { name: "Approve folder" }));
    expect(nativeProject.bind).toHaveBeenLastCalledWith("p-1", nativeProject.target);
    expect(screen.getByText("Local root: /approved")).toBeInTheDocument();
  });
});

it("offers the project editor and wires a rename to the project's mutation", async () => {
  files.move.mutateAsync.mockResolvedValue({ path: "renamed.md" });
  wrap(<ProjectFiles project={aProject()} />);
  await userEvent.click(screen.getByRole("button", { name: "brief.md" }));
  expect(screen.getByRole("button", { name: "Edit file" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Actions for brief.md" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
  const input = screen.getByRole("textbox", { name: "Name" });
  await userEvent.clear(input);
  await userEvent.type(input, "renamed.md");
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await waitFor(() =>
    expect(files.move.mutateAsync).toHaveBeenCalledWith({
      source: "brief.md",
      destination: "renamed.md",
    }),
  );
});

it("defaults new projects to automatic selection, with a files-only fallback", async () => {
  projects.create.mutateAsync.mockResolvedValue(aProject({ backend: "state" }));
  wrap(<CreateProjectDialog open onOpenChange={vi.fn()} onCreated={vi.fn()} />, true);
  expect(screen.getByRole("combobox", { name: "Sandbox connection" })).toHaveTextContent(
    "Automatic",
  );
  await userEvent.type(screen.getByLabelText("Name"), "Notes");
  await userEvent.click(screen.getByRole("button", { name: "Create" }));
  expect(projects.create.mutateAsync).toHaveBeenCalledWith(
    expect.objectContaining({ backend: "auto", name: "Notes" }),
  );
});

it("keeps files readable and explains why changes pause during a workspace transfer", () => {
  wrap(
    <ProjectFiles
      project={aProject({
        workspace_move: {
          job_id: "j",
          status: "running",
          target_name: "Cloud",
          copied_files: 0,
          total_files: 1,
          copied_bytes: 0,
        },
      })}
    />,
  );
  expect(screen.getByRole("status")).toHaveTextContent(
    "New runs and file changes resume when the transfer finishes",
  );
  expect(screen.queryByRole("button", { name: "Add files" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "brief.md" })).toBeInTheDocument();
});

it("keeps shared files clear of native setup until Computer is selected", async () => {
  nativeProject.enabled = true;
  nativeProject.target = null;
  wrap(<ProjectFiles project={aProject()} />);
  expect(screen.getByRole("button", { name: "Shared project files" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(screen.queryByRole("button", { name: "Approve folder" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Add files" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "This computer" }));
  expect(screen.getByRole("button", { name: "Approve folder" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Add files" })).not.toBeInTheDocument();
  expect(screen.getByText(/To share a file, choose Shared project files/)).toBeVisible();
  expect(files.upload.mutate).not.toHaveBeenCalled();
});

it("binds a folder selected directly from the Computer files view", async () => {
  nativeProject.enabled = true;
  nativeProject.target = null;
  wrap(<ProjectFiles project={aProject()} />);
  await userEvent.click(screen.getByRole("button", { name: "This computer" }));
  await userEvent.click(screen.getByRole("button", { name: "Approve folder" }));
  expect(nativeProject.bind).toHaveBeenCalledWith("p-1", {
    folder: "/approved",
    mode: "read_only",
  });
});

it("restores a Computer choice that arrives after local preference hydration", () => {
  nativeProject.enabled = true;
  nativeProject.target = null;
  const client = new QueryClient();
  const node = () => (
    <QueryClientProvider client={client}>
      <ProjectFiles project={aProject()} />
    </QueryClientProvider>
  );
  const view = render(node());
  expect(screen.getByRole("button", { name: "Shared project files" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  nativeProject.target = { folder: "/approved", mode: "read_only" };
  view.rerender(node());
  expect(screen.getByRole("button", { name: "This computer" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(screen.getByText("Local root: /approved")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Approve folder" })).not.toBeInTheDocument();
});

it("does not submit a project twice when navigation also asks to save", async () => {
  const view = wrap(<CreateProjectDialog open onOpenChange={vi.fn()} onCreated={vi.fn()} />);
  await userEvent.type(screen.getByLabelText("Name"), "Pending workspace");
  projects.create.isPending = true;
  view.rerender(<CreateProjectDialog open onOpenChange={vi.fn()} onCreated={vi.fn()} />);
  const proceed = vi.fn();
  act(() => useUnsavedChangesStore.getState().leave(proceed));
  await act(() => useUnsavedChangesStore.getState().answer("save"));
  expect(projects.create.mutateAsync).not.toHaveBeenCalled();
  expect(proceed).not.toHaveBeenCalled();
});

it("creates a project without asking for instructions, while keeping optional setup available", async () => {
  projects.create.mutateAsync.mockResolvedValue(aProject());
  wrap(<CreateProjectDialog open onOpenChange={vi.fn()} onCreated={vi.fn()} />);
  expect(screen.queryByLabelText("Instructions")).toBeNull();
  const settings = screen.getByRole("button", { name: "Instructions and defaults" });
  expect(settings).toHaveAttribute("aria-expanded", "false");
  await userEvent.type(screen.getByLabelText("Name"), "A small project");
  await userEvent.click(screen.getByRole("button", { name: "Create" }));
  expect(projects.create.mutateAsync).toHaveBeenCalledWith(
    expect.objectContaining({ name: "A small project", instructions: "", visibility: "private" }),
  );
});

it.each(["auto", "service"])("retains an explicit %s project sandbox selection", async (choice) => {
  wrap(<CreateProjectDialog open onOpenChange={vi.fn()} onCreated={vi.fn()} />, true);
  await userEvent.type(screen.getByLabelText("Name"), "Build");
  await userEvent.click(screen.getByRole("combobox", { name: "Sandbox connection" }));
  await userEvent.click(
    screen.getByRole("option", { name: choice === "auto" ? /Automatic/ : /^Build host/ }),
  );
  await userEvent.click(screen.getByRole("button", { name: "Create" }));
  expect(projects.create.mutateAsync).toHaveBeenCalledWith(
    expect.objectContaining(
      choice === "auto"
        ? { backend: "auto" }
        : { backend: "service", sandbox_connection_id: "host" },
    ),
  );
  expect(screen.getByRole("combobox", { name: "Sandbox connection" })).toHaveTextContent(
    "Automatic",
  );
});

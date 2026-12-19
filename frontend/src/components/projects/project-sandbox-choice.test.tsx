import { useState } from "react";
import { ImportedProjectSandbox } from "@/components/portability/imported-project-sandbox";
import type { BundleResource } from "@/lib/portability-api";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectSandboxChoice, ProjectSandboxSummary } from "./project-sandbox-choice";
import { listSandboxConnections, readLocalSandboxService } from "@/lib/sandbox-connections-api";

vi.mock("@/lib/sandbox-connections-api", () => ({
  listSandboxConnections: vi.fn(),
  readLocalSandboxService: vi.fn(),
}));
const computer = vi.hoisted(() => ({ enabled: false, bind: vi.fn() }));
vi.mock("@/hooks/use-shell", () => ({
  useShell: () =>
    computer.enabled
      ? { platform: "macos", window: "main", version: "0.2.0", vibrancy: false }
      : null,
}));
vi.mock("@/hooks/use-project-folder", () => ({
  useProjectFolder: () => ({ target: null, available: computer.enabled, bind: computer.bind }),
}));
vi.mock("./project-folder-choice", () => ({
  ProjectFolderChoice: ({
    onChange,
  }: {
    onChange: (target: { folder: string; mode: "read_only" }) => void;
  }) => (
    <button onClick={() => onChange({ folder: "/approved", mode: "read_only" })}>
      Approve folder
    </button>
  ),
}));
const moveWorkspace = { isPending: false, mutateAsync: vi.fn() };
vi.mock("@/hooks/use-projects", () => ({
  useProject: () => ({ moveWorkspace, project: { ...project, backend: "state" } }),
}));
const project = {
  id: "p1",
  name: "Wiki",
  description: null,
  instructions: "",
  default_agent_id: null,
  default_agent_name: null,
  owner_user_id: null,
  visibility: "private" as const,
  chat_count: 0,
  last_active_at: null,
  shared_groups: [],
  can_use: true,
  can_edit: true,
  created_at: null,
  updated_at: null,
};
let allowed = true;
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => allowed }) }));
function Harness() {
  const [value, setValue] = useState("auto");
  return <ProjectSandboxChoice value={value} onChange={setValue} enabled />;
}
function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Harness />
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  vi.clearAllMocks();
  allowed = true;
  computer.enabled = false;
  vi.mocked(listSandboxConnections).mockResolvedValue([
    {
      id: "local",
      name: "Local sandbox",
      kind: "docker",
      is_default: true,
      is_active: true,
      base_url: null,
      secret_id: null,
      default_runtime: null,
      created_at: "2026-10-27",
      updated_at: null,
    },
    {
      id: "cloud",
      name: "Cloud sandbox",
      kind: "daytona",
      is_default: false,
      is_active: true,
      base_url: null,
      secret_id: null,
      default_runtime: null,
      created_at: "2026-10-27",
      updated_at: null,
    },
    {
      id: "off",
      name: "Offline host",
      kind: "docker",
      is_default: false,
      is_active: false,
      base_url: null,
      secret_id: null,
      default_runtime: null,
      created_at: "2026-10-27",
      updated_at: null,
    },
  ]);
});
it("offers active named sandbox connections and an explicit files-only mode", async () => {
  mount();
  await screen.findByText("Automatic · Local sandbox");
  await userEvent.click(screen.getByRole("combobox", { name: "Sandbox connection" }));
  expect(screen.queryByRole("option", { name: "Offline host" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("option", { name: "Cloud sandbox" }));
  expect(screen.getByRole("combobox")).toHaveTextContent("Cloud sandbox");
  await userEvent.click(screen.getByRole("button", { name: "Files" }));
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Computer" })).toBeDisabled();
  expect(screen.getAllByText(/cannot run code/).length).toBeGreaterThan(0);
});
it("keeps automatic and storage choices available without connection-list permission", async () => {
  allowed = false;
  mount();
  await userEvent.click(screen.getByRole("combobox"));
  expect(screen.getByRole("option", { name: "Automatic" })).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(screen.getByRole("button", { name: "Files" })).toBeEnabled();
  expect(listSandboxConnections).not.toHaveBeenCalled();
});
it("shows the Files fallback when automatic cannot register a host", async () => {
  vi.mocked(listSandboxConnections).mockResolvedValue([]);
  vi.mocked(readLocalSandboxService).mockResolvedValue({
    url: null,
    token_available: false,
    registered_connection_id: null,
  });
  mount();
  expect(await screen.findByText("Automatic · Files")).toBeVisible();
  expect(screen.getByText(/This project will use Files/)).toBeVisible();
});

it("reports a failed list rather than implying no sandbox exists", async () => {
  vi.mocked(listSandboxConnections).mockRejectedValue(new Error("offline"));
  mount();
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not load sandbox connections");
});
it("shows which shared sandbox a project actually uses and its runtime", async () => {
  const { rerender } = render(
    <ProjectSandboxSummary
      project={{
        ...project,
        backend: "service",
        sandbox_connection_name: "Local sandbox",
        runtime: "python",
      }}
    />,
  );
  expect(screen.getByText("Local sandbox")).toBeInTheDocument();
  expect(screen.getByText("python")).toBeInTheDocument();
  // What the shared workspace is waits behind the header's info mark.
  expect(screen.queryByText(/Your personal Computer selection is separate/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "More information" }));
  expect(await screen.findByText(/Your personal Computer selection is separate/)).toBeVisible();
  rerender(
    <ProjectSandboxSummary
      project={{ ...project, backend: "service", sandbox_connection_name: null, runtime: null }}
    />,
  );
  expect(screen.getByText("Configured sandbox")).toBeInTheDocument();
  rerender(<ProjectSandboxSummary project={{ ...project, backend: "state", runtime: null }} />);
  expect(screen.getByText("Stored files only")).toBeInTheDocument();
});

it("explains storage, shared access and code execution where the sandbox is chosen", async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ProjectSandboxSummary project={{ ...project, backend: "state", runtime: null }} />
    </QueryClientProvider>,
  );
  expect(screen.queryByText("How project files and code execution work")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Change sandbox" }));
  await userEvent.click(screen.getByText("How project files and code execution work"));
  expect(
    screen.getByRole("table", { name: "How project files and code execution work" }),
  ).toBeVisible();
  expect(screen.getByRole("rowheader", { name: "sandboxd" })).toBeVisible();
  expect(screen.getByText(/Existing tool approval requirements still apply/)).toBeVisible();
  expect(screen.getByText(/shared with everyone who can access this project/)).toBeVisible();
});

it("suggests the reviewed sandbox for a new copy and waits for confirmation", async () => {
  const resource: BundleResource = {
    key: "project/source",
    kind: "project",
    name: "Wiki",
    source_id: "source",
    source_parent_id: null,
    source_version: null,
    definition: { source_runtime: "python", sandbox_connection_id: "original" },
    included: ["definition"],
    references: [
      {
        path: ["sandbox_connection_id"],
        target: "sandbox_connection/original",
        is_key: false,
        destination_field: "id",
      },
    ],
  };
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const show = (reuse: boolean) => (
    <QueryClientProvider client={client}>
      <ImportedProjectSandbox
        resources={[resource]}
        receipt={{
          roots: { [resource.key]: "p1" },
          created: { [resource.key]: "p1" },
          reused: reuse ? { "sandbox_connection/original": "cloud" } : {},
          skipped: [],
        }}
      />
    </QueryClientProvider>
  );
  const { rerender } = render(show(false));
  expect(listSandboxConnections).not.toHaveBeenCalled();
  allowed = false;
  rerender(show(true));
  expect(listSandboxConnections).not.toHaveBeenCalled();
  allowed = true;
  rerender(show(true));
  expect(await screen.findByText(/The source used python/)).toBeVisible();
  expect(await screen.findByRole("combobox")).toHaveTextContent("Cloud sandbox");
  expect(moveWorkspace.mutateAsync).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Move project files" }));
  expect(moveWorkspace.mutateAsync).not.toHaveBeenCalled();
  const { within } = await import("@testing-library/react");
  await userEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", { name: "Move project files" }),
  );
  expect(moveWorkspace.mutateAsync).toHaveBeenCalledWith("cloud");
});

it("confirms an explicit destination before queuing an existing project's transfer", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ProjectSandboxSummary project={{ ...project, backend: "state", runtime: null }} />
    </QueryClientProvider>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Change sandbox" }));
  await userEvent.click(screen.getByRole("button", { name: "Container" }));
  await userEvent.click(await screen.findByRole("combobox"));
  await userEvent.click(await screen.findByRole("option", { name: "Cloud sandbox" }));
  expect(moveWorkspace.mutateAsync).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Move project files" }));
  const { within } = await import("@testing-library/react");
  await userEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", { name: "Move project files" }),
  );
  expect(moveWorkspace.mutateAsync).toHaveBeenCalledWith("cloud");
});

it("shows transfer progress and keeps the selected source while writes pause", () => {
  render(
    <ProjectSandboxSummary
      project={{
        ...project,
        backend: "service",
        runtime: null,
        sandbox_connection_name: "Local sandbox",
        workspace_move: {
          job_id: "j",
          status: "running",
          target_name: "Cloud sandbox",
          copied_files: 2,
          total_files: 5,
          copied_bytes: 20,
        },
      }}
    />,
  );
  expect(screen.getByText("Local sandbox")).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("2 of 5 files copied");
  expect(screen.queryByRole("button", { name: "Change sandbox" })).not.toBeInTheDocument();
});

it("preserves a failed transfer's source and gives viewers no edit control", () => {
  render(
    <ProjectSandboxSummary
      project={{
        ...project,
        can_edit: false,
        backend: "state",
        runtime: null,
        workspace_move: {
          job_id: "j",
          status: "dead",
          target_name: "Cloud",
          copied_files: 0,
          total_files: 5,
          copied_bytes: 0,
        },
      }}
    />,
  );
  expect(screen.getByRole("alert")).toHaveTextContent("previous workspace is still selected");
  expect(screen.queryByRole("button", { name: "Change sandbox" })).not.toBeInTheDocument();
});

it("acknowledges a verified activation and refuses moving to the already selected connection", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ProjectSandboxSummary
        project={{
          ...project,
          backend: "service",
          runtime: null,
          sandbox_connection_id: "cloud",
          sandbox_connection_name: "Cloud sandbox",
          workspace_move: {
            job_id: "j",
            status: "succeeded",
            target_name: "Cloud sandbox",
            copied_files: 5,
            total_files: 5,
            copied_bytes: 100,
          },
        }}
      />
    </QueryClientProvider>,
  );
  expect(screen.getByRole("status")).toHaveTextContent("new workspace activated");
  await userEvent.click(screen.getByRole("button", { name: "Change sandbox" }));
  expect(screen.getByRole("button", { name: "Move project files" })).toBeDisabled();
});

it("keeps the shared workspace separate from personal Computer connections", async () => {
  computer.enabled = true;
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ProjectSandboxSummary
        project={{
          ...project,
          backend: "state",
          sandbox_connection_id: null,
          sandbox_connection_name: null,
          runtime: null,
          workspace_move: null,
        }}
      />
    </QueryClientProvider>,
  );
  expect(screen.getByText("Shared project workspace")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Change sandbox" }));
  expect(screen.getByRole("button", { name: "Computer" })).toBeDisabled();
  expect(computer.bind).not.toHaveBeenCalled();
  expect(moveWorkspace.mutateAsync).not.toHaveBeenCalled();
});

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { trackingProject as project } from "@/test-utils/project-tracking";
import { Perm, type Permission } from "@/types/permissions";
import type { TaskBoard } from "@/lib/tasks-api";
import { ProjectTasks } from "./project-tasks";

const state = vi.hoisted(() => ({
  boards: [] as TaskBoard[],
  loading: false,
  error: null as Error | null,
  allowed: true,
  editTables: true,
  ensure: vi.fn(),
  ensureError: null as Error | null,
  idle: true,
  refetch: vi.fn(),
}));
vi.mock("@/hooks/use-durable-tasks", () => ({
  useDurableTasks: () => ({
    boards: {
      data: state.loading ? undefined : state.boards,
      isLoading: state.loading,
      error: state.error,
      refetch: state.refetch,
    },
    ensure: { mutate: state.ensure, isIdle: state.idle, error: state.ensureError },
  }),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    can: (p: Permission) => state.allowed && (p !== Perm.tablesEdit || state.editTables),
  }),
}));
vi.mock("@/components/tables/table-detail", () => ({
  TableDetail: ({ id, embedded }: { id: string; embedded?: boolean }) => (
    <p>{`table ${id}${embedded ? " embedded" : ""}`}</p>
  ),
}));

const board = (scopeId: string, tableId: string): TaskBoard => ({
  id: `board-${tableId}`,
  scope_kind: "project",
  scope_id: scopeId,
  scope_name: null,
  can_edit: true,
  table_id: tableId,
});

beforeEach(() => {
  state.boards = [];
  state.loading = false;
  state.error = null;
  state.allowed = true;
  state.editTables = true;
  state.ensure.mockReset();
  state.ensureError = null;
  state.idle = true;
  state.refetch.mockReset();
});

it("shows this project's own board in place, not another project's", () => {
  state.boards = [board("other", "t-other"), board(project.id, "t-mine")];
  render(<ProjectTasks project={project} />);
  expect(screen.getByText("table t-mine embedded")).toBeInTheDocument();
});

it("opens on empty lanes and starts the board for someone who may, once", () => {
  const usable = { ...project, can_use: true };
  const view = render(<ProjectTasks project={usable} />);
  expect(state.ensure).toHaveBeenCalledExactlyOnceWith({ kind: "project", id: project.id });
  expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
  expect(screen.queryByText("No tasks here yet")).toBeNull();
  state.idle = false;
  view.rerender(<ProjectTasks project={usable} />);
  expect(state.ensure).toHaveBeenCalledOnce();
});

it("says a board could not be started, and starts it again on request", async () => {
  state.idle = false;
  state.ensureError = new Error("Offline");
  render(<ProjectTasks project={{ ...project, can_use: true }} />);
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(state.ensure).toHaveBeenCalledExactlyOnceWith({ kind: "project", id: project.id });
});

it("offers no start to a reader who cannot create tables", () => {
  state.allowed = false;
  render(<ProjectTasks project={{ ...project, can_use: true }} />);
  expect(screen.getByText("No tasks here yet")).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  expect(state.ensure).not.toHaveBeenCalled();
});

it("retries a failed board lookup instead of calling the project empty", async () => {
  state.error = new Error("Offline");
  render(<ProjectTasks project={project} />);
  expect(screen.queryByText("No tasks here yet")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(state.refetch).toHaveBeenCalledOnce();
});

it("holds lanes in place while the boards load, neither empty nor a start", () => {
  state.loading = true;
  render(<ProjectTasks project={{ ...project, can_use: true }} />);
  const loading = screen.getByRole("status", { name: "Loading" });
  expect(loading.querySelectorAll(".grid-flow-col .w-80")).toHaveLength(6);
  expect(screen.queryByText("No tasks here yet")).not.toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  expect(state.ensure).not.toHaveBeenCalled();
});

it("keeps an existing board accessible when a table creator cannot edit tasks", () => {
  state.editTables = false;
  const view = render(<ProjectTasks project={project} />);
  expect(state.ensure).not.toHaveBeenCalled();
  state.boards = [{ ...board(project.id, "existing"), can_edit: false }];
  view.rerender(<ProjectTasks project={project} />);
  expect(screen.getByText("table existing embedded")).toBeVisible();
});

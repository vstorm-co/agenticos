import { beforeEach, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ProjectFilter } from "./project-filter";
import type { Project } from "@/types/projects";

const state = vi.hoisted(() => ({
  can: true,
  phone: false,
  project: null as { name: string } | null,
  projects: [
    { id: "p", name: "Launch", can_use: true },
    { id: "r", name: "Archive", can_use: false },
  ],
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => state.can }) }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => state.phone }));
vi.mock("@/hooks/use-projects", () => ({
  useProject: () => ({ project: state.project }),
  useProjects: () => ({ projects: state.projects, isLoading: false, error: null }),
}));
vi.mock("./project-picker-dialog", () => ({
  ProjectPickerDialog: ({
    open,
    onPick,
  }: {
    open: boolean;
    onPick: (project: Project | null) => void;
  }) => open && <button onClick={() => onPick({ id: "p" } as Project)}>Pick in the sheet</button>,
}));

beforeEach(() => Object.assign(state, { can: true, phone: false, project: null }));

const row = () => screen.getByRole("button", { name: "Project" });

it("is hidden without project-list permission", () => {
  state.can = false;
  const { container } = render(<ProjectFilter value={null} onChange={vi.fn()} />);
  expect(container).toBeEmptyDOMElement();
});

it("picks a project beside the row, a read-only one too, and offers no new one", async () => {
  const change = vi.fn();
  render(<ProjectFilter value={null} onChange={change} />);
  expect(row()).toHaveTextContent("All");
  await userEvent.click(row());
  expect(screen.queryByRole("button", { name: "New project" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /Archive/ }));
  expect(change).toHaveBeenCalledWith("r");
  expect(screen.queryByRole("button", { name: /Launch/ })).toBeNull();
});

it("shows the picked project's name and goes back to all of them", async () => {
  const change = vi.fn();
  const { rerender } = render(<ProjectFilter value="p" onChange={change} />);
  expect(row()).toHaveTextContent("Project");
  state.project = { name: "Launch" };
  rerender(<ProjectFilter value="p" onChange={change} />);
  expect(row()).toHaveTextContent("Launch");
  await userEvent.click(row());
  await userEvent.click(screen.getByRole("button", { name: "All" }));
  expect(change).toHaveBeenCalledWith(null);
});

it("opens the full picker on a phone", async () => {
  state.phone = true;
  const change = vi.fn();
  render(<ProjectFilter value={null} onChange={change} />);
  await userEvent.click(row());
  await userEvent.click(screen.getByRole("button", { name: "Pick in the sheet" }));
  expect(change).toHaveBeenCalledWith("p");
});

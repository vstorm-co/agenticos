import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { ProjectPanel } from "./project-panel";

const state = vi.hoisted(() => ({
  projects: [] as { id: string; name: string; can_use: boolean }[],
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
  canCreate: true,
}));
vi.mock("@/hooks/use-projects", () => ({
  useProjects: ({ search }: { search: string }) => ({
    ...state,
    projects: state.projects.filter((project) => project.name.includes(search)),
  }),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => state.canCreate }),
}));

beforeEach(() => {
  Object.assign(state, {
    projects: [
      { id: "p-1", name: "Launch", can_use: true },
      { id: "p-2", name: "Archive", can_use: false },
    ],
    isLoading: false,
    error: null,
    canCreate: true,
  });
});

function panel(selectedId: string | null = null) {
  const onPick = vi.fn();
  const onCreate = vi.fn();
  render(<ProjectPanel selectedId={selectedId} onPick={onPick} onCreate={onCreate} />);
  return { onPick, onCreate };
}

it("offers only projects the reader may work in, and a new one", async () => {
  const { onPick, onCreate } = panel();
  expect(screen.queryByText("Archive")).toBeNull();
  expect(screen.queryByRole("button", { name: "No project" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /Launch/ }));
  expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: "p-1" }));
  await userEvent.click(screen.getByRole("button", { name: "New project" }));
  expect(onCreate).toHaveBeenCalledOnce();
});

it("leaves the picked project again", async () => {
  const { onPick } = panel("p-1");
  expect(screen.getByRole("button", { name: /Launch/ })).toHaveAttribute("aria-pressed", "true");
  await userEvent.click(screen.getByRole("button", { name: "No project" }));
  expect(onPick).toHaveBeenCalledWith(null);
});

it("tells a search with no match from having no projects", async () => {
  panel();
  await userEvent.type(screen.getByRole("textbox", { name: "Search projects" }), "zzz");
  expect(await screen.findByText("No projects match")).toBeVisible();
});

it("hides creating from somebody who may not", () => {
  state.projects = [];
  state.canCreate = false;
  panel();
  expect(screen.getByText("No projects yet")).toBeVisible();
  expect(screen.queryByRole("button", { name: "New project" })).toBeNull();
});

it("holds the rows while loading and offers a retry after a failed read", async () => {
  state.isLoading = true;
  const { unmount } = render(
    <ProjectPanel selectedId={null} onPick={vi.fn()} onCreate={vi.fn()} />,
  );
  expect(screen.queryByText("No projects yet")).toBeNull();
  unmount();
  state.isLoading = false;
  state.error = new Error("down");
  panel();
  expect(screen.getByRole("alert")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.refetch).toHaveBeenCalledOnce();
});

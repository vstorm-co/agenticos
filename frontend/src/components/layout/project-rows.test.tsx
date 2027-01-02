import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { NewProjectButton, ProjectRows } from "./project-rows";

const can = vi.fn<(permission: string) => boolean>();
vi.mock("next/navigation", () => ({ usePathname: () => "/chat" }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can }) }));
vi.mock("@/hooks/use-projects", () => ({
  useProjects: () => ({ projects: [{ id: "sales", name: "Sales" }] }),
}));
beforeEach(() => can.mockReturnValue(true));

it("opens a recent project and closes mobile navigation", () => {
  const navigate = vi.fn();
  render(<ProjectRows onNavigate={navigate} />);
  const link = screen.getByRole("link", { name: "Sales" });
  expect(link).toHaveAttribute("href", "/projects/sales");
  fireEvent.click(link);
  expect(navigate).toHaveBeenCalledOnce();
});

it("starts a project from the heading, only for a role that may create one", () => {
  const { rerender } = render(<NewProjectButton />);
  expect(screen.getByRole("link", { name: "New project" })).toHaveAttribute(
    "href",
    "/projects?new=1",
  );
  can.mockReturnValue(false);
  rerender(<NewProjectButton key="reader" />);
  expect(screen.queryByRole("link")).toBeNull();
});

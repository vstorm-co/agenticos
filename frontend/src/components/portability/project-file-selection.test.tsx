import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { ProjectFileSelection } from "./project-file-selection";

const { listing } = vi.hoisted(() => ({ listing: vi.fn() }));
vi.mock("@/hooks/use-projects", () => ({ useProjectFiles: listing }));

it("withholds choices until the complete list is readable", () => {
  const change = vi.fn();
  const picker = () => (
    <ProjectFileSelection projectId="p1" selected={[]} busy={false} onChange={change} />
  );
  listing.mockReturnValue({ isLoading: true });
  const { rerender } = render(picker());
  expect(screen.getByRole("status")).toBeVisible();
  for (const files of [{ truncated: true }, { unreadable_reason: "offline" }]) {
    listing.mockReturnValue({
      files: { ...files, items: [{ path: "partial.txt", is_dir: false }] },
    });
    rerender(picker());
    expect(screen.getByRole("alert")).toBeVisible();
    expect(screen.queryByRole("checkbox")).toBeNull();
  }
  listing.mockReturnValue({ files: { items: [] } });
  rerender(picker());
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByRole("group")).toBeNull();
  expect(change).not.toHaveBeenCalled();
});

it("removes one file without clearing the other selections", async () => {
  const change = vi.fn();
  const selected = ["one.txt", "two.txt"];
  listing.mockReturnValue({ files: { items: selected.map((path) => ({ path, is_dir: false })) } });
  render(
    <ProjectFileSelection projectId="p1" selected={selected} busy={false} onChange={change} />,
  );
  await userEvent.click(screen.getByRole("checkbox", { name: "one.txt" }));
  expect(change).toHaveBeenCalledWith(["two.txt"]);
});

import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ThumbGrid } from "./thumb-grid";

const allowed = vi.hoisted(() => ({ value: true }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => allowed.value }),
}));

const thumbs = (count: number) =>
  Array.from({ length: count }, (_, index) => ({
    id: `${index}`,
    href: `/apps/${index}`,
    title: `App ${index}`,
    tint: "",
    picture: null,
  }));

it("shows a row of pictures, and offers the next one in the last place", () => {
  allowed.value = true;
  const { rerender } = render(<ThumbGrid thumbs={thumbs(1)} next="artifacts" />);
  expect(screen.getByRole("link", { name: "App 0" })).toHaveAttribute("href", "/apps/0");
  expect(screen.getAllByRole("link")).toHaveLength(2);

  rerender(<ThumbGrid thumbs={thumbs(5)} next="artifacts" />);
  expect(screen.getAllByRole("link", { name: /App/ })).toHaveLength(3);
  expect(screen.getAllByRole("link")).toHaveLength(3);
});

it("offers nothing to a reader who may not make one", () => {
  allowed.value = false;
  render(<ThumbGrid thumbs={thumbs(1)} next="artifacts" />);
  expect(screen.getAllByRole("link")).toHaveLength(1);
});

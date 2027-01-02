import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { SplitList } from "./split-list";

const PARTS = [
  { id: "a", label: "Atlas", value: 6, color: "red", icon: <i data-testid="face" /> },
  { id: "b", label: "Nora", value: 2, color: "blue", display: "$2" },
  { id: "c", label: "Theo", value: 0, color: "green" },
];
const block = (container: HTMLElement, index: number) =>
  container.querySelectorAll<HTMLElement>("[data-split-block]")[index]!;
const line = (name: string) => screen.getByText(name).closest("li")!;

it("cuts one bar into a block for each part that has something in it", () => {
  const { container } = render(<SplitList parts={PARTS} />);
  expect(container.querySelectorAll("[data-split-block]")).toHaveLength(2);
  expect(screen.getByText("$2")).toBeVisible();
  // Once on the block, once beside the name.
  expect(screen.getAllByTestId("face")).toHaveLength(2);
});

it("widens the block pointed at, and stands the others back", () => {
  const { container } = render(<SplitList parts={PARTS} />);
  fireEvent.pointerEnter(line("Nora"));
  expect(block(container, 1)).toHaveAttribute("data-active");
  expect(block(container, 1).style.flexGrow).toBe("0.4");
  expect(line("Atlas")).toHaveAttribute("data-quiet");
  fireEvent.pointerLeave(line("Nora"));
  expect(line("Atlas")).not.toHaveAttribute("data-quiet");
});

it("holds a tapped block until it is tapped again", () => {
  const { container } = render(<SplitList parts={PARTS} />);
  fireEvent.click(block(container, 0));
  expect(line("Atlas")).toHaveAttribute("data-active");
  fireEvent.click(block(container, 0));
  expect(line("Atlas")).not.toHaveAttribute("data-active");
});

it("reads nothing as nothing", () => {
  const { container } = render(<SplitList parts={[PARTS[2]!]} />);
  expect(container.querySelector("[data-split-block]")).toBeNull();
  expect(screen.getByText("0%")).toBeInTheDocument();
});

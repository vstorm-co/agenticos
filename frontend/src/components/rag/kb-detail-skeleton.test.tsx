import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { KBDetailSkeleton } from "./kb-detail-skeleton";

it("reserves the actual document columns and shared loading rows", () => {
  const { container } = render(<KBDetailSkeleton showGaps />);
  expect(container.firstChild).toHaveAttribute("aria-busy", "true");
  expect(screen.getByRole("columnheader", { name: "Name", hidden: true })).toBeInTheDocument();
  // Shown only once a document names its parser, so it is not promised.
  expect(screen.queryByRole("columnheader", { name: "Parsed with", hidden: true })).toBeNull();
  expect(screen.getByRole("columnheader", { name: "Status", hidden: true })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Upload/, hidden: true })).not.toBeInTheDocument();
});

it("does not promise document rows when opening another collection tab", () => {
  render(<KBDetailSkeleton tab="sync" />);
  expect(screen.queryByRole("table", { hidden: true })).not.toBeInTheDocument();
});

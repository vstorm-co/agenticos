import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { NodeRunStatusLabel } from "./run-status";

describe("NodeRunStatusLabel", () => {
  it("reads Reused or Pinned for a stand-in, never Running", () => {
    const { rerender } = render(<NodeRunStatusLabel status="running" standIn="reused" />);
    expect(screen.getByText("Reused")).toBeInTheDocument();
    expect(screen.queryByText("Running")).toBeNull();
    rerender(<NodeRunStatusLabel status="succeeded" standIn="pinned" />);
    expect(screen.getByText("Pinned")).toBeInTheDocument();
  });

  it("reads a step that ran, or a row without the field, as before", () => {
    const { rerender } = render(<NodeRunStatusLabel status="running" standIn={null} />);
    expect(screen.getByText("Running")).toBeInTheDocument();
    rerender(<NodeRunStatusLabel status="succeeded" />);
    expect(screen.getByText("Done")).toBeInTheDocument();
  });

  it("reads a switched-off step as switched off whatever its row says", () => {
    render(<NodeRunStatusLabel status="running" standIn="reused" switchedOff />);
    expect(screen.getByText("Switched off")).toBeInTheDocument();
  });

  it("reads a stand-in that failed as failed", () => {
    render(<NodeRunStatusLabel status="failed" standIn="reused" />);
    expect(screen.getByText("Failed")).toBeInTheDocument();
  });
});

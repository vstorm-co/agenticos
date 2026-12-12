import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { CellMeta } from "@/types/tables";

import { CellFillBadge } from "./cell-fill-badge";

function meta(overrides: Partial<CellMeta> = {}): CellMeta {
  return {
    state: "filled",
    agent_id: "a1",
    run_id: "r1",
    fill_id: "f1",
    sources: [],
    note: null,
    filled_at: "2026-12-09T10:00:00Z",
    ...overrides,
  };
}

describe("CellFillBadge", () => {
  it("opens on the agent's sources and its run", async () => {
    render(
      <CellFillBadge
        meta={meta({
          sources: [
            { title: "Acme about", url: "https://acme.example/about" },
            { title: "", url: "https://news.example/acme" },
          ],
        })}
      />,
    );
    const mark = screen.getByRole("button", { name: "Filled by an agent" });
    expect(mark).toHaveTextContent("2");
    await userEvent.click(mark);
    const named = screen.getByRole("link", { name: "Acme about" });
    expect(named).toHaveAttribute("href", "https://acme.example/about");
    expect(named).toHaveAttribute("rel", "noopener noreferrer nofollow");
    // A source with no title reads as its address.
    expect(screen.getByRole("link", { name: "https://news.example/acme" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the run" })).toHaveAttribute(
      "href",
      "/runs?run=r1",
    );
  });

  it("says why a cell needs review, and that it has no sources", async () => {
    render(<CellFillBadge meta={meta({ state: "needs_review", note: "Two cities found." })} />);
    await userEvent.click(screen.getByRole("button", { name: "Needs review" }));
    expect(screen.getByText("Two cities found.")).toBeInTheDocument();
    expect(screen.getByText("No sources given.")).toBeInTheDocument();
  });

  it("marks a cell the agent could not fill, with no run to open", async () => {
    render(<CellFillBadge meta={meta({ state: "failed", run_id: null })} />);
    await userEvent.click(
      screen.getByRole("button", { name: "The agent could not fill this cell" }),
    );
    expect(screen.queryByRole("link", { name: "Open the run" })).not.toBeInTheDocument();
  });
});

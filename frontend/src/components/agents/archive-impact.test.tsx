import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { ArchiveImpact } from "@/types/agent-archive";
import { ArchiveImpactLine } from "./archive-impact";

const state = vi.hoisted(() => ({ impact: null as ArchiveImpact | null, failed: false }));
vi.mock("@/hooks/use-agent-archive", () => ({
  useArchiveImpact: () => ({ impact: state.impact, failed: state.failed }),
}));

const counts = (values: Partial<ArchiveImpact["counts"]>): ArchiveImpact["counts"] => ({
  routine: 0,
  watch: 0,
  eval_suite: 0,
  exposure: 0,
  embed: 0,
  task: 0,
  ...values,
});

it("names what the archive will stop, and says nothing while loading or when nothing runs", () => {
  const { container, rerender } = render(<ArchiveImpactLine agentId="a1" />);
  expect(container).toBeEmptyDOMElement();

  state.impact = {
    counts: counts({}),
    items: [],
    others_watches: 0,
    hidden_tasks: 0,
    delegators: [],
    hidden_delegators: 0,
  };
  rerender(<ArchiveImpactLine agentId="a1" />);
  expect(container).toBeEmptyDOMElement();

  state.impact = {
    counts: counts({ routine: 3, eval_suite: 1, embed: 1, task: 2 }),
    items: [],
    others_watches: 0,
    hidden_tasks: 0,
    delegators: [],
    hidden_delegators: 0,
  };
  rerender(<ArchiveImpactLine agentId="a1" />);
  expect(
    screen.getByText("Also stops 3 routines, 1 eval suite, 1 embed, and 2 planned tasks."),
  ).toBeVisible();
  expect(screen.queryByRole("list")).toBeNull();
});

it("names each item it will stop under the counts, routines first", () => {
  state.failed = false;
  state.impact = {
    counts: counts({ routine: 1, eval_suite: 1, watch: 2 }),
    items: [
      { kind: "eval_suite", id: "s1", name: "Regression suite", table_id: null },
      { kind: "routine", id: "r1", name: "Weekly report", table_id: null },
      { kind: "watch", id: "w1", name: "Inbox watch", table_id: null },
    ],
    others_watches: 1,
    hidden_tasks: 0,
    delegators: [],
    hidden_delegators: 0,
  };
  render(<ArchiveImpactLine agentId="a1" />);

  const names = screen.getAllByRole("listitem").map((item) => item.textContent);
  expect(names).toEqual(["Weekly report", "Inbox watch", "Regression suite"]);
});

it("says when what the archive would stop could not be read", () => {
  state.impact = null;
  state.failed = true;
  render(<ArchiveImpactLine agentId="a1" />);

  expect(
    screen.getByText("Could not read what archiving would stop. Close this and try again."),
  ).toBeVisible();
});

it("links the agents that delegate to it and counts the ones the reader cannot see", () => {
  state.failed = false;
  state.impact = {
    counts: counts({}),
    items: [],
    others_watches: 0,
    hidden_tasks: 0,
    delegators: [
      { id: "lead", name: "Lead" },
      { id: "triage", name: "Triage" },
    ],
    hidden_delegators: 1,
  };
  const { container, rerender } = render(<ArchiveImpactLine agentId="a1" />);

  expect(container).toHaveTextContent(
    "Agents that delegate to it: Lead and Triage and 1 more you cannot see. Their runs fail while it is archived.",
  );
  expect(screen.getByRole("link", { name: "Lead" })).toHaveAttribute("href", "/agents/lead");
  expect(screen.getByRole("link", { name: "Triage" })).toHaveAttribute("href", "/agents/triage");

  state.impact = { ...state.impact, delegators: [], hidden_delegators: 2 };
  rerender(<ArchiveImpactLine agentId="a1" />);
  expect(container).toHaveTextContent(
    "2 agents you cannot see delegate to it. Their runs fail while it is archived.",
  );
  expect(screen.queryByRole("link")).toBeNull();
});

import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { ArchiveImpact } from "@/types/agent-archive";
import { ArchiveImpactLine } from "./archive-impact";

const state = vi.hoisted(() => ({ impact: null as ArchiveImpact | null }));
vi.mock("@/hooks/use-agent-archive", () => ({
  useArchiveImpact: () => ({ impact: state.impact, isLoading: false }),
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

  state.impact = { counts: counts({}), items: [], others_watches: 0, hidden_tasks: 0 };
  rerender(<ArchiveImpactLine agentId="a1" />);
  expect(container).toBeEmptyDOMElement();

  state.impact = {
    counts: counts({ routine: 3, eval_suite: 1, embed: 1, task: 2 }),
    items: [],
    others_watches: 0,
    hidden_tasks: 0,
  };
  rerender(<ArchiveImpactLine agentId="a1" />);
  expect(
    screen.getByText("Also stops 3 routines, 1 eval suite, 1 embed, and 2 planned tasks."),
  ).toBeVisible();
});

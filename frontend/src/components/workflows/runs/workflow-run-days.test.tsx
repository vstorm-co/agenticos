import { fireEvent, render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowDays } from "@/lib/workflows/types";

import messages from "../../../../messages/en.json";
import { WorkflowRunDays } from "./workflow-run-days";

const state = vi.hoisted(() => ({ workflows: [] as unknown[], isLoading: false }));
vi.mock("@/hooks/use-workflows-summary", () => ({ useWorkflowRunDays: () => state }));

function workflow(over: Partial<WorkflowDays> = {}): WorkflowDays {
  const day = { succeeded: 0, failed: 0, other: 0, cost_usd: 0 };
  return {
    id: "w1",
    name: "Supplier invoice",
    icon: null,
    runs: 6,
    succeeded: 3,
    failed: 1,
    last_run_at: "2026-12-05T09:00:00Z",
    by_day: [
      { ...day, day: "2026-12-01" },
      { ...day, day: "2026-12-02", succeeded: 2 },
      { ...day, day: "2026-12-03", succeeded: 1, failed: 1 },
      { ...day, day: "2026-12-04", failed: 1 },
      { ...day, day: "2026-12-05", other: 2 },
    ],
    ...over,
  };
}

function mount() {
  return render(
    <NextIntlClientProvider locale="en" messages={messages} timeZone="UTC">
      <WorkflowRunDays />
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  state.workflows = [];
  state.isLoading = false;
});

describe("WorkflowRunDays", () => {
  it("says each day in words, with the share that finished, and opens the workflow's runs", () => {
    state.workflows = [workflow()];
    mount();
    const card = screen.getByRole("link", { name: /Supplier invoice/ });
    expect(card).toHaveAttribute("href", "/workflows/w1/runs");
    expect(within(card).getByText("75%")).toBeVisible();
    const days = within(card).getAllByRole("listitem");
    expect(days.map((day) => day.textContent)).toEqual([
      "Dec 1: no runs",
      "Dec 2: 2 finished, 0 failed",
      "Dec 3: 1 finished, 1 failed",
      "Dec 4: 0 finished, 1 failed",
      "Dec 5: 0 finished, 0 failed",
    ]);
  });

  it("gives no share to a workflow none of whose runs has ended either way", () => {
    state.workflows = [workflow({ succeeded: 0, failed: 0 })];
    mount();
    expect(screen.queryByText(/%/)).toBeNull();
  });

  it("keeps the rest behind one button", () => {
    state.workflows = ["a", "b", "c", "d", "e"].map((id) => workflow({ id, name: id }));
    mount();
    expect(screen.getAllByRole("link")).toHaveLength(4);
    fireEvent.click(screen.getByRole("button", { name: "Show all 5" }));
    expect(screen.getAllByRole("link")).toHaveLength(5);
  });

  it("takes no room when nothing ran, and holds it while loading", () => {
    const { container, unmount } = mount();
    expect(container).toBeEmptyDOMElement();
    unmount();
    state.isLoading = true;
    mount();
    expect(screen.getByRole("region", { name: "How each workflow ran" })).toBeVisible();
  });
});

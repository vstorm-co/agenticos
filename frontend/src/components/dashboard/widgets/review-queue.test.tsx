import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui";
import type { Period } from "@/lib/dashboard/period";
import { ReviewQueueWidget } from "./review-queue";

const useReviewQueueMock = vi.fn();
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true }),
}));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [] }) }));
vi.mock("@/hooks/use-scoring", () => ({
  useReviewQueue: (...args: unknown[]) => useReviewQueueMock(...args),
}));

const PERIOD: Period = { preset: "30d", from: "2026-09-13", to: "2026-10-13" };

function widget() {
  return render(
    <TooltipProvider>
      <ReviewQueueWidget title="Awaiting review" period={PERIOD} />
    </TooltipProvider>,
  );
}

function answer(overrides: Record<string, unknown>) {
  useReviewQueueMock.mockReturnValue({
    datasets: [],
    total: 0,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
    ...overrides,
  });
}

function pending(id: string, failed: number, unscored: number, passed: number) {
  return { dataset_id: id, name: `Dataset ${id}`, failed, unscored, passed };
}

describe("ReviewQueueWidget", () => {
  beforeEach(() => vi.clearAllMocks());

  it("breaks what waits down by dataset and outcome, each opening on its scores", () => {
    answer({ total: 7, datasets: [pending("a", 3, 1, 0), pending("b", 1, 0, 2)] });
    widget();

    expect(useReviewQueueMock).toHaveBeenCalledWith({ limit: 1 });
    expect(screen.getByText("7")).toBeInTheDocument();
    expect(screen.getByText("3 did not pass · 1 not graded")).toBeInTheDocument();
    expect(screen.getByText("1 did not pass · 2 passed")).toBeInTheDocument();
    expect(
      screen.getAllByRole("link", { name: "Check" }).map((link) => link.getAttribute("href")),
    ).toEqual(["/datasets/a?tab=review", "/datasets/b?tab=review"]);
  });

  it("sees all on the first by name between datasets holding as many", () => {
    answer({ total: 4, datasets: [pending("b", 2, 0, 0), pending("a", 1, 1, 0)] });
    widget();

    expect(screen.getByRole("link", { name: "See all" })).toHaveAttribute(
      "href",
      "/datasets/a?tab=review",
    );
  });

  it("sees all on the Review tab of the dataset holding the most", () => {
    answer({ total: 9, datasets: [pending("a", 1, 0, 1), pending("b", 3, 2, 1)] });
    widget();

    expect(screen.getByRole("link", { name: "See all" })).toHaveAttribute(
      "href",
      "/datasets/b?tab=review",
    );
  });

  it("says what appears here when nothing waits", () => {
    answer({});
    widget();
    expect(screen.getByText("No answers to check")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "See all" })).toBeNull();
  });

  it("offers a retry when the queue could not be read", async () => {
    const refetch = vi.fn();
    answer({ error: new Error("502"), refetch });
    widget();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("shows a skeleton while loading", () => {
    answer({ isLoading: true });
    widget();
    expect(screen.queryByText("No answers to check")).toBeNull();
  });
});

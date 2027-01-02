import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ReviewFirst } from "./review-first";

const state = vi.hoisted(() => ({ scores: [] as unknown[], datasets: [] as unknown[] }));
vi.mock("@/hooks/use-scoring", () => ({ useReviewQueue: () => state }));
vi.mock("@/components/dashboard/agent-face", () => ({
  AgentFace: ({ agentId }: { agentId: string }) => <i data-testid="face">{agentId}</i>,
}));

const queue = (id: string, failed: number, can_edit = true) => ({
  dataset_id: id,
  name: id,
  failed,
  unscored: 1,
  passed: 0,
  can_edit,
});

it("says how much waits and how long it takes, and starts with the fullest dataset", () => {
  state.scores = [{ agent_id: "a1" }];
  state.datasets = [queue("small", 1), queue("big", 5), queue("theirs", 40, false)];
  render(<ReviewFirst />);
  expect(screen.getByText("8 answers wait for your review")).toBeInTheDocument();
  expect(screen.getByText("About 3 minutes")).toBeInTheDocument();
  expect(screen.getByTestId("face")).toHaveTextContent("a1");
  expect(screen.getByRole("link", { name: "Start" })).toHaveAttribute(
    "href",
    "/datasets/big?tab=review",
  );
});

it("stays away while nothing waits for this reader", () => {
  state.scores = [];
  state.datasets = [queue("theirs", 4, false)];
  expect(render(<ReviewFirst />).container).toBeEmptyDOMElement();
});

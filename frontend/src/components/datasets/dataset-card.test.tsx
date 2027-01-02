import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { DEFAULT_SCORING } from "@/lib/scoring";
import type { Dataset } from "@/types/datasets";
import { DatasetCard } from "./dataset-card";

vi.mock("@/components/evals/start-eval-dialog", () => ({
  StartEvalDialog: ({ datasetId }: { datasetId: string }) => (
    <p>{`Start an eval of ${datasetId}`}</p>
  ),
}));

const DATASET: Dataset = {
  id: "d1",
  import_max_bytes: 10_485_760,
  name: "refunds",
  description: "Questions about returns",
  visibility: "private",
  owner_user_id: null,
  agent_id: null,
  latest_version: 3,
  case_count: 12,
  can_edit: true,
  can_run: true,
  run_needs: [],
  pending_proposals: 0,
  scoring: DEFAULT_SCORING,
  judge_name: "Eval judge",
  stats: {
    with_reference: 0,
    with_counter_example: 0,
    with_tool_calls: 0,
    with_checks: 0,
    expectation_mix: [],
    by_source: { manual: 0, import: 0, conversation: 0, synthetic: 0 },
    top_tags: [],
  },
  created_at: "2026-10-13T00:00:00Z",
  updated_at: null,
};

const openMenu = () =>
  userEvent.click(screen.getByRole("button", { name: "More actions for refunds" }));

describe("DatasetCard", () => {
  it("opens the dataset, says its size, and keeps the rest in its menu", async () => {
    const onDelete = vi.fn();
    render(<DatasetCard dataset={{ ...DATASET, skill_id: "k1" }} onDelete={onDelete} />);
    const row = screen.getByRole("link", { name: "Open refunds" });
    expect(row).toHaveAttribute("href", "/datasets/d1");
    expect(row).toHaveAttribute("data-tour", "dataset-card-open");
    expect(screen.getByText("12 questions")).toBeInTheDocument();
    await openMenu();
    expect(await screen.findByRole("menuitem", { name: "Skill's test questions" })).toHaveAttribute(
      "href",
      "/skills/k1#test-questions",
    );
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    expect(onDelete).toHaveBeenCalled();
  });

  it("says what is missing before a first result, and offers a reader nothing to change", () => {
    const reader = { ...DATASET, can_edit: false, can_run: false };
    const { rerender } = render(
      <DatasetCard dataset={{ ...reader, case_count: 0 }} onDelete={vi.fn()} />,
    );
    expect(screen.getByText("No cases yet")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
    const scoring = {
      ...DEFAULT_SCORING,
      checks: { ...DEFAULT_SCORING.checks, enabled: false },
      trajectory: { ...DEFAULT_SCORING.trajectory, enabled: false },
    };
    rerender(<DatasetCard dataset={{ ...reader, scoring }} onDelete={vi.fn()} />);
    expect(screen.getByText("Needs grading")).toBeVisible();
    rerender(<DatasetCard dataset={reader} onDelete={vi.fn()} />);
    expect(screen.queryByText("Needs grading")).toBeNull();
  });

  it("starts an eval run on a dataset that is ready for one", async () => {
    render(<DatasetCard dataset={DATASET} onDelete={vi.fn()} />);
    await openMenu();
    await userEvent.click(await screen.findByRole("menuitem", { name: "Run evals" }));
    expect(screen.getByText("Start an eval of d1")).toBeVisible();
  });

  it("ends on the last result, and says when it got worse", () => {
    const result = { agentId: "a1", rate: 0.9, trend: [0.9], worse: false, at: "2026-12-01" };
    const { rerender } = render(
      <DatasetCard dataset={DATASET} result={result} onDelete={vi.fn()} />,
    );
    expect(screen.getByText("90%")).toBeInTheDocument();
    expect(screen.queryByText("Worse")).toBeNull();
    rerender(
      <DatasetCard dataset={DATASET} result={{ ...result, worse: true }} onDelete={vi.fn()} />,
    );
    expect(screen.getByText("Worse")).toBeInTheDocument();
  });
});

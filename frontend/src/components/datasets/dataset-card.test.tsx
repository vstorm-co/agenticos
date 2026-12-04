import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { DEFAULT_SCORING } from "@/lib/scoring";
import type { Dataset } from "@/types/datasets";
import { DatasetCard } from "./dataset-card";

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

describe("DatasetCard", () => {
  it("marks a skill's test questions, linking to that skill's section", () => {
    render(<DatasetCard dataset={{ ...DATASET, skill_id: "k1" }} onDelete={vi.fn()} />);

    expect(screen.getByRole("link", { name: "Skill's test questions" })).toHaveAttribute(
      "href",
      "/skills/k1#test-questions",
    );
  });

  it("links to the dataset and shows its size and version", async () => {
    const onDelete = vi.fn();
    render(<DatasetCard dataset={DATASET} onDelete={onDelete} />);
    expect(screen.getByRole("link")).toHaveAttribute("href", "/datasets/d1");
    expect(screen.getByText("v3")).toBeInTheDocument();
    expect(screen.getByText("12 cases")).toBeInTheDocument();
    expect(screen.getByText("Questions about returns")).toBeInTheDocument();
    expect(screen.getByText("Private")).toBeInTheDocument();
    expect(screen.queryByText(/^edited /)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Delete refunds" }));
    expect(onDelete).toHaveBeenCalled();
  });

  it("shows no version before a case exists, and no delete to a reader", () => {
    render(
      <DatasetCard
        dataset={{
          ...DATASET,
          latest_version: 0,
          case_count: 0,
          description: null,
          can_edit: false,
        }}
        onDelete={vi.fn()}
      />,
    );
    expect(screen.queryByText("v0")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it.each([
    ["live", "Grading configured", {}],
    [
      "draft",
      "Needs grading",
      {
        // Nothing switched on to score with, so no eval can grade a case yet.
        scoring: {
          ...DEFAULT_SCORING,
          checks: { ...DEFAULT_SCORING.checks, enabled: false },
          trajectory: { ...DEFAULT_SCORING.trajectory, enabled: false },
        },
      },
    ],
    ["draft", "No cases yet", { case_count: 0 }],
  ] as const)(
    "rings its icon %s and reads out %s instead of printing it",
    (tone, label, overrides) => {
      const { container } = render(
        <DatasetCard dataset={{ ...DATASET, ...overrides }} onDelete={vi.fn()} />,
      );
      const ring = container.querySelector(`[data-status-ring="${tone}"]`);
      expect(ring).not.toBeNull();
      expect(screen.getByText(label)).toHaveClass("status-ring-word");
      expect(ring?.contains(screen.getByText(label))).toBe(true);
    },
  );
});

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as layout from "@/hooks/use-phone-layout";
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

vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));

describe("DatasetCard", () => {
  it("keeps the skill shortcut separate from the dataset link on phones", ({ onTestFinished }) => {
    const phone = vi.spyOn(layout, "usePhoneLayout").mockReturnValue(true);
    onTestFinished(() => phone.mockRestore());
    const onDelete = vi.fn();
    const { rerender } = render(<DatasetCard dataset={DATASET} onDelete={onDelete} />);
    const row = screen.getByRole("link", { name: "Open refunds" });
    expect(row).toHaveAttribute("href", "/datasets/d1");
    expect(row).toHaveAttribute("data-tour", "dataset-card-open");
    expect(row).toHaveAccessibleDescription(/Grading configured.*Private/);
    expect(screen.queryByRole("button", { name: "Delete refunds" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Skill's test questions" })).toBeNull();

    rerender(<DatasetCard dataset={{ ...DATASET, skill_id: "k1" }} onDelete={onDelete} />);
    const shortcut = screen.getByRole("link", { name: "Skill's test questions" });
    expect(shortcut).toHaveAttribute("href", "/skills/k1#test-questions");
    expect(shortcut.closest("[data-row-shortcuts]")).toContainElement(
      screen.getByRole("link", { name: "Open refunds" }),
    );
  });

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
    expect(screen.getByText("12 cases")).toBeInTheDocument();
    expect(screen.getByText(/v3$/)).toBeInTheDocument();
    expect(screen.getByText("Questions about returns")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Private" })).toBeInTheDocument();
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
    "says how far it is from an eval run on its band: %s, %s",
    (tone, label, overrides) => {
      const { container } = render(
        <DatasetCard dataset={{ ...DATASET, ...overrides }} onDelete={vi.fn()} />,
      );
      expect(container.querySelector("[data-preview-status]")).toHaveAttribute(
        "data-preview-status",
        tone,
      );
      expect(screen.getByText(label)).toBeVisible();
    },
  );
});

it("starts an eval run from the card of a dataset that is ready for one", async () => {
  render(<DatasetCard dataset={DATASET} onDelete={vi.fn()} />);
  await userEvent.click(screen.getByRole("button", { name: "Run evals on refunds" }));
  expect(screen.getByText("Start an eval of d1")).toBeVisible();
});

describe("a measured dataset's card", () => {
  const RESULT = { agentId: "a1", rate: 0.9, trend: [0.5, 0.9], worse: false, at: "2026-12-01" };

  it("leads with the last result and what came before it", () => {
    const { rerender } = render(
      <DatasetCard dataset={DATASET} result={RESULT} agentName="Support" onDelete={vi.fn()} />,
    );
    expect(screen.getByText("90%")).toBeInTheDocument();
    expect(screen.queryByText("Got worse")).toBeNull();
    rerender(
      <DatasetCard
        dataset={DATASET}
        result={{ ...RESULT, trend: [0.9], worse: true }}
        onDelete={vi.fn()}
      />,
    );
    expect(document.querySelector("[data-preview-status]")).toBeInTheDocument();
  });
});

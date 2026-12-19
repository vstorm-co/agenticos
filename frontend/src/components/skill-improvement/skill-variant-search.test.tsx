import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { skillSession } from "@/test-utils/skill-improvement";
import type { SkillImprovement, SkillVariantSearch } from "@/types/skill-improvement";
import { SkillVariantSearch as Panel } from "./skill-variant-search";

const choose = vi.hoisted(() => vi.fn());
const subjects = vi.hoisted(() => [] as unknown[]);
vi.mock("@/hooks/use-improvements", () => ({
  useImprovement: (subject: unknown) => {
    subjects.push(subject);
    return { chooseVariant: { mutateAsync: choose, isPending: false } };
  },
}));

const SEARCH: SkillVariantSearch = {
  budget_usd: "3",
  cost_usd: "0.38",
  grading_model_profile_id: null,
  max_variants: 3,
  per_generation: 2,
  patience: 1,
  questions: 12,
  generation: 1,
  tried: 3,
  pending: 0,
  seed_score: 0,
  best_score: 1,
  stop_reason: "max_variants",
  chosen_variant_id: "v1",
  agent_id: "a1",
  agent_name: "Clerk",
  agent_version: 4,
  top: [
    {
      id: "v1",
      generation: 1,
      parent_id: null,
      status: "scored",
      train_score: 1,
      cases_scored: 12,
      cases_passed: 12,
      cost_usd: "0.12",
      rationale: "Names the window",
      content: "Refunds take 30 days.",
    },
    {
      id: "v2",
      generation: 1,
      parent_id: null,
      status: "scored",
      train_score: 0.9,
      cases_scored: 12,
      cases_passed: 11,
      cost_usd: "0.12",
      rationale: "",
      content: "Refunds take 30 days. Thank them.",
    },
  ],
};

function at(search: SkillVariantSearch | null): SkillImprovement {
  const session = skillSession({ id: "s1", status: "waiting", stage: "filtering" });
  return {
    ...session,
    iterations: [{ ...session.iterations[0]!, number: session.iteration, variant_search: search }],
  };
}

beforeEach(() => {
  choose.mockReset();
  subjects.length = 0;
});

it("names the agent whose published version answered, and speaks of the skill text", () => {
  render(<Panel session={at(SEARCH)} choosable={false} />);

  expect(screen.getByText("Scored with version 4 of Clerk, as published.")).toBeVisible();
  expect(
    screen.getByText("Current skill text: 0% of required checks passed · best variant: 100%."),
  ).toBeVisible();
  expect(
    screen.getByText(/one agent's training questions only\. The verdict comes from the check/),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: "Bring to Changes instead" })).toBeNull();
});

it("says an agent the reader may not see answered, without naming it", () => {
  render(
    <Panel
      session={at({ ...SEARCH, agent_id: null, agent_name: null, agent_version: null })}
      choosable={false}
    />,
  );

  expect(screen.getByText("Scored with an agent you can't see.")).toBeVisible();
});

it("names the agent before the search pins its version", () => {
  render(<Panel session={at({ ...SEARCH, agent_version: null })} choosable={false} />);

  expect(screen.getByText("Answered by Clerk, as published.")).toBeVisible();
});

it("brings another of the best variants to Changes through the skill's session", async () => {
  choose.mockResolvedValue({});
  render(<Panel session={at(SEARCH)} choosable />);

  await userEvent.click(screen.getByRole("button", { name: "Bring to Changes instead" }));

  expect(choose).toHaveBeenCalledWith("v2");
  expect(subjects[0]).toEqual({ skillId: "k1" });
});

it("shows nothing for an attempt that did not search", () => {
  const { container } = render(<Panel session={at(null)} choosable />);

  expect(container).toBeEmptyDOMElement();
});

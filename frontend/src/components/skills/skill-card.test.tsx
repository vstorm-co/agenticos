import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

import * as layout from "@/hooks/use-phone-layout";
import { SkillCard } from "./skill-card";
import type { SkillSummary } from "@/types/providers";

// Its own spec covers the picker; a card only has to offer it for the right thing.
vi.mock("@/components/agents/add-to-agent", () => ({
  AddToAgent: ({ resource }: { resource: { kind: string; id: string } }) => (
    <span>{`add-to-agent ${resource.kind} ${resource.id}`}</span>
  ),
}));

const SKILL: SkillSummary = {
  id: "skill-1",
  name: "refund-policy",
  description: "How refunds and their exceptions are handled.",
  category: null,
  visibility: "org",
  file_count: 2,
  built_in: false,
  excerpt: "# Refunds\n\n1. Check the order\n- Use **the** `refund` tool",
};

function renderCard(props: Partial<React.ComponentProps<typeof SkillCard>> = {}) {
  render(<SkillCard skill={SKILL} {...props} />);
}

describe("SkillCard", () => {
  it("links straight to the skill with company and department access on phones", ({
    onTestFinished,
  }) => {
    const phone = vi.spyOn(layout, "usePhoneLayout").mockReturnValue(true);
    onTestFinished(() => phone.mockRestore());
    renderCard({ skill: { ...SKILL, shared_groups: ["Support"] }, onOpen: vi.fn() });
    const row = screen.getByRole("link", { name: SKILL.name });
    expect(row).toHaveAttribute("href", "/skills/skill-1");
    expect(row).toHaveAccessibleDescription(/Everyone · Support/);
    expect(screen.queryByRole("button", { name: /refund-policy/ })).toBeNull();
    expect(screen.queryByText(SKILL.description)).toBeNull();
  });

  it("opens a modal through the catalog action without navigating away", async () => {
    const onOpen = vi.fn();
    renderCard({ onOpen });
    await userEvent.click(screen.getByRole("button", { name: /refund-policy/ }));
    expect(onOpen).toHaveBeenCalledOnce();
    expect(screen.queryByRole("link", { name: /refund-policy/ })).toBeNull();
  });

  it("says why housekeeping suggests reviewing it", () => {
    renderCard({
      finding: {
        id: "f1",
        resource_type: "skill",
        resource_id: SKILL.id,
        resource_name: SKILL.name,
        rule: "skill_unloaded",
        reason_key: "not_loaded",
        params: { days: 61 },
        estimated_monthly_usd: null,
        personal: false,
        evidence_as_of: "2026-12-01T00:00:00Z",
        first_seen_at: "2026-12-01T00:00:00Z",
        snoozed_until: null,
      },
    });

    expect(screen.getByText("Not loaded in 61 days")).toBeVisible();
  });

  it("says when a skill is archived", () => {
    renderCard({ skill: { ...SKILL, archived_at: "2026-12-01T00:00:00Z" } });
    expect(screen.getByText("Archived")).toBeVisible();
  });

  it("shows what the model would see of the skill", () => {
    renderCard();
    expect(screen.getByText("refund-policy")).toBeInTheDocument();
    expect(screen.getByText(SKILL.description)).toBeInTheDocument();
  });

  it("stays quiet about a skill that is doing its job", () => {
    // Badging the ordinary case on every card would bury the exception.
    renderCard();
    expect(screen.queryByText("disabled")).not.toBeInTheDocument();
  });

  it("says how many files the skill carries", () => {
    renderCard();
    expect(screen.queryByText("2 files")).toBeNull();
  });

  it("keeps a single file count in the preview only", () => {
    renderCard({ skill: { ...SKILL, file_count: 1 } });
    expect(screen.queryByText("1 file")).toBeNull();
    expect(screen.getByText("+1 file")).toBeInTheDocument();
  });

  it("says in words that a skill has no files, rather than showing a bare zero", () => {
    renderCard({ skill: { ...SKILL, file_count: 0 } });
    expect(screen.queryByText("No files")).toBeNull();
  });

  it("marks a skill that shipped with the deployment", () => {
    renderCard({ skill: { ...SKILL, built_in: true } });
    expect(screen.getByText("built-in")).toBeInTheDocument();
  });

  it("does not accuse a custom skill of being built-in", () => {
    renderCard();
    expect(screen.queryByText("built-in")).not.toBeInTheDocument();
  });

  it("marks a skill installed for the Architect, and only that one", () => {
    renderCard({ skill: { ...SKILL, architect: true } });
    expect(screen.getByText("Architect")).toHaveAttribute(
      "title",
      expect.stringMatching(/changes how the Architect works/),
    );
    cleanup();
    renderCard();
    expect(screen.queryByText("Architect")).toBeNull();
  });

  it("names the shelf a categorized skill sits on, as a label rather than a slug", () => {
    renderCard({ skill: { ...SKILL, category: "customer-support" } });
    expect(screen.getByText("Customer support")).toBeInTheDocument();
  });

  it("leads to the skill's own page", () => {
    renderCard();
    expect(screen.getByText("refund-policy").closest("a")).toHaveAttribute(
      "href",
      "/skills/skill-1",
    );
  });

  it("keeps destructive actions out of the preview card", () => {
    renderCard();
    expect(screen.queryByRole("button", { name: "Delete refund-policy" })).toBeNull();
    expect(screen.queryByText("Details")).toBeNull();
  });

  it("shows the body's opening on a page, with a sheet behind it per file", () => {
    const { container } = render(<SkillCard skill={SKILL} />);

    expect(screen.getByText("Refunds")).toBeInTheDocument();
    expect(screen.getByText("Use the refund tool")).toBeInTheDocument();
    expect(screen.getByText("+2 files")).toBeInTheDocument();
    expect(container.querySelectorAll(".peek-sheet")).toHaveLength(2);
  });

  it("draws a blank page, not the description twice, for a skill with no body", () => {
    const { container } = render(<SkillCard skill={{ ...SKILL, excerpt: "", file_count: 0 }} />);

    expect(screen.getAllByText(SKILL.description)).toHaveLength(1);
    expect(screen.queryByText("+2 files")).toBeNull();
    expect(container.querySelectorAll(".peek-sheet")).toHaveLength(0);
  });
  it("offers to give the skill to an agent, even to a reader who cannot edit it", () => {
    renderCard();
    expect(screen.getByText("add-to-agent skill skill-1")).toBeVisible();
  });
});

it("keeps preview and audience metadata visible without an expansion step", () => {
  renderCard();
  expect(screen.getByText("Refunds")).toBeVisible();
  expect(screen.getByText("Everyone")).toBeVisible();
  expect(screen.queryByText("Details")).toBeNull();
});

it("shows agent usage immediately alongside concise metadata", () => {
  renderCard({
    skill: {
      ...SKILL,
      used_by: [
        { id: "billing", name: "Billing" },
        { id: "support", name: "Support" },
      ],
    },
  });
  const usage = screen.getByText("Used by Billing, Support");
  expect(usage).toBeVisible();
  expect(usage.closest("details")).toBeNull();
  expect(screen.queryByText("Details")).toBeNull();
});

it("shows an unused resource's next step without opening Details", () => {
  renderCard({ skill: { ...SKILL, used_by: [] } });
  expect(screen.getByText("Not used by any agent yet")).toBeVisible();
});

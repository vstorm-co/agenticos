import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MeOpening } from "./me-opening";
import type { Period } from "@/lib/dashboard/period";

/**
 * The person's dashboard opens with Get started and the Briefing side by side
 * (#2301); the Briefing only for whoever may talk to an agent.
 */

const state = vi.hoisted(() => ({
  canRun: true,
  manages: true,
  on: true,
  suggestions: [] as { id: string }[],
}));

vi.mock("@/hooks", () => ({
  usePermissions: () => ({
    can: (permission: string) => (permission === "budgets:manage" ? state.manages : state.canRun),
  }),
  useOrganizations: () => ({ activeOrg: { proactive_enabled: state.on } }),
}));
vi.mock("@/hooks/use-suggestions", () => ({
  useSuggestions: () => ({ suggestions: state.suggestions, isLoading: false, error: null }),
}));
vi.mock("./start-checklist", () => ({
  StartChecklist: ({ orgId, className }: { orgId: string; className?: string }) => (
    <section aria-label={`checklist:${orgId}`} className={className} />
  ),
}));
vi.mock("./finish-setup", () => ({
  FinishSetup: ({ orgId }: { orgId: string }) => <section aria-label={`finish:${orgId}`} />,
}));
vi.mock("./widgets/suggestions", () => ({
  briefingOn: (org: { proactive_enabled?: boolean } | null) => org?.proactive_enabled === true,
  SuggestionsWidget: ({ title, seeAll }: { title: string; seeAll?: string }) => (
    <section aria-label={title} data-see-all={seeAll} />
  ),
}));

const period = { preset: "30d" } as unknown as Period;

beforeEach(() => {
  state.canRun = true;
  state.manages = true;
  state.on = true;
  state.suggestions = [];
});

describe("MeOpening", () => {
  it("puts what to do next beside what waits", () => {
    render(<MeOpening orgId="o1" period={period} />);

    expect(screen.getByRole("region", { name: "checklist:o1" })).toHaveClass("mt-0");
    expect(screen.getByRole("region", { name: "finish:o1" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Briefing" })).toHaveAttribute(
      "data-see-all",
      "/inbox",
    );
  });

  it("has no checklist without an organization and no briefing without agents:run", () => {
    state.canRun = false;
    render(<MeOpening orgId={null} period={period} />);

    expect(screen.queryByRole("region")).toBeNull();
  });

  it("drops an empty Briefing that is off for somebody who cannot turn it on", () => {
    state.on = false;
    state.manages = false;
    render(<MeOpening orgId="o1" period={period} />);
    expect(screen.queryByRole("region", { name: "Briefing" })).toBeNull();
    expect(screen.getByRole("region", { name: "finish:o1" })).toBeInTheDocument();
  });

  it("keeps it off but offered to whoever can turn it on", () => {
    state.on = false;
    render(<MeOpening orgId="o1" period={period} />);
    expect(screen.getByRole("region", { name: "Briefing" })).toBeInTheDocument();
  });
});

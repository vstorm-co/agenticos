import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PlatformWorkLimits } from "./platform-work-limits";
import { useOrgStore } from "@/stores";
import { Perm, type Permission } from "@/types/permissions";

let held: Permission[] = [];
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: (permission: Permission) => held.includes(permission) }),
}));

const SENTENCE =
  "The daily briefing, memory maintenance and all watches can be limited or switched off in AI & services, a single watch on Routines, and follow-ups and channel decisions in the settings of each agent.";

const links = () =>
  screen.queryAllByRole("link").map((link) => [link.textContent, link.getAttribute("href")]);

describe("PlatformWorkLimits", () => {
  beforeEach(() => {
    held = [];
    useOrgStore.setState({ activeOrgId: "org-1" });
  });

  it.each([[Perm.budgetsManage], [Perm.orgSettings]])(
    "leads a reader with %s to the settings of the organization",
    (permission) => {
      held = [permission];
      render(<PlatformWorkLimits />);

      expect(screen.getByText(/^The daily briefing/)).toHaveTextContent(SENTENCE);
      expect(links()).toEqual([["AI & services", "/orgs/org-1/members?tab=assistant"]]);
    },
  );

  it("leads a reader who may see agents to theirs and to the routines", () => {
    held = [Perm.agentsView];
    render(<PlatformWorkLimits />);

    expect(links()).toEqual([
      ["Routines", "/routines"],
      ["agent", "/agents"],
    ]);
  });

  it("says the same without a link to a reader who can open none of them", () => {
    held = [Perm.runsView];
    render(<PlatformWorkLimits />);

    expect(screen.getByText(/^The daily briefing/)).toHaveTextContent(SENTENCE);
    expect(links()).toEqual([]);
  });
});

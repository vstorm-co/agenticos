import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PlatformWorkHint } from "./platform-work-hint";
import { useOrgStore } from "@/stores";
import { Perm, type Permission } from "@/types/permissions";

let held: Permission[] = [];
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: (permission: Permission) => held.includes(permission) }),
}));

describe("PlatformWorkHint", () => {
  beforeEach(() => {
    held = [];
    useOrgStore.setState({ activeOrgId: "org-1" });
  });

  it.each([[Perm.budgetsManage], [Perm.orgSettings]])(
    "leads a reader with %s to the settings that limit platform work",
    (permission) => {
      held = [permission];
      render(<PlatformWorkHint />);

      expect(screen.getByText(/^Platform work is counted apart from the cost\./)).toHaveTextContent(
        /You can limit it in AI & services\. Follow-up questions are switched on in each agent, with the capability Follow-ups\.$/,
      );
      expect(screen.getByRole("link", { name: "AI & services" })).toHaveAttribute(
        "href",
        "/orgs/org-1/members?tab=assistant",
      );
    },
  );

  it("explains platform work without a link to a reader who cannot open them", () => {
    held = [Perm.runsView, Perm.approvalsDecide];
    render(<PlatformWorkHint />);

    expect(screen.getByText(/^Platform work is counted apart from the cost\./)).toBeVisible();
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByText(/with the capability Follow-ups/)).toBeNull();
  });
});

import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PendingApproval } from "@/types";
import type { Permission } from "@/types/permissions";

import { RoomApproval } from "./room-approval";

const held: { permissions: Permission[] } = { permissions: [] };

vi.mock("@/hooks", () => ({
  usePermissions: () => ({
    can: (permission: Permission) => held.permissions.includes(permission),
  }),
}));
vi.mock("@/hooks/use-organizations", () => ({
  useOrganizationList: () => ({ data: [] }),
}));

const ada = { user_id: "u-1", name: "Ada", has_avatar: false, avatar_color: null };

function waiting(): PendingApproval {
  return {
    runId: "run-1",
    messageId: "m-1",
    reviewConfigs: [],
    actionRequests: [
      { id: "ar-1", tool_call_id: "tc-1", tool_name: "send_email", args: {}, may_decide: true },
    ],
  };
}

beforeEach(() => {
  held.permissions = ["approvals:decide" as Permission];
});

describe("RoomApproval (#3902)", () => {
  it("offers the decision as a card", () => {
    const { container } = render(
      <RoomApproval approval={waiting()} onDecisions={vi.fn()} disabled={false} />,
    );

    expect(screen.getByRole("group", { name: "Tool approval required" })).toBeVisible();
    expect(container.querySelector("[data-room-approval]")).not.toBeNull();
  });

  it.each([
    ["approved", ada, "Approved by Ada"],
    ["rejected", ada, "Rejected by Ada"],
    ["approved", null, "Approved"],
    ["rejected", null, "Rejected"],
  ] as const)("says it was %s, and by whom (%#)", (status, decidedBy, said) => {
    render(<RoomApproval decisions={{ a: { status, decidedBy } }} onDecisions={vi.fn()} />);

    expect(screen.getByText(said)).toBeVisible();
    expect(screen.queryByRole("group", { name: "Tool approval required" })).toBeNull();
  });

  it("keeps earlier answers alongside another call waiting in the same run", () => {
    render(
      <RoomApproval
        approval={waiting()}
        decisions={{
          a: { status: "approved", decidedBy: ada },
          b: { status: "rejected", decidedBy: null },
        }}
        onDecisions={vi.fn()}
      />,
    );

    expect(screen.getByRole("group", { name: "Tool approval required" })).toBeVisible();
    expect(screen.getByText("Approved by Ada")).toBeVisible();
    expect(screen.getByText("Rejected")).toBeVisible();
  });

  it("draws nothing for a run with nothing waiting and nothing answered", () => {
    const { container } = render(<RoomApproval onDecisions={vi.fn()} />);

    expect(container).toBeEmptyDOMElement();
  });
});

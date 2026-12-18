import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { OrganizationMember } from "@/types";

import { MemberDetails } from "./member-details";

vi.mock("next-intl", async () => ({
  useTranslations: (await import("@/test-utils/intl")).keyTranslations(),
  useLocale: () => "en",
}));
vi.mock("@/hooks/use-memory", () => ({
  useForgetPersonMemory: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

const MEMBER: OrganizationMember = {
  id: "m-1",
  organization_id: "org-1",
  user_id: "u-2",
  role: "member",
  is_app_admin: false,
  email: "lea@acme.test",
  full_name: "Léa Dubois",
  avatar_url: null,
  avatar_color: null,
  joined_at: "2026-10-12T00:00:00Z",
  source: "manual",
  can_change_role: true,
  last_action_at: null,
};

const onRemove = vi.fn();

function open(canManage: boolean) {
  render(
    <MemberDetails
      member={MEMBER}
      self={false}
      canManage={canManage}
      showMfa={false}
      roles={["admin", "member"]}
      roleLabel={(role) => role}
      onClose={vi.fn()}
      onRoleChange={vi.fn()}
      onRemove={onRemove}
    />,
  );
}

beforeEach(() => vi.clearAllMocks());

describe("MemberDetails", () => {
  it("lists the facts as rows and keeps the account actions on their own tab", async () => {
    open(true);
    expect(screen.getByText("joined")).toBeInTheDocument();
    expect(screen.getByText("noRecordedAction")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /removeFromOrganization/ })).toBeNull();

    await userEvent.click(screen.getByRole("tab", { name: "accountActions" }));
    expect(screen.getByText("removeMemberHint")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /removeFromOrganization/ }));

    expect(onRemove).toHaveBeenCalledOnce();
  });

  it("shows no actions tab to somebody who cannot manage members", () => {
    open(false);
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.getByText("joined")).toBeInTheDocument();
  });
});

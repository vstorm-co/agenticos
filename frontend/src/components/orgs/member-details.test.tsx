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
const onClose = vi.fn();

const onRoleChange = vi.fn().mockResolvedValue(undefined);

function open(canManage: boolean, member: OrganizationMember = MEMBER) {
  render(
    <MemberDetails
      member={member}
      self={false}
      canManage={canManage}
      showMfa={false}
      roles={["admin", "member", "custom:editor"]}
      roleLabel={(role) => role}
      onClose={onClose}
      onRoleChange={onRoleChange}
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

  it("shows the current custom role even when it cannot be assigned again", async () => {
    open(true, {
      ...MEMBER,
      full_name: null,
      role: "custom",
      custom_role_id: "reader",
      custom_role_name: "Auditor",
      last_action_at: MEMBER.joined_at,
    });
    expect(screen.queryByText("noRecordedAction")).toBeNull();
    const select = screen.getByRole("combobox");
    expect(select).toHaveTextContent("Auditor");
    await userEvent.click(select);
    expect(screen.getByRole("option", { name: "Auditor" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    await userEvent.click(screen.getByRole("option", { name: "custom:editor" }));
    expect(onRoleChange).toHaveBeenCalledWith("custom:editor");
  });

  it.each(["directory", "discord"] as const)(
    "confirms an override of a %s role",
    async (source) => {
      open(true, { ...MEMBER, source });
      await userEvent.click(screen.getByRole("combobox"));
      await userEvent.click(screen.getByRole("option", { name: "admin" }));
      expect(onRoleChange).not.toHaveBeenCalled();
      await userEvent.click(screen.getByRole("button", { name: "save" }));
      expect(onRoleChange).toHaveBeenCalledWith("admin");
    },
  );

  it("cancels a directory override and leaves the original role untouched", async () => {
    open(true, { ...MEMBER, source: "directory" });
    await userEvent.click(screen.getByRole("combobox"));
    await userEvent.click(screen.getByRole("option", { name: "admin" }));
    await userEvent.click(screen.getByRole("button", { name: "cancel" }));
    expect(onRoleChange).not.toHaveBeenCalled();
    expect(screen.getByRole("combobox")).toHaveTextContent("member");
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("shows no actions tab to somebody who cannot manage members", () => {
    open(false);
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.getByText("joined")).toBeInTheDocument();
  });
});

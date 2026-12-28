import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { DirectoryMapping } from "@/types/directory";
import type { Group } from "@/types/groups";
import { DirectoryMappingList } from "./directory-mapping-list";
import { GroupList } from "./group-list";

vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => true }));

const group: Group = {
  id: "g1",
  organization_id: "org1",
  name: "Finance",
  description: null,
  icon: "banknote",
  monthly_budget_usd: null,
  member_count: 3,
  created_at: "2026-01-03T00:00:00Z",
};

const mapping: DirectoryMapping = {
  id: "m1",
  organization_id: group.organization_id,
  external_group: "auditors",
  role: "custom",
  custom_role_id: "r1",
  custom_role_name: "Invoice reviewer",
  group_id: group.id,
  group_name: group.name,
  created_at: group.created_at,
};

describe("organization lists on a phone", () => {
  it("keeps the group link and member list available after management access is lost", async () => {
    const props = {
      groups: [group],
      isLoading: false,
      error: null,
      onCreate: vi.fn(),
      onOpenMembers: vi.fn(),
      onEdit: vi.fn(),
      onDelete: vi.fn(),
    };
    const { rerender } = render(<GroupList {...props} canManage />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Edit Finance" }));
    expect(props.onEdit).toHaveBeenCalledWith(group);
    await user.click(screen.getByRole("button", { name: "Remove Finance" }));
    expect(props.onDelete).toHaveBeenCalledWith(group);

    rerender(<GroupList {...props} canManage={false} />);
    expect(screen.queryByRole("button", { name: /Edit|Remove/ })).toBeNull();
    const link = screen.getByRole("link", { name: "Finance" });
    expect(link).toHaveAttribute("href", "/groups/g1");
    const members = screen.getByRole("button", { name: "Members of Finance" });
    expect(link).not.toContainElement(members);
    await user.click(members);
    expect(props.onOpenMembers).toHaveBeenCalledWith(group);

    await user.type(screen.getByRole("textbox", { name: /Search departments/ }), "Ops");
    expect(screen.getByText("No departments match")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByRole("link", { name: "Finance" })).toBeVisible();

    rerender(<GroupList {...props} canManage={false} error={new Error("Groups unavailable")} />);
    expect(screen.getByText("Groups unavailable")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Finance" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("names custom roles and hides removal from read-only mapping details", async () => {
    const props = {
      mappings: [
        mapping,
        {
          ...mapping,
          id: "m2",
          external_group: "staff",
          role: "member" as const,
          custom_role_id: null,
          custom_role_name: null,
        },
      ],
      isLoading: false,
      error: null,
      onRetry: vi.fn(),
      onAdd: vi.fn(),
      onDelete: vi.fn(),
    };
    const { rerender } = render(<DirectoryMappingList {...props} canEdit={false} />);
    const row = screen.getByRole("button", { name: "auditors" });
    expect(row).toHaveAccessibleDescription(/Invoice reviewer/);
    expect(screen.getByRole("button", { name: "staff" })).toHaveAccessibleDescription(/member/);
    expect(screen.queryByRole("button", { name: "Add mapping" })).toBeNull();
    await userEvent.click(row);
    const details = within(screen.getByRole("dialog", { name: /auditors/ }));
    expect(details.getByText("Invoice reviewer")).toBeVisible();
    expect(details.getByText("Finance")).toBeVisible();
    expect(details.queryByRole("button", { name: "Remove auditors" })).toBeNull();

    rerender(<DirectoryMappingList {...props} canEdit />);
    await userEvent.click(details.getByRole("button", { name: "Remove auditors" }));
    expect(props.onDelete).toHaveBeenCalledWith(mapping);
  });
});

import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import Page from "./page";
import { avatarPalette } from "@/lib/avatar-color";
const avatars = vi.hoisted(() => vi.fn());
const push = vi.hoisted(() => vi.fn());
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/components/ui/avatar", () => ({
  Avatar: ({ children, ...props }: React.HTMLAttributes<HTMLSpanElement>) => (
    <span {...props}>{children}</span>
  ),
  AvatarFallback: ({ children, ...props }: React.HTMLAttributes<HTMLSpanElement>) => (
    <span {...props}>{children}</span>
  ),
  AvatarImage: ({ src }: { src: string }) => {
    avatars(src);
    return null;
  },
}));
vi.mock("@/hooks", async () => ({
  ...(await vi.importActual<typeof import("@/hooks")>("@/hooks")),
  useUrlSort: () => ({ sort: { by: "name", dir: "asc" }, setSort: vi.fn() }),
  useAdminOrganizations: () => ({
    organizations: [
      {
        id: "org-a",
        name: "Northwind Labs",
        slug: "northwind",
        is_personal: false,
        has_avatar: true,
        avatar_color: 4,
        member_count: 8,
        agent_count: 14,
        owner_user_id: "user-1",
        owner_email: "ada@northwind.test",
        owner_name: "Ada Lovelace",
        created_at: "2026-10-01T00:00:00Z",
      },
      {
        id: "org-b",
        name: "Personal",
        slug: "personal",
        is_personal: true,
        has_avatar: false,
        avatar_color: 2,
        member_count: 1,
        agent_count: 0,
        created_at: "2026-10-01T00:00:00Z",
      },
    ],
    total: 2,
    isLoading: false,
    error: null,
  }),
  useAdminOrganizationDetail: (id: string, options?: { enabled?: boolean }) => ({
    organization:
      options?.enabled === false
        ? undefined
        : {
            id,
            name: "Northwind Labs",
            slug: "northwind",
            is_personal: false,
            owner_email: "ada@northwind.test",
            monthly_budget_usd: null,
            member_count: 1,
            agent_count: 14,
            created_at: "2026-10-01T00:00:00Z",
            members: [
              {
                user_id: "user-1",
                name: "Ada Lovelace",
                email: "ada@northwind.test",
                role: "owner",
              },
            ],
          },
    isLoading: false,
    error: null,
  }),
}));
it("shows uploaded organization portraits and colored initials without fetching missing images", () => {
  render(<Page />);
  const row = screen.getByText("Northwind Labs").closest("tr");
  expect(row).not.toBeNull();
  expect(avatars).toHaveBeenCalledWith("/api/admin/organizations/org-a/avatar");
  expect(avatars).toHaveBeenCalledTimes(1);
  expect(screen.getByText("P")).toHaveClass(avatarPalette("org-b", 2).bg);
});

it("names each tenant's owner, marks one with none, and opens the tenant beside the list", () => {
  render(<Page />);
  const northwind = screen.getByText("Northwind Labs").closest("tr")!;
  expect(northwind).toHaveTextContent("Ada Lovelace");
  expect(northwind).toHaveTextContent("ada@northwind.test");
  expect(screen.getByText("Personal").closest("tr")).toHaveTextContent("No owner");

  fireEvent.click(northwind);

  // Beside the list, as a user opens beside the users list (#3959 review).
  const drawer = screen.getByRole("dialog");
  expect(drawer).toHaveTextContent("org-a");
  expect(drawer).toHaveTextContent("Ada Lovelace");
  expect(push).not.toHaveBeenCalled();
});

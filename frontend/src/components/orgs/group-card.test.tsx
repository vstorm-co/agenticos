import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import type { Group } from "@/types/groups";
import { GroupCard } from "./group-card";

vi.mock("@/components/chat/person-face", () => ({
  PersonFace: ({ person }: { person: { user_id: string } }) => (
    <span>{`face ${person.user_id}`}</span>
  ),
}));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => false }));

const GROUP = {
  id: "g1",
  name: "Sales",
  description: "Offers and clients",
  icon: null,
  member_count: 6,
  first_members: ["u1", "u2", "u3", "u4", "u5"].map((user_id) => ({ user_id, name: user_id })),
} as unknown as Group;

const calls = () => ({ onEdit: vi.fn(), onDelete: vi.fn(), onOpenMembers: vi.fn() });

it("opens the group from its card and its people from the count", async () => {
  const on = calls();
  render(<GroupCard group={GROUP} canManage {...on} />);
  expect(screen.getByRole("link", { name: "Sales" })).toHaveAttribute(
    "href",
    expect.stringContaining("g1"),
  );
  expect(screen.getAllByText(/^face /)).toHaveLength(4);
  await userEvent.click(screen.getByText("6 members"));
  expect(on.onOpenMembers).toHaveBeenCalledOnce();
  for (const [item, handler] of [
    ["Edit", on.onEdit],
    ["Remove", on.onDelete],
  ] as const) {
    if (!screen.queryByRole("menuitem", { name: item }))
      await userEvent.click(screen.getByRole("button", { name: "More actions for Sales" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: item }));
    expect(handler).toHaveBeenCalledOnce();
  }
});

it("draws the group's own mark while nobody is in it, and no menu for a reader", () => {
  render(
    <GroupCard
      group={{ ...GROUP, member_count: 0, first_members: [] }}
      canManage={false}
      {...calls()}
    />,
  );
  expect(screen.queryByText(/^face /)).toBeNull();
  expect(screen.queryByRole("button", { name: "More actions for Sales" })).toBeNull();
});

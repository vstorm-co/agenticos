import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BlockedMembersSection } from "./blocked-members";

const state = vi.hoisted(() => ({ blocks: vi.fn(), unblock: vi.fn() }));
vi.mock("@/hooks/use-moderation", () => ({
  useBlockedMembers: () => state.blocks(),
  useUnblockMember: () => ({ mutateAsync: state.unblock, isPending: false }),
}));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const ANNA = {
  user_id: "u-2",
  name: "Anna",
  has_avatar: false,
  avatar_color: null,
  email: "a@x.io",
  blocked_at: new Date().toISOString(),
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe("the blocked members", () => {
  it("lists each block and lifts one", async () => {
    state.blocks.mockReturnValue({
      data: [{ ...ANNA, email: "anna@acme.com" }],
      isError: false,
    });
    state.unblock.mockResolvedValue(undefined);
    render(<BlockedMembersSection />);
    expect(screen.getByText("Anna")).toBeInTheDocument();
    expect(screen.getByText("anna@acme.com · blocked just now")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Unblock" }));
    expect(state.unblock).toHaveBeenCalledWith("u-2");
    expect(toast.success).toHaveBeenCalledWith("Anna is unblocked.");
  });

  it("says so when lifting a block is refused", async () => {
    state.blocks.mockReturnValue({
      data: [ANNA],
      isError: false,
    });
    state.unblock.mockRejectedValue(new Error("offline"));
    render(<BlockedMembersSection />);
    await userEvent.click(screen.getByRole("button", { name: "Unblock" }));
    expect(toast.error).toHaveBeenCalledWith("offline");
  });

  it("says when nobody is blocked, and when the list failed", () => {
    state.blocks.mockReturnValue({ data: [], isError: false });
    const { unmount } = render(<BlockedMembersSection />);
    expect(screen.getByText("You have not blocked anyone.")).toBeInTheDocument();
    unmount();
    state.blocks.mockReturnValue({ data: undefined, isError: true });
    render(<BlockedMembersSection />);
    expect(screen.getByRole("alert")).toHaveTextContent("Could not load this list.");
  });
});

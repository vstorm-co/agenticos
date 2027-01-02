import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MAC_MAIN } from "@/components/desktop/fixtures";
import type { ShellInfo } from "@/lib/desktop/shell";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { User } from "@/types";

import { SidebarUser } from "./sidebar-user";

const desktop = vi.hoisted(() => ({ shell: null as ShellInfo | null, change: vi.fn() }));
vi.mock("@/hooks/use-shell", () => ({ useShell: () => desktop.shell }));
vi.mock("@/hooks/use-desktop", () => ({
  useChangeServer: () => ({ mutate: desktop.change, isPending: false }),
}));
vi.mock("@/components/layout/account-preferences", () => ({
  AccountPreferences: ({ onCustom }: { onCustom: () => void }) => (
    <button type="button" role="menuitem" onClick={onCustom}>
      status
    </button>
  ),
}));
vi.mock("@/components/layout/sidebar-promotions", () => ({ DesktopOfferMenuItem: () => null }));
vi.mock("@/components/layout/custom-status-dialog", () => ({
  CustomStatusDialog: ({ open }: { open: boolean }) =>
    open ? <div role="dialog">custom status</div> : null,
}));
const presence = vi.hoisted(() => ({
  mine: null as { user_id: string; state: string; until?: string; text?: string | null } | null,
}));
vi.mock("@/hooks/use-presence", () => ({ usePresence: () => presence.mine }));
vi.mock("@/components/teams", () => ({
  OrganizationMenuItems: () => <div role="menuitem">organization selection</div>,
}));
beforeEach(() => {
  desktop.shell = null;
  desktop.change.mockClear();
  presence.mine = null;
});

const currentUser = vi.fn<() => User | null>();

const OWNER: User = {
  id: "u-1",
  email: "owner@example.com",
  is_active: true,
  created_at: "2026-01-01T00:00:00Z",
};

vi.mock("next-intl", async () => ({
  useTranslations: (await import("@/test-utils/intl")).keyTranslations(),
}));
vi.mock("@/hooks", () => ({ useAuth: () => ({ user: currentUser(), logout: vi.fn() }) }));
vi.mock("@/stores", () => ({
  useAuthStore: <T,>(selector: (state: { avatarVersion: number }) => T): T =>
    selector({ avatarVersion: 0 }),
}));

describe("SidebarUser", () => {
  it.each([true, false])("offers administration only for an app admin (%s)", async (admin) => {
    currentUser.mockReturnValue({ ...OWNER, is_app_admin: admin });
    render(<SidebarUser />);
    await userEvent.click(screen.getByRole("button"));
    const item = screen.queryByRole("menuitem", { name: "adminOverview" });
    if (admin) expect(item).toHaveAttribute("href", "/admin");
    else expect(item).not.toBeInTheDocument();
  });

  it("shows my own status on my face, without adding it to the button's name", () => {
    // Focus set from the Status item is otherwise visible only to colleagues.
    currentUser.mockReturnValue({ ...OWNER, full_name: "Ada Owner" });
    presence.mine = { user_id: "u-1", state: "focus", until: "2026-12-09T17:00:00Z", text: null };

    render(<SidebarUser />);

    const trigger = screen.getByRole("button");
    const dot = trigger.querySelector("[data-presence-dot]");
    expect(dot).toHaveClass("bg-foreground", "ring-sidebar");
    expect(dot).toHaveAttribute("aria-hidden");
    expect(trigger).not.toHaveTextContent(/focus/i);
  });

  it("draws no dot before my presence is known", () => {
    currentUser.mockReturnValue(OWNER);

    render(<SidebarUser />);

    expect(screen.getByRole("button").querySelector("[data-presence-dot]")).toBeNull();
  });
  it.each(["profileAndSettings", "adminOverview"])(
    "closes the drawer before navigating to %s",
    async (name) => {
      currentUser.mockReturnValue({ ...OWNER, is_app_admin: true });
      const close = vi.fn();
      render(<SidebarUser onNavigate={close} />);
      await userEvent.click(screen.getByRole("button"));
      const link = screen.getByRole("menuitem", { name });
      link.addEventListener("click", (event) => event.preventDefault());
      await userEvent.click(link);
      expect(close).toHaveBeenCalledOnce();
    },
  );

  it("says which account is signed in without being opened", () => {
    // On a platform where the account decides what every request is allowed to
    // do, "who am I" should not cost a click.
    currentUser.mockReturnValue({ ...OWNER, full_name: "Ada Owner" });

    render(<SidebarUser />);

    const trigger = screen.getByRole("button");
    expect(trigger).toHaveTextContent("Ada Owner");
    expect(trigger).toHaveTextContent("owner@example.com");
  });

  it("falls back to the local part of the address when there is no name", () => {
    currentUser.mockReturnValue(OWNER);

    render(<SidebarUser />);

    expect(screen.getByRole("button")).toHaveTextContent("owner");
  });

  it("is a menu, and says so before it is opened", () => {
    // The only affordance a keyboard user has: focus the button, read that it
    // opens a menu, press Enter.
    currentUser.mockReturnValue(OWNER);

    render(<SidebarUser />);

    expect(screen.getByRole("button")).toHaveAttribute("aria-haspopup", "menu");
  });

  it("is where the help tour points to set a status", () => {
    // The dashboard's "?" tour shows where Focus and Away are set (#3902).
    currentUser.mockReturnValue(OWNER);

    render(<SidebarUser />);

    expect(screen.getByRole("button")).toHaveAttribute("data-tour", "my-status");
  });

  it("renders nothing while the session is still being checked", () => {
    // `AuthGuard` holds the page back until /auth/me answers, so a missing user
    // is that moment - not a signed-out visitor to offer a login button to. An
    // avatar with no account behind it would be worse than an empty corner.
    currentUser.mockReturnValue(null);

    const { container } = render(<SidebarUser />);

    expect(container).toBeEmptyDOMElement();
  });

  it("keeps organization selection out of the account menu", async () => {
    currentUser.mockReturnValue(OWNER);
    render(<SidebarUser />);

    await userEvent.click(screen.getByRole("button"));

    expect(await screen.findByRole("menu")).toBeInTheDocument();
    expect(
      screen.queryByRole("menuitem", { name: "organization selection" }),
    ).not.toBeInTheDocument();
  });
});

it.each([false, true])(
  "shows server switching only after opening the account menu (compact: %s)",
  async (compact) => {
    desktop.shell = MAC_MAIN;
    currentUser.mockReturnValue({ ...OWNER, full_name: "Ada Owner" });
    render(<SidebarUser compact={compact} />);
    expect(screen.queryByText("change")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button"));
    await userEvent.click(await screen.findByRole("menuitem", { name: "change" }));
    expect(desktop.change).toHaveBeenCalledOnce();
  },
);

it("opens the setup checklist from the account menu without navigating", async () => {
  desktop.shell = MAC_MAIN;
  currentUser.mockReturnValue(OWNER);
  const open = vi.fn();
  window.addEventListener("agenticos:open-desktop-setup", open);
  try {
    render(<SidebarUser />);
    expect(screen.queryByRole("menuitem", { name: "title" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button"));
    await userEvent.click(await screen.findByRole("menuitem", { name: "title" }));
    expect(open).toHaveBeenCalledOnce();
    expect(desktop.change).not.toHaveBeenCalled();
  } finally {
    window.removeEventListener("agenticos:open-desktop-setup", open);
  }
});

it("opens the custom status from the account menu, outside the menu that closes", async () => {
  currentUser.mockReturnValue(OWNER);
  render(<SidebarUser />);
  await userEvent.click(screen.getByRole("button"));

  await userEvent.click(screen.getByRole("menuitem", { name: "status" }));

  // The stand-in item does not close the menu, which hides the page behind it from
  // the accessibility tree; the dialog being mounted is what this asserts.
  expect(await screen.findByText("custom status")).toBeInTheDocument();
});

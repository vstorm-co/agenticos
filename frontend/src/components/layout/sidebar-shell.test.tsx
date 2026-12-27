import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SidebarShell } from "./sidebar-shell";
import { version } from "../../../package.json";

const auth = vi.hoisted(() => ({ user: { is_app_admin: false } }));
vi.mock("@/stores/auth-store", () => ({
  useAuthStore: (select: (store: typeof auth) => unknown) => select(auth),
}));
beforeEach(() => {
  auth.user.is_app_admin = false;
});

vi.mock("@/components/settings/console-navigation-dialog", () => ({
  ConsoleNavigationDialog: () => <button type="button">Customize sidebar</button>,
}));

/**
 * The blocks are stubbed because this is a test about arrangement, not about
 * their contents - each of those is asserted where it lives. What can go wrong
 * here is positional, and positional mistakes are invisible until the column is
 * full: a long nav that scrolls the organization out of reach, or pushes
 * signing out past the bottom of the screen.
 */
vi.mock("./sidebar-promotions", () => ({
  SidebarPromotions: () => null,
  SidebarDesktopOffer: () => null,
}));
vi.mock("@/hooks/use-sidebar-promotions", () => ({ useSidebarPromotions: () => ({}) }));
vi.mock("@/hooks/use-release-update", () => ({
  useReleaseUpdate: () => ({ data: { latest: null } }),
}));
vi.mock("@/components/layout/sidebar-search", () => ({
  SidebarSearch: () => <button>the search row</button>,
}));
vi.mock("@/components/layout/notification-bell", () => ({
  NotificationBell: () => <button>the bell</button>,
}));
vi.mock("@/components/layout/sidebar-user", () => ({
  SidebarUser: ({ compact }: { compact?: boolean }) => (
    <button>{compact ? "the account avatar" : "the account menu"}</button>
  ),
}));
vi.mock("@/components/layout/organization-switcher", () => ({
  OrganizationSwitcher: ({
    collapsed,
    onNavigate,
  }: {
    collapsed?: boolean;
    onNavigate?: () => void;
  }) => (
    <button onClick={onNavigate}>
      {collapsed ? "the organization avatar" : "the organization switcher"}
    </button>
  ),
}));
vi.mock("@/components/language-switcher", () => ({
  LanguageSwitcherIcon: () => <button>the language switcher</button>,
}));
vi.mock("@/components/theme", () => ({ ThemeToggle: () => <button>the theme toggle</button> }));

function renderShell(
  props: { collapsed?: boolean; onNavigate?: () => void; drawer?: boolean } = {},
) {
  return render(
    <SidebarShell collapsed={props.collapsed} onNavigate={props.onNavigate} drawer={props.drawer}>
      <nav aria-label="Primary">the destinations</nav>
    </SidebarShell>,
  );
}

function follows(earlier: HTMLElement, later: HTMLElement): boolean {
  return Boolean(earlier.compareDocumentPosition(later) & Node.DOCUMENT_POSITION_FOLLOWING);
}

describe("SidebarShell", () => {
  it("shows organization context before chat, search and destinations", () => {
    renderShell();
    const switcher = screen.getByRole("button", { name: "the organization switcher" });
    for (const following of [
      screen.getByRole("link", { name: "New chat" }),
      screen.getByRole("navigation"),
    ]) {
      expect(follows(switcher, following)).toBe(true);
    }
  });

  it("leaves search to the sidebar header", () => {
    renderShell();
    expect(screen.queryByRole("button", { name: "the search row" })).toBeNull();
  });

  it("places navigation customization beside notifications", () => {
    renderShell();
    expect(screen.getByRole("button", { name: "the bell" }).parentElement).toContainElement(
      screen.getByRole("button", { name: "Customize sidebar" }),
    );
  });

  it("leaves customizing to the full column, so the rail's foot is the bell and the account", () => {
    renderShell({ collapsed: true });
    expect(screen.getByRole("button", { name: "the bell" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Customize sidebar" })).toBeNull();
  });

  it("puts the account last", () => {
    renderShell();

    const account = screen.getByRole("button", { name: "the account menu" });
    for (const before of ["the bell"]) {
      expect(follows(screen.getByRole("button", { name: before }), account)).toBe(true);
    }
  });

  it("scrolls the destinations without taking the pinned controls with them", () => {
    // The one rule the column cannot break: with enough entries the list moves,
    // and the strip below it does not.
    renderShell();

    const scroller = screen.getByRole("navigation").parentElement;
    expect(scroller).toHaveClass("overflow-y-auto");
    expect(scroller).not.toContainElement(screen.getByRole("button", { name: "the account menu" }));
    expect(scroller).not.toContainElement(
      screen.getByRole("button", { name: "the organization switcher" }),
    );
  });

  it("keeps the actions out of the destination list", () => {
    // Search is an action and the bell is a notice; neither is a place to be,
    // so neither belongs among the links that say where you are.
    renderShell();

    const nav = screen.getByRole("navigation");
    for (const outside of ["the bell"]) {
      expect(nav).not.toContainElement(screen.getByRole("button", { name: outside }));
    }
  });

  it("keeps the bell at both widths", () => {
    // They are the footer's only two controls now - the language and the theme
    // are named rows in the account menu, where somebody looks for a setting.
    for (const collapsed of [false, true]) {
      const view = renderShell({ collapsed });
      expect(screen.queryByRole("button", { name: "the search row" })).toBeNull();
      expect(screen.getByRole("button", { name: "the bell" })).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "the language switcher" }),
      ).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "the theme toggle" })).not.toBeInTheDocument();
      view.unmount();
    }
  });

  it("leaves the bell to the phone's top bar in the drawer", () => {
    renderShell({ drawer: true });
    expect(screen.getByRole("link", { name: /Guided setup/ })).toHaveAttribute(
      "href",
      "/onboarding",
    );
    expect(screen.queryByRole("button", { name: "the bell" })).not.toBeInTheDocument();
  });

  it("hands the account its compact shape on the rail", () => {
    renderShell({ collapsed: true });

    expect(screen.getByRole("button", { name: "the account avatar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "the organization avatar" })).toBeInTheDocument();
    expect(
      follows(
        screen.getByRole("button", { name: "the organization avatar" }),
        screen.getByRole("navigation"),
      ),
    ).toBe(true);
  });

  it("lets organization selection dismiss the mobile navigation", () => {
    const onNavigate = vi.fn();
    renderShell({ onNavigate });

    fireEvent.click(screen.getByRole("button", { name: "the organization switcher" }));

    expect(onNavigate).toHaveBeenCalledOnce();
  });

  it("draws no collapse control, which belongs on the column's own title bar", () => {
    // `AppSidebar` puts it beside the brand. The slide-over has no equivalent
    // and needs none: a drawer somebody opened on purpose has the width.
    renderShell();

    expect(screen.queryByRole("button", { name: "the collapse control" })).not.toBeInTheDocument();
  });
});

it("keeps the running console version out of the column when nothing is newer", () => {
  // Since round 3 the number is the account menu's last line; the column only
  // shows an update waiting (console-version.test.tsx).
  auth.user.is_app_admin = true;
  renderShell();
  expect(screen.queryByText(`v${version}`)).toBeNull();
});

it("leaves the running console version out of a member's column", () => {
  renderShell();
  expect(screen.queryByLabelText(`Console version ${version}`)).toBeNull();
});

it.each([false, true])(
  "keeps New chat reachable and dismisses the drawer (collapsed=%s)",
  (collapsed) => {
    const onNavigate = vi.fn();
    renderShell({ collapsed, onNavigate });
    const shortcut = screen.getByRole("link", { name: "New chat" });
    expect(shortcut).toHaveAttribute("href", "/chat?new=workspace");
    if (collapsed) {
      expect(shortcut).toHaveAttribute("title", "New chat");
      expect(shortcut.textContent).toBe("");
    }
    fireEvent.click(shortcut);
    expect(onNavigate).toHaveBeenCalledOnce();
  },
);

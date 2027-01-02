import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ConsolePresentationContext } from "@/components/settings/console-experience-provider";
import { scrollWithin } from "@/lib/scroll-within";
import { Perm } from "@/types/permissions";
import { NAV_GROUPS, SidebarNav, isActive, navigationCollapsed } from "./app-sidebar";

vi.mock("@/lib/scroll-within", () => ({ scrollWithin: vi.fn() }));

const can = vi.fn<(permission: string) => boolean>();
const currentPath = vi.fn<() => string>(() => "/dashboard");
const currentUser = vi.fn<() => { is_app_admin?: boolean } | null>(() => ({}));

vi.mock("next/navigation", () => ({
  usePathname: () => currentPath(),
  // next-intl's createNavigation wraps these at module scope; see `vitest.setup.ts`.
  redirect: vi.fn(),
  permanentRedirect: vi.fn(),
}));
vi.mock("next-intl", async () => ({
  useTranslations: (await import("@/test-utils/intl")).keyTranslations(),
}));
vi.mock("@/hooks/use-organizations", () => ({ useRoomsEnabled: () => true }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can }) }));
const recentProjects = vi.fn<() => { id: string; name: string; has_unread_chats?: boolean }[]>(
  () => [],
);
vi.mock("@/hooks/use-projects", () => ({
  useProjects: () => ({ projects: recentProjects() }),
}));
const waiting = vi.fn<() => { id: string }[]>(() => []);
vi.mock("@/hooks/use-suggestions", () => ({ useSuggestions: () => ({ suggestions: waiting() }) }));
const matters = vi.fn<() => number>(() => 0);
vi.mock("@/hooks/use-notifications", () => ({
  useNotificationInbox: () => ({ notifications: Array.from({ length: matters() }) }),
}));
const approvals = vi.fn<() => number>(() => 0);
vi.mock("@/hooks/use-pending-approvals", () => ({
  usePendingApprovals: () => ({ count: approvals() }),
}));
const questions = vi.fn<() => number>(() => 0);
vi.mock("@/hooks/use-waiting-chat-questions", () => ({
  useWaitingChatQuestions: () => ({ count: questions() }),
}));
vi.mock("@/components/inbox/unread-count", () => ({
  UnreadChatsCount: () => null,
  UnreadRoomsCount: () => null,
}));
const workflowQuestions = vi.fn<() => number>(() => 0);
vi.mock("@/hooks/use-waiting-workflow-questions", () => ({
  useWaitingWorkflowQuestions: () => ({ count: workflowQuestions() }),
}));
const sidebar = {
  openGroups: [] as string[],
  toggleGroup: vi.fn<(key: string) => void>(),
};
vi.mock("@/stores", () => ({
  useAuthStore: () => ({ user: currentUser() }),
  useSidebarStore: <T,>(select: (state: typeof sidebar) => T) => select(sidebar),
}));

beforeEach(() => {
  approvals.mockReturnValue(0);
  questions.mockReturnValue(0);
  workflowQuestions.mockReturnValue(0);
});

function renderNav() {
  return render(<SidebarNav />);
}

/** The column of a person who picked their own entries: every group, as it was picked. */
const ownColumn = () => (
  <ConsolePresentationContext.Provider
    value={{
      navigation: null,
      ownNavigation: true,
      dashboardDefault: null,
      pending: false,
      desktopInstallPrompt: false,
      productNotices: false,
      problem: false,
    }}
  >
    <SidebarNav />
  </ConsolePresentationContext.Provider>
);
const renderOwn = () => render(ownColumn());

describe("isActive", () => {
  it("lights the entry for the page you are on", () => {
    expect(isActive("/agents", "/agents")).toBe(true);
  });

  it("keeps a section lit on its detail pages", () => {
    // Otherwise opening one agent makes the sidebar claim you are nowhere.
    expect(isActive("/agents/abc-123", "/agents")).toBe(true);
  });

  it("keeps a two-letter section lit on its detail pages", () => {
    // The reported bug: the locale prefix used to be stripped by shape rather
    // than by name, so `/kb` was mistaken for a locale and eaten - leaving
    // `/5eacffcc-…`, which is inside nothing. Both the list and the detail page
    // showed a sidebar with no entry lit at all.
    expect(isActive("/kb", "/kb")).toBe(true);
    expect(isActive("/kb/5eacffcc-873e-42fe-a73a-32cd19322d00", "/kb")).toBe(true);
  });

  it("ignores the locale prefix", () => {
    // `/en/agents` and `/agents` are the same page; without this every entry
    // goes dark for anyone not on the default locale.
    expect(isActive("/en/agents", "/agents")).toBe(true);
    expect(isActive("/pl/agents/abc", "/agents")).toBe(true);
    expect(isActive("/pl/kb/abc", "/kb")).toBe(true);
  });

  it("does not light a section on a route that merely starts the same way", () => {
    expect(isActive("/agents-archive", "/agents")).toBe(false);
  });

  it("gives a sub-route to the entry that owns it, not to the one above it", () => {
    // The one case a prefix gets wrong, and the reason the rule is stated once
    // here rather than as a flag every future entry has to remember.
    const hrefs = ["/settings", "/settings/providers"];

    expect(isActive("/settings/providers", "/settings/providers", hrefs)).toBe(true);
    expect(isActive("/settings/providers", "/settings", hrefs)).toBe(false);
    expect(isActive("/settings/providers/openai", "/settings", hrefs)).toBe(false);
  });

  it("returns a sub-route to the entry above once nothing more specific claims it", () => {
    // Deleting the more specific entry must be enough; no second edit.
    expect(isActive("/settings/providers", "/settings", ["/settings"])).toBe(true);
    expect(isActive("/settings/profile", "/settings", ["/settings", "/settings/providers"])).toBe(
      true,
    );
  });
});

describe("SidebarNav", () => {
  it("limits the phone chat menu to conversations, rooms and inbox until Developer is selected", () => {
    can.mockReturnValue(true);
    const { rerender } = render(<SidebarNav chatOnly />);
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
      "/inbox",
      "/chat",
      "/room",
    ]);
    rerender(<SidebarNav chatOnly embeddedChats />);
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
      "/inbox",
      "/room",
    ]);
    rerender(<SidebarNav chatOnly={false} />);
    expect(screen.getByRole("link", { name: "agents" })).toBeVisible();
  });

  it("links directly between the localised room and chat pages", () => {
    currentPath.mockReturnValue("/pl/room");
    render(<SidebarNav chatOnly />);
    const rooms = screen.getByRole("link", { name: "rooms" });
    expect(rooms).toHaveAttribute("aria-current", "page");
    expect(rooms).toHaveAttribute("href", "/pl/room");
    expect(screen.getByRole("link", { name: "chat" })).toHaveAttribute("href", "/pl/chat");
    currentPath.mockReturnValue("/dashboard");
  });

  it("shows every destination the caller is entitled to", () => {
    can.mockReturnValue(true);
    sidebar.openGroups = ["knowledge", "monitoring"];

    renderOwn();

    for (const label of ["dashboard", "chat", "agents", "skills", "activity", "routines"]) {
      expect(screen.getByRole("link", { name: label })).toBeInTheDocument();
    }
  });

  it("lists every section under its heading, the rarer ones folded, with no More", () => {
    can.mockReturnValue(true);
    sidebar.openGroups = [];
    renderNav();
    expect(screen.getByRole("link", { name: "agents" })).toBeVisible();
    expect(screen.getByRole("link", { name: "datasets" })).toBeVisible();
    for (const name of ["knowledge", "monitoring", "connections"])
      expect(screen.getByRole("button", { name })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "more" })).toBeNull();
  });

  it("opens the section holding the page you are on", () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/vault");
    renderNav();
    expect(screen.getByRole("button", { name: "connections" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByRole("link", { name: "vault" })).toHaveAttribute("aria-current", "page");
    currentPath.mockReturnValue("/dashboard");
  });

  it("hides what the caller's role does not allow", () => {
    // Presentation, not enforcement - but a link that can only refuse them is
    // an invitation to try something that cannot work.
    can.mockImplementation(
      (permission) => permission !== "skills:view" && permission !== "event_sources:view",
    );

    renderOwn();

    expect(screen.queryByRole("link", { name: "skills" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "eventSources" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "agents" })).toBeInTheDocument();
  });

  it("shows the Vault to anyone who can view secrets, without connections:manage", () => {
    // The backend gates the Vault's listing on secrets:view; a Member holds it
    // at OWN scope but never holds connections:manage. Gating the nav on the
    // latter hid the Vault from everyone below admin.
    can.mockImplementation((permission) => permission === "secrets:view");
    sidebar.openGroups = ["connections"];

    renderOwn();

    expect(screen.getByRole("link", { name: "vault" })).toBeInTheDocument();
  });

  it("hides the Vault when the caller cannot even list secrets", () => {
    can.mockImplementation((permission) => permission === "connections:manage");
    sidebar.openGroups = ["connections"];

    renderOwn();

    expect(screen.queryByRole("link", { name: "vault" })).not.toBeInTheDocument();
  });

  it("reveals nothing while permissions are still loading", () => {
    // `can()` answers false until they arrive, so the nav fills in rather than
    // briefly offering entries that are about to vanish.
    can.mockReturnValue(false);

    renderNav();

    expect(screen.queryByRole("link", { name: "agents" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "dashboard" })).toBeInTheDocument();
  });

  it("keeps the overview available without management permissions", () => {
    // A "Build" label above empty space reads as a broken page.
    can.mockReturnValue(false);

    renderNav();

    expect(screen.getByRole("link", { name: "dashboard" })).toBeInTheDocument();
  });

  it("leaves deployment administration in the account menu for every account", () => {
    can.mockReturnValue(true);
    currentUser.mockReturnValue({ is_app_admin: false });

    const { unmount } = renderNav();
    expect(screen.queryByRole("link", { name: "adminOverview" })).not.toBeInTheDocument();
    unmount();

    currentUser.mockReturnValue({ is_app_admin: true });
    renderNav();
    expect(screen.queryByRole("link", { name: "adminOverview" })).not.toBeInTheDocument();
  });

  it("marks the current page for assistive technology", () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/agents");

    renderNav();

    expect(screen.getByRole("link", { name: "agents" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "chat" })).not.toHaveAttribute("aria-current");
  });

  it("folds a set-up-once group to its heading until somebody opens it", () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/dashboard");
    sidebar.openGroups = [];

    renderOwn();

    expect(screen.queryByRole("link", { name: "mcpServers" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "connections" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(screen.getByRole("button", { name: "connections" }).querySelector("svg")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "connections" }));
    expect(sidebar.toggleGroup).toHaveBeenCalledWith("connections");
  });

  it("never folds the group holding the page you are on", () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/channels");
    sidebar.openGroups = [];

    renderOwn();

    expect(screen.getByRole("link", { name: "channels" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "connections" })).toBeDisabled();
  });

  it("shows the Integrations catalog for the persisted mcpServers navigation entry", () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/mcp-servers");

    render(
      <ConsolePresentationContext.Provider
        value={{
          navigation: ["mcpServers"],
          dashboardDefault: null,
          pending: false,
          desktopInstallPrompt: false,
          productNotices: false,
          problem: false,
        }}
      >
        <SidebarNav />
      </ConsolePresentationContext.Provider>,
    );

    expect(screen.getByRole("link", { name: "mcpServers" })).toHaveAttribute(
      "href",
      "/mcp-servers",
    );
  });

  it("leaves organizations and groups to the organization switcher even after an old rail preference", () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/orgs/example/members");
    sidebar.openGroups = ["organization"];
    renderNav();
    expect(screen.queryByRole("link", { name: "groups" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "organizations" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "organization" })).not.toBeInTheDocument();
  });

  it("lists the reader's recent projects above all of them, lighting the one open", () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/projects/p-2");
    recentProjects.mockReturnValue([
      { id: "p-1", name: "Q3 launch" },
      { id: "p-2", name: "treasury" },
    ]);

    renderNav();

    expect(screen.getByRole("link", { name: /Q3 launch/ })).toHaveAttribute(
      "href",
      "/projects/p-1",
    );
    expect(screen.getByRole("link", { name: /treasury/ })).toHaveAttribute("aria-current", "page");
    // The list entry lights on its own page only, not under every project.
    expect(screen.getByRole("link", { name: "allProjects" })).not.toHaveAttribute("aria-current");
    expect(screen.getByText("T")).toBeInTheDocument();
    recentProjects.mockReturnValue([]);
  });

  it("limits recent projects to three and marks unseen answers in the column and rail", () => {
    can.mockReturnValue(true);
    recentProjects.mockReturnValue([
      { id: "p-1", name: "Newest", has_unread_chats: true },
      { id: "p-2", name: "Second" },
      { id: "p-3", name: "Third" },
      { id: "p-4", name: "Older" },
    ]);
    const { unmount } = renderNav();
    expect(screen.getByRole("link", { name: /Newest/ })).toBeInTheDocument();
    expect(screen.queryByText("Older")).toBeNull();
    expect(screen.getByRole("img", { name: "unread" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "allProjects" })).toBeInTheDocument();
    unmount();
    render(<SidebarNav collapsed />);
    expect(screen.queryByRole("link", { name: /Newest/ })).toBeNull();
    expect(
      within(screen.getByRole("link", { name: "allProjects" })).getByRole("img", {
        name: "unread",
      }),
    ).toBeInTheDocument();
    recentProjects.mockReturnValue([]);
  });

  it("keeps the daily pages on the rail and everything else under one More", async () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/dashboard");
    // A group left open in the column adds nothing to the rail.
    sidebar.openGroups = ["connections"];

    render(<SidebarNav collapsed />);

    expect(screen.getAllByRole("link").map((link) => link.getAttribute("title"))).toEqual([
      "dashboard",
      "inbox",
      "explore",
      "chat",
      "rooms",
      "allProjects",
      "agents",
    ]);
    await userEvent.click(screen.getByRole("button", { name: "more" }));
    for (const name of ["workflows", "knowledgeBases", "mcpServers"])
      expect(await screen.findByRole("menuitem", { name })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "agents" })).not.toBeInTheDocument();
    sidebar.openGroups = [];
  });

  it("shows the page you are on while the rail otherwise leaves it to More", async () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/vault");
    render(<SidebarNav collapsed />);
    expect(screen.getByRole("link", { name: "vault" })).toHaveAttribute("aria-current", "page");
    await userEvent.click(screen.getByRole("button", { name: "more" }));
    expect(await screen.findByRole("menuitem", { name: "mcpServers" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "vault" })).not.toBeInTheDocument();
    currentPath.mockReturnValue("/dashboard");
  });

  it("lights Projects on the rail inside a project, whose own row is not there", () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/projects/p-1");
    render(<SidebarNav collapsed />);
    expect(screen.getByRole("link", { name: "allProjects" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    currentPath.mockReturnValue("/dashboard");
  });

  it("runs the caller's callback on navigation, so the drawer can close", () => {
    can.mockReturnValue(true);
    const onNavigate = vi.fn();

    render(<SidebarNav onNavigate={onNavigate} />);
    screen.getByRole("link", { name: "chat" }).click();

    expect(onNavigate).toHaveBeenCalled();
  });
});

describe("the navigation definition", () => {
  const hrefs = NAV_GROUPS.flatMap((group) => group.items.map((item) => item.href));
  const lit = (path: string) => hrefs.filter((href) => isActive(path, href));

  it("lights exactly one entry on every destination it declares", () => {
    // Guards the real table, not a hypothetical one: a new entry that shadows an
    // existing section, or is shadowed by it, fails here rather than in a
    // browser.
    for (const href of hrefs) expect(lit(href), href).toEqual([href]);
  });

  it("lights exactly one entry on a sub-page of every destination", () => {
    for (const href of hrefs) expect(lit(`${href}/1e0a`), href).toEqual([href]);
  });

  it("lights nothing on a page no entry owns", () => {
    // /profile and /billing are reached from the account menu; claiming a
    // section for them would be a lie, not a nicety.
    expect(lit("/profile")).toEqual([]);
    expect(lit("/agents-archive")).toEqual([]);
  });

  it("has no duplicate destinations", () => {
    // Two entries pointing at one page means two of them light up at once.
    const hrefs = NAV_GROUPS.flatMap((group) => group.items.map((item) => item.href));

    expect(new Set(hrefs).size).toBe(hrefs.length);
  });

  it("gives every platform destination a permission to hide behind", () => {
    // Dashboard, Chat, Rooms and Organizations are open to any member by design, and so
    // is Documents: it lists the files an agent kept *for the person looking*,
    // and the backend narrows it to what they are part of - a permission here
    // would hide somebody's own files behind an operator's authority. Groups too:
    // any member reads them, because a group is what somebody shares with (#2072).
    // The inbox holds only what was brought to the person looking (#2301).
    // Integrations lets any member connect their own accounts.
    // Everything else must state what it needs, or a Viewer is shown pages that
    // will refuse them.
    const open = new Set([
      "dashboard",
      "inbox",
      "explore",
      "chat",
      "rooms",
      "backgroundWork",
      "organizations",
      "groups",
      "documents",
      "mcpServers",
    ]);
    const unguarded = NAV_GROUPS.filter((group) => !group.adminOnly)
      .flatMap((group) => group.items)
      .filter((item) => !item.permission && !open.has(item.labelKey));

    expect(unguarded).toEqual([]);
  });
});

describe("the inbox count (#2301)", () => {
  it("marks what waits with a dot, never a number, in the column and on the rail", () => {
    can.mockReturnValue(true);
    waiting.mockReturnValue([{ id: "s1" }, { id: "s2" }]);
    const { unmount } = render(<SidebarNav />);
    expect(screen.getByLabelText("inboxCount")).toBeEmptyDOMElement();
    unmount();

    render(<SidebarNav collapsed />);
    expect(screen.getByLabelText("inboxCount")).toBeEmptyDOMElement();
  });

  it.each([
    ["an approval", approvals],
    ["a question", questions],
    ["a workflow's question", workflowQuestions],
  ])("is marked by %s waiting on the reader alone", (_, source) => {
    can.mockReturnValue(true);
    waiting.mockReturnValue([]);
    source.mockReturnValue(1);
    render(<SidebarNav />);
    expect(screen.getByLabelText("inboxCount")).toBeInTheDocument();
    source.mockReturnValue(0);
  });

  it("shows nothing when nothing waits", () => {
    can.mockReturnValue(true);
    waiting.mockReturnValue([]);
    render(<SidebarNav />);
    expect(screen.queryByLabelText("inboxCount")).toBeNull();
  });
});

describe("daily-work navigation", () => {
  it("keeps the overview first and automation directly below agents", () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/chat");
    sidebar.openGroups = [];
    renderNav();
    const hrefs = screen.getAllByRole("link").map((link) => link.getAttribute("href"));
    expect(hrefs.slice(0, 11)).toEqual([
      "/dashboard",
      "/inbox",
      "/explore",
      "/chat",
      "/room",
      "/projects?new=1",
      "/projects",
      "/agents",
      "/workflows",
      "/routines",
      "/event-sources",
    ]);
    expect(screen.queryByRole("link", { name: "backgroundWork" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "build" })).not.toBeInTheDocument();
  });

  it("folds knowledge until opened and always reveals its active destination", () => {
    can.mockReturnValue(true);
    currentPath.mockReturnValue("/chat");
    sidebar.openGroups = [];
    const { rerender } = renderOwn();
    expect(screen.getByRole("button", { name: "knowledge" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(screen.queryByRole("link", { name: "skills" })).not.toBeInTheDocument();
    const hiddenLink = screen.getByRole("link", { name: "skills", hidden: true });
    expect(hiddenLink.closest("[inert]")).toHaveAttribute("aria-hidden", "true");
    sidebar.openGroups = ["knowledge"];
    rerender(ownColumn());
    expect(screen.getByRole("link", { name: "skills" })).toBe(hiddenLink);
    expect(hiddenLink.closest("[inert]")).toBeNull();
    sidebar.openGroups = [];
    currentPath.mockReturnValue("/skills");
    rerender(ownColumn());
    expect(screen.getByRole("link", { name: "skills" })).toBe(hiddenLink);
    expect(screen.getByRole("button", { name: "knowledge" })).toBeDisabled();
  });
});

it("keeps the active destination in view when collapsing the navigation", () => {
  can.mockReturnValue(true);
  currentPath.mockReturnValue("/agents");
  const view = render(<SidebarNav />);
  vi.mocked(scrollWithin).mockClear();
  view.rerender(<SidebarNav collapsed />);
  expect(scrollWithin).toHaveBeenCalledWith(
    screen.getByRole("link", { name: "agents" }),
    "nearest",
    "instant",
  );
  currentPath.mockReturnValue("/dashboard");
});

it("keeps the current page in view as late rows push it down, until the reader scrolls", () => {
  // Round 3: projects and the setup card arrive after the first render.
  let grew: ResizeObserverCallback = () => undefined;
  const observe = vi.fn();
  const Observer = vi.fn(function (this: unknown, callback: ResizeObserverCallback) {
    grew = callback;
    return { observe, unobserve: vi.fn(), disconnect: vi.fn() };
  });
  vi.stubGlobal("ResizeObserver", Observer);
  can.mockReturnValue(true);
  currentPath.mockReturnValue("/agents");
  render(<SidebarNav />);
  const active = screen.getByRole("link", { name: "agents" });
  // The setup card sits under the scroller and shrinks it without resizing the list.
  const list = screen.getByRole("navigation", { name: "primary" });
  expect(observe).toHaveBeenCalledWith(list.parentElement);
  vi.mocked(scrollWithin).mockClear();
  grew([], {} as ResizeObserver);
  expect(scrollWithin).toHaveBeenCalledWith(active, "nearest", "instant");

  vi.mocked(scrollWithin).mockClear();
  fireEvent.wheel(active);
  grew([], {} as ResizeObserver);
  expect(scrollWithin).not.toHaveBeenCalled();
  vi.unstubAllGlobals();
  currentPath.mockReturnValue("/dashboard");
});

it("reports a failed navigation policy and lets the reader retry", () => {
  const retry = vi.fn();
  render(
    <ConsolePresentationContext.Provider
      value={{
        navigation: [],
        dashboardDefault: null,
        pending: false,
        desktopInstallPrompt: false,
        productNotices: false,
        problem: true,
        retry,
      }}
    >
      <SidebarNav />
    </ConsolePresentationContext.Provider>,
  );
  expect(screen.getByRole("alert")).toHaveTextContent("loadError");
  expect(screen.queryByRole("link", { name: "chat" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "retry" }));
  expect(retry).toHaveBeenCalledOnce();
});

describe("the More row", () => {
  function renderWithHidden(
    hiddenNavigation: string[],
    props: { collapsed?: boolean; onNavigate?: () => void } = {},
  ) {
    return render(
      <ConsolePresentationContext.Provider
        value={{
          navigation: ["dashboard", "chat"],
          hiddenNavigation,
          dashboardDefault: null,
          pending: false,
          desktopInstallPrompt: false,
          productNotices: false,
          problem: false,
        }}
      >
        <SidebarNav {...props} />
      </ConsolePresentationContext.Provider>,
    );
  }

  it("lists exactly the hidden pages the reader may open, in the sidebar's order", async () => {
    // Skills is hidden too, but this reader cannot view skills: the full
    // sidebar would not have shown it, so More must not either.
    can.mockImplementation((permission) => permission !== Perm.skillsView);
    renderWithHidden(["skills", "eventSources", "agents"]);

    expect(screen.queryByRole("link", { name: "agents" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "more" }));

    const menu = await screen.findByRole("menu");
    expect(menu).not.toHaveClass("md:w-[28rem]");
    expect(
      within(menu)
        .getAllByRole("menuitem")
        .map((item) => item.textContent),
    ).toEqual(["agents", "eventSources"]);
    expect(within(menu).getByRole("menuitem", { name: "agents" })).toHaveAttribute(
      "href",
      "/agents",
    );
  });

  it("flows whole sections in reading order when many destinations are hidden", async () => {
    can.mockReturnValue(true);
    const destinations = [
      "explore",
      "agents",
      "workflows",
      "routines",
      "eventSources",
      "datasets",
      "knowledgeBases",
      "tables",
      "skills",
      "context",
    ];
    renderWithHidden(destinations);
    await userEvent.click(screen.getByRole("button", { name: "more" }));
    const menu = await screen.findByRole("menu");
    expect(menu).toHaveClass("md:w-[28rem]");
    expect(
      within(menu)
        .getAllByRole("menuitem")
        .map((item) => item.textContent),
    ).toEqual(destinations);
    const [main, build, knowledge] = within(menu).getAllByRole("group");
    expect(main).toHaveClass("[column-span:all]");
    expect(build).toHaveClass("break-inside-avoid-column");
    expect(knowledge).toHaveClass("break-inside-avoid-column");
  });

  it("is absent when the reader's selection hides nothing", () => {
    can.mockReturnValue(true);
    renderWithHidden([]);
    expect(screen.queryByRole("button", { name: "more" })).not.toBeInTheDocument();
  });

  it("is absent when everything hidden is something the reader may not open", () => {
    can.mockImplementation((permission) => permission !== Perm.skillsView);
    renderWithHidden(["skills"]);
    expect(screen.queryByRole("button", { name: "more" })).not.toBeInTheDocument();
  });

  it("keeps its name on the rail and closes the drawer when a page is chosen", async () => {
    can.mockReturnValue(true);
    const onNavigate = vi.fn();
    renderWithHidden(["agents"], { collapsed: true, onNavigate });

    const trigger = screen.getByRole("button", { name: "more" });
    expect(trigger).toHaveAttribute("title", "more");
    expect(trigger).not.toHaveTextContent("more");
    await userEvent.click(trigger);
    await userEvent.click(await screen.findByRole("menuitem", { name: "agents" }));
    expect(onNavigate).toHaveBeenCalledOnce();
  });
});

describe("navigationCollapsed", () => {
  const base = { automatic: false, preferRail: false, stored: false, chatExpanded: false };

  it("is always a rail where the window is too narrow for the column", () => {
    expect(navigationCollapsed({ ...base, automatic: true, chatExpanded: true })).toBe(true);
  });

  it("follows the stored preference away from the chat", () => {
    expect(navigationCollapsed(base)).toBe(false);
    expect(navigationCollapsed({ ...base, stored: true })).toBe(true);
  });

  it("starts the chat on the rail and keeps a widening made there, whatever elsewhere says", () => {
    expect(navigationCollapsed({ ...base, preferRail: true })).toBe(true);
    expect(navigationCollapsed({ ...base, preferRail: true, chatExpanded: true })).toBe(false);
    expect(
      navigationCollapsed({ ...base, preferRail: true, stored: true, chatExpanded: true }),
    ).toBe(false);
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { useSidebarStore } from "@/stores/sidebar-store";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ADMIN_TABS } from "@/app/[locale]/(dashboard)/admin/admin-tabs";
import { SETTINGS_TABS } from "@/app/[locale]/(dashboard)/settings/settings-tabs";
import { ConsolePresentationContext } from "@/components/settings/console-experience-provider";
import { nav } from "@/../messages/en.json";
import { NAV_GROUPS } from "./app-sidebar";
import { CommandPalette } from "./command-palette";
import { apiClient } from "@/lib/api-client";

const can = vi.fn<(permission: string) => boolean>();
const currentUser = vi.fn<() => { is_app_admin?: boolean } | null>(() => ({
  is_app_admin: false,
}));
const push = vi.fn();

vi.mock("next-intl", async () => ({
  useTranslations: (await import("@/test-utils/intl")).keyTranslations(),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  // next-intl's createNavigation wraps these at module scope; see `vitest.setup.ts`.
  redirect: vi.fn(),
  permanentRedirect: vi.fn(),
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can }) }));
vi.mock("@/hooks", () => ({ useAuth: () => ({ user: currentUser(), logout: vi.fn() }) }));
vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn() } }));

const ANSWERS: Record<string, unknown> = {
  "/projects?skip=0&limit=6": { items: [{ id: "p1", name: "Launch" }], total: 1 },
  "/agents": { items: [{ id: "a1", name: "Getting Started", slug: "getting-started" }], total: 1 },
  "/kb": { items: [{ id: "k1", name: "E2E Handbook" }], total: 1 },
  "/conversations": { items: [{ id: "c1", title: "Refund policy" }] },
};

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

/** Mounted closed, then opened the way the sidebar button opens it. */
async function openPalette(palette = <CommandPalette />) {
  render(palette, { wrapper });
  act(() => window.dispatchEvent(new CustomEvent("command-palette:open")));
  await screen.findByRole("dialog", { name: "commandPalette" });
}

beforeEach(() => {
  vi.clearAllMocks();
  can.mockReturnValue(true);
  currentUser.mockReturnValue({ is_app_admin: false });
  vi.mocked(apiClient.get).mockImplementation((endpoint: string) =>
    endpoint in ANSWERS
      ? Promise.resolve(ANSWERS[endpoint])
      : Promise.reject(new Error(`no such endpoint in this platform: ${endpoint}`)),
  );
});

describe("the palette's destinations", () => {
  /**
   * The bug this suite exists for.
   *
   * The palette used to restate the navigation, and the restatement fell
   * behind: Agents, Skills, Activity, Vault and MCP servers were reachable from
   * the sidebar and not from ⌘K. Deriving the list is the fix; this is what
   * keeps it derived, because the next person to add a destination will add it
   * to `NAV_GROUPS` and nowhere else.
   */
  it("offers every destination the sidebar offers", async () => {
    // An admin holding everything, so the assertion covers the whole table
    // rather than the part today's default caller happens to be shown.
    currentUser.mockReturnValue({ is_app_admin: true });

    await openPalette();

    for (const item of NAV_GROUPS.flatMap((group) => group.items)) {
      expect(await screen.findByRole("option", { name: item.labelKey })).toBeInTheDocument();
    }
  });

  it("hides a destination the caller's role does not allow", async () => {
    // The sidebar filters these out; a palette that did not would hand a Viewer
    // the page the sidebar just declined to offer them.
    can.mockImplementation((permission) => permission !== "skills:view");

    await openPalette();

    expect(screen.queryByRole("option", { name: "skills" })).not.toBeInTheDocument();
    expect(screen.getByRole("option", { name: "agents" })).toBeInTheDocument();
  });

  it("keeps the admin section for platform admins only", async () => {
    await openPalette();
    expect(screen.queryByRole("option", { name: "adminOverview" })).not.toBeInTheDocument();

    currentUser.mockReturnValue({ is_app_admin: true });
    await openPalette();
    expect(await screen.findByRole("option", { name: "adminOverview" })).toBeInTheDocument();
  });

  it("offers each section page exactly once", async () => {
    // `/admin` is both a primary destination and the admin section's own index.
    // Listed from both tables it appears twice, and the second one is dead
    // weight the reader has to tell apart from the first.
    currentUser.mockReturnValue({ is_app_admin: true });

    await openPalette();

    expect(await screen.findAllByRole("option", { name: "adminOverview" })).toHaveLength(1);
    expect(screen.getAllByRole("option", { name: "profile" })).toHaveLength(1);
  });

  it("omits Settings when the role's search navigation hides them", async () => {
    await openPalette(
      <ConsolePresentationContext.Provider
        value={{
          dashboardDefault: null,
          pending: false,
          navigation: ["chat", "inbox", "allProjects", "documents"],
          settingsInSearch: false,
          desktopInstallPrompt: true,
          productNotices: true,
          problem: false,
        }}
      >
        <CommandPalette />
      </ConsolePresentationContext.Provider>,
    );

    expect(screen.getByRole("option", { name: "chat" })).toBeVisible();
    expect(screen.queryByRole("group", { name: "settingsSection" })).toBeNull();
    expect(screen.queryByRole("option", { name: "accountSecurity" })).toBeNull();
  });

  it("shows desktop Settings only in the desktop app", async () => {
    await openPalette();
    expect(screen.getByRole("option", { name: "accountSecurity" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "desktopApp" })).toBeNull();
    cleanup();

    vi.stubGlobal("__AGENTICOS_SHELL__", {
      platform: "macos",
      version: "1.0.0",
      window: "main",
      vibrancy: false,
    });
    try {
      await openPalette();
      expect(screen.getByRole("option", { name: "desktopApp" })).toBeVisible();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("lists recent chats before the pages, and API docs outside quick actions", async () => {
    await openPalette();
    await screen.findByRole("option", { name: "Refund policy" });
    const headings = Array.from(document.querySelectorAll("[cmdk-group-heading]")).map(
      (node) => node.textContent,
    );
    expect(headings.slice(0, 2)).toEqual(["quickActions", "conversations"]);
    const quick = screen.getByRole("group", { name: "quickActions" });
    expect(quick).not.toHaveTextContent("apiDocs");
    expect(screen.getByRole("group", { name: "account" })).toHaveTextContent("apiDocs");
  });

  it("draws an agent's face, not a robot glyph", async () => {
    await openPalette();
    const agent = await screen.findByRole("option", { name: "Getting Started" });
    expect(agent.querySelector("[data-agent-avatar='a1']")).not.toBeNull();
  });

  it("sends the API docs to the backend that serves them", async () => {
    // The frontend has no /docs route. The old entry opened its 404 page.
    const openWindow = vi.spyOn(window, "open").mockReturnValue(null);
    await openPalette();

    act(() => screen.getByRole("option", { name: "apiDocs" }).click());

    expect(openWindow).toHaveBeenCalledWith(
      expect.stringMatching(/^https?:\/\/.+\/docs$/),
      "_blank",
      "noopener,noreferrer",
    );
  });
});

describe("the palette's named entities", () => {
  it("finds an agent by name and opens that agent", async () => {
    await openPalette();

    const agent = await screen.findByRole("option", { name: "Getting Started" });
    act(() => agent.click());

    expect(push).toHaveBeenCalledWith("/agents/a1");
  });

  it("finds a knowledge base and a conversation", async () => {
    await openPalette();

    expect(await screen.findByRole("option", { name: "E2E Handbook" })).toBeInTheDocument();
    expect(await screen.findByRole("option", { name: "Refund policy" })).toBeInTheDocument();
  });

  it("asks for nothing at all until it is opened", () => {
    // It is mounted on every page. Three requests per navigation to fill a
    // dialog nobody opened is the cost of getting this wrong.
    render(<CommandPalette />, { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it.each(["pointer", "keyboard"])(
    "exposes an unavailable entity read and retries only that source via %s",
    async (method) => {
      let broken = true;
      vi.mocked(apiClient.get).mockImplementation(async (endpoint: string) => {
        if (endpoint === "/agents" && broken) throw new Error("internal details stay private");
        return ANSWERS[endpoint];
      });
      await openPalette();
      expect(await screen.findByRole("alert")).toHaveTextContent("searchUnavailable");
      expect(screen.queryByText("internal details stay private")).toBeNull();
      expect(await screen.findByRole("option", { name: "E2E Handbook" })).toBeVisible();
      broken = false;
      const retry = screen.getByRole("button", { name: "retry" });
      if (method === "pointer") await userEvent.click(retry);
      else {
        retry.focus();
        await userEvent.keyboard("{Enter}");
      }
      expect(push).not.toHaveBeenCalled();
      expect(await screen.findByRole("option", { name: "Getting Started" })).toBeVisible();
      expect(apiClient.get).toHaveBeenCalledTimes(5);
      expect(vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === "/kb")).toHaveLength(
        1,
      );
      expect(
        vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === "/conversations"),
      ).toHaveLength(1);
    },
  );

  it("does not render cached names after their permission is withdrawn", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const view = render(
      <QueryClientProvider client={client}>
        <CommandPalette />
      </QueryClientProvider>,
    );
    act(() => window.dispatchEvent(new CustomEvent("command-palette:open")));
    expect(await screen.findByRole("option", { name: "Getting Started" })).toBeVisible();
    can.mockImplementation(
      (permission) => !["agents:view", "collections:view"].includes(permission),
    );
    view.rerender(
      <QueryClientProvider client={client}>
        <CommandPalette />
      </QueryClientProvider>,
    );
    expect(screen.queryByRole("option", { name: "Getting Started" })).toBeNull();
    expect(screen.queryByRole("option", { name: "E2E Handbook" })).toBeNull();
  });

  it("does not ask for entities the caller may not see", async () => {
    can.mockImplementation((permission) => permission !== "collections:view");

    await openPalette();

    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/agents"));
    expect(vi.mocked(apiClient.get).mock.calls.map(([endpoint]) => endpoint)).not.toContain("/kb");
  });
});

describe("the tab tables", () => {
  it("names a message the catalog holds for every settings and admin page", () => {
    // Both tables used to hold the English word, and the palette carried a
    // second table mapping each route back to a `nav` key so that *it* could be
    // translated - the tab row itself never was (#425). The type now says these
    // are keys; only the catalog can say they are keys that resolve, and a key
    // that does not renders as its own name on screen.
    const missing = [...SETTINGS_TABS, ...ADMIN_TABS]
      .map((tab) => tab.labelKey)
      .filter((key) => !(key in nav));

    expect(missing).toEqual([]);
  });
});

it("closes mobile navigation when a search result opens a page", async () => {
  useSidebarStore.getState().open();
  await openPalette();
  await userEvent.click(await screen.findByRole("option", { name: "Getting Started" }));
  expect(push).toHaveBeenCalledWith("/agents/a1");
  expect(useSidebarStore.getState().isOpen).toBe(false);
});

async function openFromFocusedInvoker() {
  render(
    <>
      <button
        type="button"
        onClick={() => window.dispatchEvent(new CustomEvent("command-palette:open"))}
      >
        Open search
      </button>
      <CommandPalette />
    </>,
    { wrapper },
  );
  const invoker = screen.getByRole("button", { name: "Open search" });
  await userEvent.click(invoker);
  await screen.findByRole("dialog", { name: "commandPalette" });
  await waitFor(() => expect(screen.getByRole("combobox")).toHaveFocus());
  return invoker;
}

it.each(["escape", "close", "close-enter", "shortcut"])(
  "dismisses through %s without navigating and restores its external invoker",
  async (method) => {
    const invoker = await openFromFocusedInvoker();
    const focus = vi.spyOn(invoker, "focus");
    if (method === "close")
      await userEvent.click(screen.getByRole("button", { name: "close", hidden: true }));
    else if (method === "close-enter") {
      screen.getByRole("button", { name: "close", hidden: true }).focus();
      await userEvent.keyboard("{Enter}");
    } else if (method === "escape") await userEvent.keyboard("{Escape}");
    else await userEvent.keyboard("{Control>}k{/Control}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(invoker).toHaveFocus());
    expect(focus).toHaveBeenCalledWith({ preventScroll: true });
    expect(push).not.toHaveBeenCalled();
  },
);

it("keeps cmdk arrow selection and explicit Enter navigation while typing never navigates", async () => {
  const invoker = await openFromFocusedInvoker();
  const focus = vi.spyOn(invoker, "focus");
  await userEvent.type(screen.getByRole("combobox"), "Getting Started");
  await screen.findByRole("option", { name: "Getting Started" });
  expect(push).not.toHaveBeenCalled();
  await userEvent.keyboard("{ArrowDown}{Enter}");
  await waitFor(() => expect(push).toHaveBeenCalledWith("/agents/a1"));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(focus).not.toHaveBeenCalledWith({ preventScroll: true });
});

it("cancels deferred invoker restoration if its owner unmounts", async () => {
  const invoker = await openFromFocusedInvoker();
  const focus = vi.spyOn(invoker, "focus");
  vi.useFakeTimers();
  try {
    act(() => screen.getByRole("button", { name: "close", hidden: true }).click());
    cleanup();
    await vi.runAllTimersAsync();
    expect(focus).not.toHaveBeenCalledWith({ preventScroll: true });
  } finally {
    vi.useRealTimers();
  }
});

it("autofocuses the inset rounded search surface without replacing keyboard focus", async () => {
  await openFromFocusedInvoker();
  const input = screen.getByRole("combobox");
  const surface = input.parentElement;
  expect(surface).toHaveClass("rounded-xl", "m-3", "border");
  expect(surface).toHaveClass("has-[:focus-visible]:outline-2");
  expect(surface).toHaveClass("has-[:focus-visible]:-outline-offset-2");
  expect(surface).toHaveClass("has-[:focus-visible]:outline-foreground/60");
  expect(surface).not.toHaveClass("border-b");
  expect(input).toHaveFocus();
  await userEvent.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.getByRole("button", { name: "Open search" })).toHaveFocus();
});

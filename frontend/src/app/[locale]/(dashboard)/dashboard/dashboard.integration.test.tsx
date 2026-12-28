import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { TooltipProvider } from "@/components/ui";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useSyncExternalStore, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import DashboardPage from "./page";
import { ConsolePresentationContext } from "@/components/settings/console-experience-provider";
import { apiClient } from "@/lib/api-client";
import { useAuthStore, useOrgStore } from "@/stores";
import type { Permission } from "@/types/permissions";

/**
 * The page's whole contract, per role: which sections render, which queries
 * are issued - and, just as deliberately, which are *not*. A viewer's browser
 * asking for /stats/usage would be a permission leak the backend happens to
 * catch; the assertion here is that the question is never asked at all.
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

// Full-key echo, so "dashboard.errors.title" is assertable and unambiguous.
vi.mock("next-intl", async () => ({
  useLocale: () => "en",
  useTranslations: (await import("@/test-utils/intl")).keyTranslations((namespace, key) =>
    namespace ? `${namespace}.${key}` : key,
  ),
}));

const auth = {
  can: (_permission: Permission) => true,
  canAll: () => true,
  scopeOf: () => "all" as const,
  role: "owner",
  isAppAdmin: false,
  isLoading: false,
  error: null,
};
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => auth,
}));

const params = new URLSearchParams();
// The locale-aware router wraps next/navigation's, which this file mocks in part.
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => {
    const query = useSyncExternalStore(
      (listener) => {
        window.addEventListener("dashboard:test-navigation", listener);
        return () => window.removeEventListener("dashboard:test-navigation", listener);
      },
      () => params.toString(),
    );
    return new URLSearchParams(query);
  },
  // The header's "?" reads the path to decide whether this page has tips.
  usePathname: () => "/dashboard",
}));

// Next.js makes native history writes observable through useSearchParams.
// Keep that behavior in the mock so filter controls exercise the same contract.
vi.mock("@/lib/utils", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/utils")>();
  return {
    ...actual,
    setUrlParam: (key: string, value: string | null) => {
      actual.setUrlParam(key, value);
      if (value === null) params.delete(key);
      else params.set(key, value);
      window.dispatchEvent(new Event("dashboard:test-navigation"));
    },
  };
});

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  // The same two providers `app/providers.tsx` mounts around the real page.
  // Every widget header carries a tooltip for its explanation, and Radix throws
  // rather than degrading when one is rendered outside a provider.
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}

function holds(...held: Permission[]) {
  return (permission: Permission) => held.includes(permission);
}

const USAGE = {
  from: "2026-07-07",
  to: "2026-08-05",
  scope: "org",
  total_runs: 40,
  previous_total_runs: 31,
  by_day: [{ date: "2026-08-01", runs: 40 }],
  timeline: {
    step_seconds: 86400,
    buckets: [{ start: "2026-08-01T00:00:00Z", runs: 40, completed: 36, cost_usd: "1.00" }],
  },
  by_surface: [{ surface: "web", runs: 40 }],
  by_agent: [{ agent_id: "a1", name: "Support triage", runs: 40 }],
  by_status: [
    { status: "completed", runs: 36 },
    { status: "failed", runs: 2 },
    { status: "budget_exceeded", runs: 1 },
    { status: "awaiting_approval", runs: 1 },
  ],
  by_model: [{ model_label: "claude-sonnet-5", provider: "anthropic", runs: 40 }],
  latency_ms: { p50: 3200, p95: 14800 },
  cost: {
    period_usd: "1.64",
    previous_period_usd: "1.24",
    by_provider: [{ provider: "anthropic", cost_usd: "1.64" }],
  },
  active_users: { active: 14, total_members: 23 },
  pending_approvals: null,
  agent_id: null,
  by_version: null,
  by_user: null,
};

const PEOPLE = [
  {
    user_id: "u1",
    email: "k.nowak@example.com",
    full_name: "Katarzyna Nowak",
    runs: 24,
    cost_usd: "1.10",
    last_run_at: "2026-08-04T09:30:00Z",
  },
  {
    user_id: "u2",
    email: "j.wisniewski@example.com",
    full_name: null,
    runs: 16,
    cost_usd: "0.54",
    last_run_at: "2026-08-03T17:05:00Z",
  },
];

const RATINGS = {
  from: "2026-07-07",
  to: "2026-08-05",
  scope: "org",
  total_ratings: 12,
  like_count: 11,
  dislike_count: 1,
  average_rating: 0.83,
  with_comments: 0,
  ratings_by_day: [{ date: "2026-08-01", likes: 11, dislikes: 1 }],
};

// The caller's saved arrangement, as GET /me/dashboard-layout would answer.
// `null` is the common case - no saved layout, so the audience default stands.
// A test sets it to a StoredLayout to exercise the personalization layer.
let groupList: { items: unknown[]; total: number } = { items: [], total: 0 };
let savedLayout: { entries: { widget: string; span: string; rows?: string }[] } | null = null;

// The caller's named presets, as GET /me/dashboard-layout/presets would answer.
let presets: { items: { id: string; name: string; entries: unknown[] }[]; total: number } = {
  items: [],
  total: 0,
};

function respond(path: string, options?: { params?: Record<string, string> }): unknown {
  if (path === "/me/dashboard-layout") return savedLayout;
  if (path === "/me/dashboard-layout/presets") return presets;
  if (path === "/orgs/org1/groups") return groupList;
  // The sandbox cards carry their query in the path rather than in params, so
  // they are matched before the switch. What they answer is exercised properly in
  // `widgets/sandbox.integration.test.tsx`; here it only has to be well-shaped.
  if (path.startsWith("/sandbox-connections/")) {
    return path.includes("/policy")
      ? { kind: "docker", runtimes: [], default_runtime: null, max_sessions_per_tenant: 8 }
      : { sessions: [], limit: null, open_limit: null, tenant_limit: 8 };
  }
  // The call-minutes card asks with its window in the query string, so it is
  // matched by prefix; what it renders is `widgets/voice-minutes.test.tsx`'s.
  if (path.startsWith("/voice/usage?")) {
    return {
      start: "2026-07-07T00:00:00Z",
      end: "2026-08-06T00:00:00Z",
      seconds: 1260,
      calls: 9,
      by_agent: [{ agent_id: "a1", agent_name: "Front desk", seconds: 1260, calls: 9 }],
    };
  }
  switch (path) {
    case "/skills/github/attention":
      return { items: [], total: 0 };
    case "/conversations/background-tasks":
      return [];
    case "/admin/background-jobs/activity":
      return {
        window: "day",
        bucket_seconds: 3600,
        buckets: [],
        kinds: [],
        oldest_wait_seconds: null,
      };
    case "/sandbox-connections":
      return {
        items: [
          { id: "sb1", name: "Local Docker", kind: "docker", is_default: true, is_active: true },
        ],
        total: 1,
      };
    case "/stats/usage":
      if (options?.params?.group_by === "user") {
        return { ...USAGE, by_user: PEOPLE };
      }
      if (options?.params?.group_by === "version") {
        return { ...USAGE, by_version: [], agent_id: options.params.agent_id };
      }
      if (options?.params?.scope === "own") {
        return { ...USAGE, scope: "own", active_users: null, pending_approvals: 2 };
      }
      return USAGE;
    case "/ratings/summary":
      return { ...RATINGS, scope: options?.params?.scope ?? "org" };
    case "/approvals":
      return {
        items: [
          {
            id: "ap1",
            run_id: "r1",
            agent_id: "a1",
            tool_id: "send_email",
            tool_args: {},
            status: "pending",
            created_at: "2026-08-05T08:00:00Z",
          },
        ],
        total: 3,
      };
    case "/spend":
      return {
        period_days: 30,
        month_to_date_usd: "142.63",
        by_agent: [],
        by_provider: [],
        by_key: [],
        by_day: [],
        cache_by_agent_model: [],
      };
    case "/agents":
      return {
        items: [
          {
            id: "a1",
            slug: "support",
            name: "Support triage",
            description: null,
            status: "published",
            visibility: "org",
            owner_user_id: "u2",
            current_version_id: "v1",
          },
        ],
        total: 1,
      };
    case "/kb":
      return { items: [{ id: "k1" }, { id: "k2" }, { id: "k3" }] };
    case "/skills":
      return { items: [], total: 6 };
    case "/conversations":
      return {
        items: [
          {
            id: "c1",
            title: "Q3 pipeline summary",
            created_at: "2026-08-05T08:00:00Z",
            updated_at: "2026-08-05T08:00:00Z",
            is_archived: false,
          },
        ],
      };
    case "/orgs":
      return { items: [{ id: "org1", name: "Acme Corp", monthly_budget_usd: 180 }] };
    case "/orgs/org1/members":
      return {
        items: [
          {
            id: "m1",
            organization_id: "org1",
            user_id: "u1",
            role: "owner",
            email: "owner@acme.test",
            full_name: null,
            avatar_url: null,
            joined_at: "2026-01-01T00:00:00Z",
          },
          {
            id: "m2",
            organization_id: "org1",
            user_id: "u2",
            role: "member",
            email: "member@acme.test",
            full_name: null,
            avatar_url: null,
            joined_at: "2026-01-01T00:00:00Z",
          },
        ],
        total: 2,
      };
    case "/mcp-connections":
      return { items: [], total: 0 };
    case "/rag/sync/sources":
      return { items: [], total: 0 };
    case "/admin/stats":
      return {
        total_organizations: 12,
        total_users: 247,
        active_users_24h: 41,
        total_agents: 86,
        total_conversations: 1912,
      };
    case "/admin/system":
      return {
        checked_at: "2026-08-05T08:00:00Z",
        checks: [{ key: "database", status: "healthy", detail: "", latency_ms: 3 }],
      };
    case "/admin/organizations":
      return {
        items: [
          {
            id: "org1",
            name: "Acme Corp",
            slug: "acme",
            is_personal: false,
            member_count: 23,
            agent_count: 14,
            created_at: "2026-01-01T00:00:00Z",
          },
        ],
      };
    case "/admin/ratings/summary":
      return RATINGS;
    case "/authoring/waiting":
      return { agents: [], skills: 0, contexts: 0 };
    case "/improvements":
      return [];
    case "/skill-improvements/awaiting":
    case "/skill-checks/awaiting":
      return [];
    case "/workflows/summary":
      return { runs: 0, succeeded: 0, failed: 0, cost_usd: 0, needs_you: 0, workflows: [] };
    default:
      return { items: [], total: 0 };
  }
}

function callsTo(path: string) {
  return vi.mocked(apiClient.get).mock.calls.filter(([requested]) => requested === path);
}

beforeEach(() => {
  params.delete("period");
  params.delete("view");
  params.delete("group");
  groupList = { items: [], total: 0 };
  savedLayout = null;
  presets = { items: [], total: 0 };
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.post).mockReset();
  vi.mocked(apiClient.put).mockReset();
  vi.mocked(apiClient.delete).mockReset();
  vi.mocked(apiClient.get).mockImplementation((path: string, options?: unknown) =>
    Promise.resolve(respond(path, options as { params?: Record<string, string> })),
  );
  vi.mocked(apiClient.post).mockResolvedValue({ id: "p1", name: "Monday review", entries: [] });
  vi.mocked(apiClient.put).mockImplementation((_path: string, body?: unknown) =>
    Promise.resolve(body as { entries: unknown[] }),
  );
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
  useOrgStore.setState({ activeOrgId: "org1" });
  useAuthStore.setState({ user: { id: "u1" } as never });
  auth.can = () => true;
  auth.role = "owner";
  auth.isAppAdmin = false;
  auth.isLoading = false;
});

describe("the steward's dashboard", () => {
  // Everybody opens on their own view; these are about the organization's.
  beforeEach(() => {
    params.set("view", "org");
  });

  it("renders the organization's sections and reads org-scoped usage", async () => {
    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    expect(screen.getByText("dashboard.sections.attention")).toBeInTheDocument();
    expect(screen.getByText("dashboard.sections.usage")).toBeInTheDocument();
    expect(screen.queryByText("dashboard.sections.deployment")).not.toBeInTheDocument();

    await waitFor(() => expect(callsTo("/stats/usage").length).toBeGreaterThan(0));
    const orgCalls = callsTo("/stats/usage").filter(
      ([, options]) => (options as { params: Record<string, string> }).params.scope === "org",
    );
    expect(orgCalls.length).toBeGreaterThan(0);
    expect(callsTo("/admin/stats")).toHaveLength(0);

    // Data-borne proof, not chrome: the agent's name arrived from /agents.
    expect((await screen.findAllByText("Support triage")).length).toBeGreaterThan(0);
  });

  it("toggles a section when its label is clicked", async () => {
    render(<DashboardPage />, { wrapper });
    const label = await screen.findByText("dashboard.sections.usage");
    const toggle = label.closest("button");
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(label);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(label);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
  });

  it("names the people who used it", async () => {
    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    expect(await screen.findByText("Katarzyna Nowak")).toBeInTheDocument();
    // No display name stored, so the row is the address - the *whole* address,
    // drawn by the shared `MemberIdentity`. It used to be the part before the
    // `@`, which is tidier and makes two colleagues in two domains the same row
    // (#931). The whole product identifies a person this way; this card used to
    // print a name and nothing else, which cannot tell two Bobs apart.
    expect(screen.getByText("j.wisniewski@example.com")).toBeInTheDocument();

    const [, options] = callsTo("/stats/usage").find(
      ([, opts]) => (opts as { params: Record<string, string> }).params.group_by === "user",
    )!;
    expect((options as { params: Record<string, string> }).params.limit).toBe("6");
  });

  it("a 502 on the stats endpoint costs the usage cards, not the page", async () => {
    vi.mocked(apiClient.get).mockImplementation((path: string, options?: unknown) =>
      path === "/stats/usage"
        ? Promise.reject(new Error("502"))
        : Promise.resolve(respond(path, options as { params?: Record<string, string> })),
    );

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    const failures = await screen.findAllByText("dashboard.errors.title");
    expect(failures.length).toBeGreaterThan(0);
    // The cards on other endpoints are unaffected - every card fails alone.
    expect(
      (await screen.findAllByRole("link", { name: "dashboard.widgets.approvals.review" })).length,
    ).toBeGreaterThan(0);

    const before = callsTo("/stats/usage").length;
    const retry = (await screen.findAllByText("dashboard.errors.retry"))[0];
    await userEvent.click(retry!);
    await waitFor(() => expect(callsTo("/stats/usage").length).toBeGreaterThan(before));
  });

  it("switching the period asks the window again and writes the URL", async () => {
    const replaceState = vi.spyOn(window.history, "replaceState");
    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );
    await waitFor(() => expect(callsTo("/stats/usage").length).toBeGreaterThan(0));
    const before = callsTo("/stats/usage").length;

    // One button names the window; the presets open from it.
    await userEvent.click(screen.getByRole("button", { name: "dashboard.period.label" }));
    await userEvent.click(await screen.findByRole("button", { name: "dashboard.period.7d" }));

    await waitFor(() => expect(callsTo("/stats/usage").length).toBeGreaterThan(before));
    const lastUrl = String(replaceState.mock.calls.at(-1)?.[2] ?? "");
    expect(lastUrl).toContain("period=7d");
    replaceState.mockRestore();
  });
});

describe("the sandbox cards", () => {
  it("are left to the catalog, so the default never asks where agents run code", async () => {
    // The default arrangement does not place them; an operator adds them in
    // Customize, where the per-widget gate on connections:view still decides.
    auth.role = "operator";
    auth.can = holds("agents:view", "agents:run", "approvals:decide", "runs:view");

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    await waitFor(() => expect(callsTo("/stats/usage").length).toBeGreaterThan(0));
    expect(callsTo("/sandbox-connections")).toHaveLength(0);
  });
});

describe("the app admin's dashboard", () => {
  it("opens on the organization, and asks the host only on the deployment view", async () => {
    auth.isAppAdmin = true;
    auth.role = "";

    const { unmount } = render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );
    await waitFor(() => expect(callsTo("/stats/usage").length).toBeGreaterThan(0));
    expect(callsTo("/admin/stats")).toHaveLength(0);
    unmount();

    params.set("view", "deployment");
    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    await waitFor(() => expect(callsTo("/admin/stats").length).toBeGreaterThan(0));
    await userEvent.click(screen.getAllByRole("button", { name: "common.moreInformation" })[0]!);
    expect(screen.getByText("dashboard.views.deployment.description")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
  });
});

describe("the view switcher", () => {
  it.each(["me", "org", "group", "deployment"])(
    "keeps the greeting and scope controls in the %s view",
    async (view) => {
      auth.isAppAdmin = true;
      groupList = { items: [{ id: "g1", name: "Finance", icon: null, member_count: 3 }], total: 1 };
      params.set("view", view);
      render(<DashboardPage />, { wrapper });
      await waitFor(() =>
        expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
      );
      expect(screen.getByRole("heading", { name: /dashboard\.greeting/ })).toBeInTheDocument();
      expect(screen.getByRole("group", { name: "dashboard.views.label" })).toBeInTheDocument();
      expect(document.querySelector(`[data-dashboard-view="${view}"]`)).not.toBeNull();
      expect(callsTo("/me/dashboard-layout/presets")).toHaveLength(view === "org" ? 1 : 0);
      if (view !== "me")
        expect(screen.getByText(`dashboard.views.${view}.description`)).toBeInTheDocument();
    },
  );

  it("opens a steward on their own view, not the organization's", async () => {
    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    expect(screen.getByRole("heading", { name: /dashboard\.greeting/ })).toBeInTheDocument();
    expect(screen.queryByText("dashboard.edit.customize")).not.toBeInTheDocument();
    expect(callsTo("/housekeeping/summary")).toHaveLength(0);
  });

  it("moves to the organization's view and writes it to the URL", async () => {
    const replaceState = vi.spyOn(window.history, "replaceState");
    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    await userEvent.click(screen.getByText("dashboard.views.org.label"));

    expect(await screen.findByText("dashboard.edit.customize")).toBeInTheDocument();
    expect(String(replaceState.mock.calls.at(-1)?.[2])).toContain("view=org");
  });

  it("offers no deployment view to an organization admin", async () => {
    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    expect(screen.getByText("dashboard.views.org.label")).toBeInTheDocument();
    expect(screen.queryByText("dashboard.views.deployment.label")).not.toBeInTheDocument();
  });

  it("is not drawn for a reader who has only their own view", async () => {
    auth.role = "member";
    auth.can = holds("agents:view", "agents:run");

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    expect(screen.queryByRole("group", { name: "dashboard.views.label" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /dashboard\.greeting/ })).toBeInTheDocument();
  });

  it("narrows every usage question to the chosen group", async () => {
    groupList = {
      items: [
        { id: "g1", name: "Finance", icon: null, member_count: 3 },
        { id: "g2", name: "Sales", icon: null, member_count: 5 },
      ],
      total: 2,
    };
    params.set("view", "group");
    params.set("group", "g2");

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    await waitFor(() => expect(callsTo("/stats/usage").length).toBeGreaterThan(0));
    const asked = callsTo("/stats/usage").map(
      ([, options]) => (options as { params: Record<string, string> }).params.group_id,
    );
    expect(asked.every((groupId) => groupId === "g2")).toBe(true);
    // Ratings belong to the organization, so the group view does not ask them.
    expect(callsTo("/ratings/summary")).toHaveLength(0);
  });
});

describe("dashboard scope motion", () => {
  function panel(view: string): HTMLElement {
    const element = document.querySelector(`[data-dashboard-view="${view}"]`);
    if (!(element instanceof HTMLElement)) throw new Error(`Missing dashboard view ${view}`);
    return element;
  }

  it.each(["me", "org", "group", "deployment"])(
    "keeps the restored %s view still when the page first becomes ready",
    async (view) => {
      auth.isAppAdmin = true;
      groupList = { items: [{ id: "g1", name: "Finance", icon: null, member_count: 3 }], total: 1 };
      params.set("view", view);
      render(<DashboardPage />, { wrapper });
      await waitFor(() =>
        expect(document.querySelector(`[data-dashboard-view="${view}"]`)).not.toBeNull(),
      );
      expect(panel(view)).not.toHaveAttribute("data-state", "active");
    },
  );

  it("animates an explicit tab change, then settles without replaying child animations", async () => {
    render(<DashboardPage />, { wrapper });
    await screen.findByText("dashboard.views.org.label");
    await userEvent.click(screen.getByText("dashboard.views.org.label"));
    const content = panel("org");
    expect(content).toHaveAttribute("data-state", "active");
    expect(content).toHaveAttribute("data-direction", "forward");
    const child = content.firstElementChild;
    if (!child) throw new Error("Expected dashboard content after the scope change");
    // React selects this event because jsdom has no AnimationEvent constructor.
    fireEvent(child, new Event("webkitAnimationEnd", { bubbles: true }));
    expect(content).toHaveAttribute("data-state", "active");
    fireEvent(content, new Event("webkitAnimationEnd", { bubbles: true }));
    expect(content).toBeInTheDocument();
    expect(panel("org")).not.toHaveAttribute("data-state", "active");
    await userEvent.click(screen.getByText("dashboard.views.org.label"));
    expect(content).not.toHaveAttribute("data-state", "active");
    await userEvent.click(screen.getByText("dashboard.views.me.label"));
    expect(panel("me")).toHaveAttribute("data-direction", "back");
  });

  it("restores Back and Forward destinations without another entrance", async () => {
    render(<DashboardPage />, { wrapper });
    await screen.findByText("dashboard.views.org.label");
    await userEvent.click(screen.getByText("dashboard.views.org.label"));
    expect(panel("org")).toHaveAttribute("data-state", "active");
    act(() => {
      params.delete("view");
      window.dispatchEvent(new PopStateEvent("popstate"));
      window.dispatchEvent(new Event("dashboard:test-navigation"));
    });
    expect(panel("me")).not.toHaveAttribute("data-state", "active");
    act(() => {
      params.set("view", "org");
      window.dispatchEvent(new PopStateEvent("popstate"));
      window.dispatchEvent(new Event("dashboard:test-navigation"));
    });
    expect(panel("org")).not.toHaveAttribute("data-state", "active");
  });

  it("animates an explicit group choice without animating a restored group URL", async () => {
    groupList = {
      items: [
        { id: "g1", name: "Finance", icon: null, member_count: 3 },
        { id: "g2", name: "Sales", icon: null, member_count: 5 },
      ],
      total: 2,
    };
    params.set("view", "group");
    params.set("group", "g1");
    const page = render(<DashboardPage />, { wrapper });
    const selector = await screen.findByRole("combobox", { name: "dashboard.views.group.pick" });
    await userEvent.click(selector);
    await userEvent.click(screen.getByRole("option", { name: "Sales" }));
    expect(params.get("group")).toBe("g2");
    expect(panel("group")).toHaveAttribute("data-state", "active");
    expect(panel("group")).toHaveAttribute("data-direction", "forward");
    params.set("group", "g1");
    page.rerender(<DashboardPage />);
    expect(panel("group")).not.toHaveAttribute("data-state", "active");
  });
});

describe("the viewer's dashboard", () => {
  it("shows the shared shelf and asks no org-analytics question at all", async () => {
    auth.role = "viewer";
    auth.can = holds("agents:view", "collections:view");

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    // The my-agents card under its overridden title.
    expect(screen.getByText("dashboard.widgets.my-agents.sharedTitle")).toBeInTheDocument();
    await waitFor(() => expect(callsTo("/agents").length).toBeGreaterThan(0));

    // Not merely unrendered - never fetched.
    expect(callsTo("/stats/usage")).toHaveLength(0);
    expect(callsTo("/approvals")).toHaveLength(0);
    expect(callsTo("/spend")).toHaveLength(0);
    expect(callsTo("/orgs/org1/members")).toHaveLength(0);
    expect(callsTo("/admin/stats")).toHaveLength(0);
  });
});

describe("the member's dashboard", () => {
  it("asks only for personal usage and skips quality-management metrics", async () => {
    auth.role = "member";
    auth.can = holds("agents:view", "agents:edit", "agents:run", "collections:view");

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    await waitFor(() => expect(callsTo("/stats/usage").length).toBeGreaterThan(0));
    for (const [, options] of callsTo("/stats/usage")) {
      expect((options as { params: Record<string, string> }).params.scope).toBe("own");
    }
    expect(callsTo("/ratings/summary")).toHaveLength(0);
    expect(callsTo("/approvals")).toHaveLength(0);
    expect(callsTo("/orgs/org1/members")).toHaveLength(0);
  });

  it.each([
    ["before", 0],
    ["after", 40],
  ])("puts Discover %s the summary when %i runs are on record", async (place, runs) => {
    auth.role = "member";
    auth.can = holds("agents:view", "agents:edit", "agents:run", "collections:view");
    vi.mocked(apiClient.get).mockImplementation((path: string, options?: unknown) =>
      Promise.resolve(
        path === "/stats/usage"
          ? { ...USAGE, scope: "own", total_runs: runs }
          : respond(path, options as { params?: Record<string, string> }),
      ),
    );

    render(<DashboardPage />, { wrapper });
    const discover = await screen.findByText("dashboard.discover.title");
    const summary = await screen.findByText("dashboard.widgets.my-summary.title");
    const follows = discover.compareDocumentPosition(summary) & Node.DOCUMENT_POSITION_FOLLOWING;
    expect(Boolean(follows)).toBe(place === "before");
  });

  it("leaves Recent visuals out until something has been drawn", async () => {
    auth.role = "member";
    auth.can = holds("agents:view", "agents:edit", "agents:run", "collections:view");
    let items: unknown[] = [];
    vi.mocked(apiClient.get).mockImplementation((path: string, options?: unknown) =>
      Promise.resolve(
        path.startsWith("/visuals?")
          ? { items }
          : respond(path, options as { params?: Record<string, string> }),
      ),
    );

    const { unmount } = render(<DashboardPage />, { wrapper });
    await screen.findByText("dashboard.widgets.my-summary.title");
    await waitFor(() => expect(callsTo("/visuals?limit=6").length).toBeGreaterThan(0));
    expect(screen.queryByText("dashboard.widgets.recent-visuals.title")).toBeNull();
    unmount();

    items = [
      {
        id: "v1",
        kind: "svg",
        title: "Org chart",
        conversation_id: "c1",
        created_at: "2026-08-01T10:00:00Z",
        has_thumbnail: true,
        artifact_id: null,
      },
    ];
    render(<DashboardPage />, { wrapper });
    expect(await screen.findByText("dashboard.widgets.recent-visuals.title")).toBeInTheDocument();
  });

  it("reads what is theirs to review on their own view, having no Organization tab", async () => {
    auth.role = "member";
    auth.can = holds("agents:view", "agents:edit", "agents:run", "collections:view");

    render(<DashboardPage />, { wrapper });
    await screen.findByText("dashboard.widgets.my-summary.title");
    await waitFor(() => expect(callsTo("/housekeeping/summary").length).toBeGreaterThan(0));
  });

  it("never asks who else is using it", async () => {
    auth.role = "member";
    auth.can = holds("agents:view", "agents:edit", "agents:run", "collections:view");

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    await waitFor(() => expect(callsTo("/stats/usage").length).toBeGreaterThan(0));
    const named = callsTo("/stats/usage").filter(
      ([, options]) => (options as { params: Record<string, string> }).params.group_by === "user",
    );
    expect(named).toHaveLength(0);
  });
});

describe("the arrangeable dashboard", () => {
  // Everybody opens on their own view; these are about the organization's.
  beforeEach(() => {
    params.set("view", "org");
  });

  it("drops a widget a stored layout names but the caller may no longer see", async () => {
    // The test the feature rests on: a person arranged their page as an admin,
    // was demoted to member, and their saved layout still names the approvals
    // queue. The gate runs last, so it is dropped at render - and never fetched.
    savedLayout = {
      entries: [
        { widget: "approvals", span: "s7" },
        { widget: "my-agents", span: "s6" },
      ],
    };
    auth.role = "member";
    auth.can = holds("agents:view", "agents:run");

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    // The saved arrangement settles in: the member default's other cards give
    // way to the two the person saved (of which only one survives the gate).
    await waitFor(() => expect(screen.queryByText("Q3 pipeline summary")).not.toBeInTheDocument());
    // The forbidden widget is not merely unrendered - its query was never issued,
    // even though the stored layout asked for it.
    expect(callsTo("/approvals")).toHaveLength(0);
    // The permitted one did render.
    expect(callsTo("/agents").length).toBeGreaterThan(0);
  });

  it.each([
    ["with skills:view and nothing more", holds("skills:view"), 1],
    ["not without it", holds("runs:view", "agents:view"), 0],
  ])("shows which skills from GitHub wait for somebody %s", async (_, can, times) => {
    savedLayout = {
      entries: [
        { widget: "github-skills", span: "s4" },
        { widget: "notifications", span: "s4" },
      ],
    };
    auth.role = "member";
    auth.can = can;

    render(<DashboardPage />, { wrapper });

    expect(await screen.findByText("dashboard.widgets.notifications.title")).toBeInTheDocument();
    expect(screen.queryAllByText("dashboard.widgets.github-skills.title")).toHaveLength(times);
    expect(callsTo("/skills/github/attention")).toHaveLength(times);
  });

  it("renders a saved arrangement as one flat page, without section headings", async () => {
    savedLayout = {
      entries: [
        { widget: "spend", span: "s6" },
        { widget: "runs", span: "s8" },
      ],
    };
    auth.role = "owner";

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    // The steward default's section spine gives way to the person's own flat
    // arrangement - the cards render, the headings do not.
    await waitFor(() =>
      expect(screen.queryByText("dashboard.sections.usage")).not.toBeInTheDocument(),
    );
    expect(screen.getByText("dashboard.widgets.runs.title")).toBeInTheDocument();
  });

  it("drops a widget id the registry no longer knows and renders the rest", async () => {
    savedLayout = {
      entries: [
        { widget: "a-widget-that-was-removed", span: "s6" },
        { widget: "runs", span: "s8" },
      ],
    };
    auth.role = "owner";

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    // The unknown id is dropped rather than rendered as a blank card; the known
    // one still renders.
    expect(await screen.findByText("dashboard.widgets.runs.title")).toBeInTheDocument();
  });

  it("offers reset, not a blank page, when a person has hidden everything", async () => {
    savedLayout = { entries: [] };
    auth.role = "owner";

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    expect(await screen.findByText("dashboard.edit.emptyTitle")).toBeInTheDocument();
    expect(screen.getByText("dashboard.edit.reset")).toBeInTheDocument();
  });

  it("does not offer a widget the caller cannot see in the add catalog", async () => {
    // The catalog is a second surface with the same secrets: a member must not
    // be offered the deployment strip they could never render.
    auth.role = "builder";
    auth.can = holds("agents:view", "agents:run", "runs:view");

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );
    await screen.findByText("dashboard.widgets.summary.title");

    await userEvent.click(screen.getByText("dashboard.edit.customize"));
    await userEvent.click(screen.getByText("dashboard.edit.addWidget"));

    // Scope to the catalog list: opening the dialog focuses the first row, which
    // previews that widget alongside - so the widget's own title also appears in
    // the preview pane, and the guarantee under test is about the *offer* list.
    const dialog = await screen.findByRole("dialog");
    const catalog = within(dialog).getByRole("group", { name: "dashboard.edit.addTitle" });
    expect(within(catalog).queryByText("dashboard.widgets.platform.title")).not.toBeInTheDocument();
    expect(within(catalog).getByText("dashboard.widgets.my-agents.title")).toBeInTheDocument();
  });

  it("renders a saved arrangement at the heights the person chose", async () => {
    savedLayout = {
      entries: [
        { widget: "runs", span: "s8", rows: "r5" },
        { widget: "spend", span: "s6", rows: "r2" },
      ],
    };
    auth.role = "owner";

    const { container } = render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );

    // The stored height reaches the grid as a row-span class, not just the width.
    await waitFor(() => expect(container.querySelector(".lg\\:row-span-5")).toBeTruthy());
    expect(container.querySelector(".lg\\:row-span-2")).toBeTruthy();
  });

  it("edit mode shows the real cards, not placeholders, so arranging is not blind", async () => {
    auth.role = "owner";

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );
    await screen.findByText("dashboard.widgets.runs.title");

    await userEvent.click(screen.getByText("dashboard.edit.customize"));

    // The editor mounts the live widget - its data-borne text is on screen while
    // arranging, and the widget's own query was issued.
    await waitFor(() => expect(callsTo("/stats/usage").length).toBeGreaterThan(0));
    expect((await screen.findAllByText("dashboard.widgets.runs.title")).length).toBeGreaterThan(0);
  });
});

describe("the saved-dashboards switcher", () => {
  // Everybody opens on their own view; these are about the organization's.
  beforeEach(() => {
    params.set("view", "org");
  });

  it("applies a preset by writing its entries as the active arrangement", async () => {
    presets = {
      items: [
        {
          id: "p1",
          name: "Monday review",
          entries: [{ widget: "spend", span: "s6", rows: "r3" }],
        },
      ],
      total: 1,
    };
    auth.role = "owner";

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );
    await screen.findByText("dashboard.widgets.runs.title");

    await userEvent.click(screen.getByRole("button", { name: "dashboard.presets.menu" }));
    await userEvent.click(await screen.findByText("Monday review"));

    // Applying is a PUT of the preset's entries - the one write path the active
    // arrangement has.
    await waitFor(() =>
      expect(
        vi.mocked(apiClient.put).mock.calls.some(([path]) => path === "/me/dashboard-layout"),
      ).toBe(true),
    );
    const [, body] = vi
      .mocked(apiClient.put)
      .mock.calls.find(([path]) => path === "/me/dashboard-layout")!;
    expect(body).toEqual({ entries: [{ widget: "spend", span: "s6", rows: "r3" }] });
  });

  it("drops a retired widget when applying a preset saved before it was retired", async () => {
    presets = {
      items: [
        {
          id: "p1",
          name: "Old setup",
          entries: [
            { widget: "a-widget-that-was-removed", span: "s6", rows: "r3" },
            { widget: "runs", span: "s8", rows: "r3" },
          ],
        },
      ],
      total: 1,
    };
    auth.role = "owner";

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );
    await screen.findByText("dashboard.widgets.runs.title");

    await userEvent.click(screen.getByRole("button", { name: "dashboard.presets.menu" }));
    await userEvent.click(await screen.findByText("Old setup"));

    // The unknown id is sanitized out before the write, so the apply succeeds
    // with the widgets that still exist rather than 422-ing the whole preset.
    await waitFor(() =>
      expect(
        vi.mocked(apiClient.put).mock.calls.some(([path]) => path === "/me/dashboard-layout"),
      ).toBe(true),
    );
    const [, body] = vi
      .mocked(apiClient.put)
      .mock.calls.find(([path]) => path === "/me/dashboard-layout")!;
    expect(body).toEqual({ entries: [{ widget: "runs", span: "s8", rows: "r3" }] });
  });

  it("returns to the audience default from the switcher", async () => {
    savedLayout = { entries: [{ widget: "spend", span: "s6", rows: "r3" }] };
    presets = { items: [], total: 0 };
    auth.role = "owner";

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );
    await screen.findByText("dashboard.widgets.spend.title");

    await userEvent.click(screen.getByRole("button", { name: "dashboard.presets.menu" }));
    await userEvent.click(await screen.findByText("dashboard.presets.default"));

    await waitFor(() =>
      expect(
        vi.mocked(apiClient.delete).mock.calls.some(([path]) => path === "/me/dashboard-layout"),
      ).toBe(true),
    );
  });

  it("saves the current arrangement as a named preset without leaving edit mode", async () => {
    auth.role = "owner";

    render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );
    await screen.findByText("dashboard.widgets.runs.title");

    await userEvent.click(screen.getByText("dashboard.edit.customize"));
    await userEvent.click(screen.getByText("dashboard.edit.saveAsPreset"));

    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("dashboard.presets.nameLabel"), "Q3 review");
    await userEvent.click(within(dialog).getByText("dashboard.edit.save"));

    await waitFor(() =>
      expect(
        vi
          .mocked(apiClient.post)
          .mock.calls.some(([path]) => path === "/me/dashboard-layout/presets"),
      ).toBe(true),
    );
    const [, body] = vi
      .mocked(apiClient.post)
      .mock.calls.find(([path]) => path === "/me/dashboard-layout/presets")!;
    expect((body as { name: string }).name).toBe("Q3 review");
    // Still in edit mode - Save as… does not leave.
    expect(screen.getByText("dashboard.edit.saveAsPreset")).toBeInTheDocument();
  });
});

describe("dashboard links while the page stays mounted", () => {
  it("applies a report's view and exact period after navigation on the same page", async () => {
    const page = render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );
    expect(screen.getByRole("heading", { name: /dashboard\.greeting/ })).toBeInTheDocument();

    params.set("view", "org");
    params.set("period", "2026-09-01..2026-09-07");
    page.rerender(<DashboardPage />);

    await userEvent.click(screen.getAllByRole("button", { name: "common.moreInformation" })[0]!);
    expect(screen.getByText("dashboard.views.org.description")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    await waitFor(() =>
      expect(
        callsTo("/stats/usage").some(([, options]) => {
          const query = new URLSearchParams(options?.params);
          return (
            query.get("scope") === "org" &&
            query.get("from") === "2026-09-01" &&
            query.get("to") === "2026-09-07"
          );
        }),
      ).toBe(true),
    );
    params.delete("period");
    page.rerender(<DashboardPage />);
    await userEvent.click(screen.getByRole("button", { name: "dashboard.period.label" }));
    expect(await screen.findByRole("button", { name: "dashboard.period.30d" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("updates the group, then resets to defaults when the URL removes it", async () => {
    groupList = {
      items: [
        { id: "g1", name: "Finance" },
        { id: "g2", name: "Support" },
      ],
      total: 2,
    };
    params.set("view", "group");
    params.set("group", "g1");
    const page = render(<DashboardPage />, { wrapper });
    await waitFor(() =>
      expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull(),
    );
    await waitFor(() =>
      expect(
        callsTo("/stats/usage").some(
          ([, options]) => new URLSearchParams(options?.params).get("group_id") === "g1",
        ),
      ).toBe(true),
    );

    params.set("group", "g2");
    page.rerender(<DashboardPage />);
    await waitFor(() =>
      expect(
        callsTo("/stats/usage").some(
          ([, options]) => new URLSearchParams(options?.params).get("group_id") === "g2",
        ),
      ).toBe(true),
    );

    params.set("view", "org");
    page.rerender(<DashboardPage />);
    expect(screen.getByText("dashboard.sections.attention")).toBeInTheDocument();

    params.delete("view");
    params.delete("group");
    page.rerender(<DashboardPage />);
    expect(await screen.findByRole("heading", { name: /dashboard\.greeting/ })).toBeInTheDocument();
  });
});

it("waits for a saved arrangement before mounting and fetching default widgets", async () => {
  params.set("view", "org");
  let finish: (value: { entries: { widget: string; span: string }[] }) => void = () => {};
  const pending = new Promise<{ entries: { widget: string; span: string }[] }>((resolve) => {
    finish = resolve;
  });
  vi.mocked(apiClient.get).mockImplementation((path: string) =>
    path === "/me/dashboard-layout" ? pending : Promise.resolve(respond(path)),
  );
  const view = render(<DashboardPage />, { wrapper });
  await waitFor(() => expect(callsTo("/me/dashboard-layout")).toHaveLength(1));
  expect(callsTo("/stats/usage")).toHaveLength(0);
  expect(callsTo("/approvals")).toHaveLength(0);
  finish({ entries: [{ widget: "my-agents", span: "s6" }] });
  await waitFor(() => expect(callsTo("/agents").length).toBeGreaterThan(0));
  expect(callsTo("/approvals")).toHaveLength(0);
  view.unmount();
});

it("keeps one loading state until onboarding and briefing can mount in their final shape", async () => {
  const pending = Promise.withResolvers<unknown>();
  const org = "00000000-0000-4000-8000-000000000001";
  useOrgStore.setState({ activeOrgId: org });
  const previous = vi.mocked(apiClient.get).getMockImplementation()!;
  vi.mocked(apiClient.get).mockImplementation((path, options) =>
    path === "/me/onboarding" ? pending.promise : previous(path, options),
  );
  render(<DashboardPage />, { wrapper });
  await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/me/onboarding"));
  expect(document.querySelectorAll('[role="status"][aria-busy="true"]')).toHaveLength(1);
  expect(screen.queryByRole("heading", { name: "dashboard.widgets.suggestions.title" })).toBeNull();
  pending.resolve({
    organization_id: org,
    organization_name: "Demo",
    goal: null,
    dismissed: true,
    completed: true,
    can_prepare: true,
    can_configure_model: true,
    support_email: null,
    agents: [],
    latest_conversation_id: null,
    latest_completed_at: null,
    has_result: true,
    has_activity: true,
  });
  expect(
    await screen.findByRole("heading", { name: "dashboard.widgets.suggestions.title" }),
  ).toBeInTheDocument();
  expect(document.querySelector('[role="status"][aria-busy="true"]')).toBeNull();
});

it("shows personal metrics once, before the briefing", async () => {
  render(<DashboardPage />, { wrapper });
  const briefing = await screen.findByRole("heading", {
    name: "dashboard.widgets.suggestions.title",
  });
  const summary = screen.getByRole("heading", { name: "dashboard.widgets.my-summary.title" });
  expect(
    screen.getAllByRole("heading", { name: "dashboard.widgets.my-summary.title" }),
  ).toHaveLength(1);
  expect(summary.compareDocumentPosition(briefing) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

it("keeps Me free of quality-management cards and their requests", async () => {
  render(<DashboardPage />, { wrapper });
  await screen.findByRole("heading", { name: "dashboard.widgets.suggestions.title" });
  for (const widget of [
    "eval-runs",
    "eval-suites",
    "datasets",
    "review-queue",
    "knowledge-gaps",
    "authoring-suggestions",
    "needs-attention",
    "improvements-waiting",
    "my-quality",
    "tables",
    "workflows",
  ]) {
    expect(screen.queryByRole("heading", { name: `dashboard.widgets.${widget}.title` })).toBeNull();
  }
  const qualityRequests = vi
    .mocked(apiClient.get)
    .mock.calls.filter(([path]) =>
      /^\/(?:datasets|eval-runs|eval-suites|authoring|ratings)(?:[/?]|$)/.test(path),
    );
  expect(qualityRequests).toEqual([]);
  expect(callsTo("/knowledge-gaps")).toHaveLength(0);
  expect(callsTo("/workflows/summary")).toHaveLength(0);
});

it("keeps requested help open when the personal dashboard layout finishes loading", async () => {
  const pending = Promise.withResolvers<unknown>();
  vi.mocked(apiClient.get).mockImplementation((path: string) =>
    path === "/me/dashboard-layout" ? pending.promise : Promise.resolve(respond(path)),
  );
  render(<DashboardPage />, { wrapper });
  await waitFor(() => expect(callsTo("/me/dashboard-layout")).toHaveLength(1));
  await userEvent.click(screen.getByRole("button", { name: "common.moreInformation" }));
  expect(screen.getByRole("button", { name: "onboarding.pageHelp" })).toBeVisible();
  pending.resolve(null);
  await screen.findByRole("group", { name: "dashboard.views.label" });
  expect(screen.getByRole("button", { name: "onboarding.pageHelp" })).toBeVisible();
});

describe("dashboard surface spacing", () => {
  function expectSharedRhythm(view: string) {
    const panel = document.querySelector(`[data-dashboard-view="${view}"]`);
    expect(panel).toHaveClass("gap-6", "[&>*]:mt-0");
    expect(panel?.firstElementChild).not.toBeNull();
    expect(panel?.previousElementSibling).toHaveClass("mb-4");
    return panel;
  }
  it.each(["me", "org", "group", "deployment"])(
    "uses one boundary and section rhythm in the %s view",
    async (view) => {
      auth.isAppAdmin = true;
      groupList = { items: [{ id: "g1", name: "Finance", icon: null, member_count: 3 }], total: 1 };
      params.set("view", view);
      render(<DashboardPage />, { wrapper });
      await waitFor(() =>
        expect(document.querySelector(`[data-dashboard-view="${view}"]`)).not.toBeNull(),
      );
      expectSharedRhythm(view);
    },
  );
  it.each(["visible", "hidden", "loading"] as const)(
    "keeps the same boundary when the organization checklist is %s",
    async (state) => {
      params.set("view", "org");
      const org = "00000000-0000-4000-8000-000000000001";
      useOrgStore.setState({ activeOrgId: org });
      const previous = vi.mocked(apiClient.get).getMockImplementation()!;
      const pending = Promise.withResolvers<unknown>();
      vi.mocked(apiClient.get).mockImplementation((path, options) =>
        path === "/me/onboarding"
          ? state === "loading"
            ? pending.promise
            : Promise.resolve({
                organization_id: org,
                organization_name: "Demo",
                goal: null,
                dismissed: state === "hidden",
                completed: state === "hidden",
                can_prepare: true,
                can_configure_model: true,
                support_email: null,
                agents: [],
                latest_conversation_id: null,
                latest_completed_at: null,
                has_result: false,
                has_activity: false,
              })
          : previous(path, options),
      );
      render(<DashboardPage />, { wrapper });
      await waitFor(() =>
        expect(document.querySelector('[data-dashboard-view="org"]')).not.toBeNull(),
      );
      if (state === "hidden")
        await waitFor(() =>
          expect(screen.queryByRole("region", { name: "start.offerTitle" })).toBeNull(),
        );
      else expect(await screen.findByRole("region", { name: "start.offerTitle" })).toBeVisible();
      expectSharedRhythm("org");
    },
  );
  it("keeps the same boundary for an empty organization layout", async () => {
    params.set("view", "org");
    savedLayout = { entries: [] };
    render(<DashboardPage />, { wrapper });
    expect(await screen.findByText("dashboard.edit.emptyTitle")).toBeVisible();
    expectSharedRhythm("org");
  });
});

it("uses a role's dashboard as home while filtering every widget by the actual reader", async () => {
  auth.role = "member";
  auth.can = holds("agents:view", "agents:run");
  render(
    <ConsolePresentationContext.Provider
      value={{
        navigation: null,
        desktopInstallPrompt: true,
        productNotices: true,
        problem: false,
        pending: false,
        dashboardDefault: [
          { widget: "approvals", span: "s6" },
          { widget: "my-agents", span: "s6" },
        ],
      }}
    >
      <DashboardPage />
    </ConsolePresentationContext.Provider>,
    { wrapper },
  );
  await waitFor(() => expect(callsTo("/agents").length).toBeGreaterThan(0));
  expect(callsTo("/approvals")).toHaveLength(0);
  expect(screen.getByText("dashboard.edit.customize")).toBeVisible();
});
it("keeps a personal empty arrangement ahead of a role default", async () => {
  savedLayout = { entries: [] };
  render(
    <ConsolePresentationContext.Provider
      value={{
        navigation: null,
        desktopInstallPrompt: true,
        productNotices: true,
        problem: false,
        pending: false,
        dashboardDefault: [{ widget: "my-agents", span: "s6" }],
      }}
    >
      <DashboardPage />
    </ConsolePresentationContext.Provider>,
    { wrapper },
  );
  await waitFor(() => expect(screen.getByText("dashboard.edit.emptyTitle")).toBeVisible());
  expect(callsTo("/agents")).toHaveLength(0);
});
it("reports a role policy read failure instead of rendering a different home layout", async () => {
  const retry = vi.fn();
  render(
    <ConsolePresentationContext.Provider
      value={{
        navigation: [],
        desktopInstallPrompt: false,
        productNotices: false,
        problem: true,
        pending: true,
        dashboardDefault: null,
        retry,
      }}
    >
      <DashboardPage />
    </ConsolePresentationContext.Provider>,
    { wrapper },
  );
  expect(screen.getByRole("alert")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "common.retry" }));
  expect(retry).toHaveBeenCalledOnce();
});

it("opens Customize and the saved layouts from one split control, writing nothing", async () => {
  auth.role = "owner";
  params.set("view", "org");
  render(<DashboardPage />, { wrapper });
  await screen.findByText("dashboard.edit.customize");
  const before = vi.mocked(apiClient.put).mock.calls.length;
  // No Sections filter: the sections fold under their own headings.
  expect(screen.queryByText("dashboard.sectionsFilter.label")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "dashboard.presets.menu" }));
  expect(await screen.findByText("dashboard.presets.default")).toBeInTheDocument();
  expect(vi.mocked(apiClient.put).mock.calls).toHaveLength(before);
  await userEvent.keyboard("{Escape}");
  await userEvent.click(screen.getByRole("button", { name: "dashboard.edit.customize" }));
  expect(await screen.findByText("dashboard.edit.addWidget")).toBeInTheDocument();
  expect(vi.mocked(apiClient.put).mock.calls).toHaveLength(before);
});

it("names edit mode Overview and shows each section's colour as one swatch", async () => {
  auth.role = "owner";
  params.set("view", "org");
  render(<DashboardPage />, { wrapper });
  await userEvent.click(await screen.findByRole("button", { name: "dashboard.edit.customize" }));
  await screen.findByText("dashboard.edit.addWidget");
  expect(screen.getByRole("heading", { name: "nav.dashboard" })).toBeInTheDocument();
  expect(screen.queryByText("dashboard.edit.subtitle")).toBeNull();
  // One colour control per section bar; the choices wait behind it.
  const colours = screen.getAllByRole("button", { name: /dashboard\.edit\.sectionColour/ });
  expect(colours.length).toBeGreaterThan(0);
  expect(screen.queryByRole("button", { name: "dashboard.edit.accents.neutral" })).toBeNull();
  await userEvent.click(colours[0] as HTMLElement);
  expect(
    await screen.findByRole("button", { name: "dashboard.edit.accents.neutral" }),
  ).toBeInTheDocument();
});

describe("a band whose only card has nothing to show", () => {
  // jsdom applies no Tailwind; the selector is the rule the class compiles to.
  const NOTHING_SHOWN = ":not(:has([data-dash-cell] > :not([data-widget-empty])))";

  function renderHousekeepingAlone() {
    auth.role = "member";
    auth.can = holds("agents:view");
    return render(
      <ConsolePresentationContext.Provider
        value={{
          navigation: null,
          desktopInstallPrompt: true,
          productNotices: true,
          problem: false,
          pending: false,
          dashboardDefault: [{ widget: "housekeeping", span: "s12" }],
        }}
      >
        <DashboardPage />
      </ConsolePresentationContext.Provider>,
      { wrapper },
    );
  }

  it("takes no space, heading and padding included", async () => {
    renderHousekeepingAlone();

    await waitFor(() => expect(callsTo("/housekeeping/summary").length).toBeGreaterThan(0));
    const band = document.querySelector("[data-dash-cell]")!.closest("section")!;
    await waitFor(() => expect(band.matches(NOTHING_SHOWN)).toBe(true));
    expect(band.className).toContain(":hidden");
  });

  it("stays once the card has something to review", async () => {
    const previous = vi.mocked(apiClient.get).getMockImplementation()!;
    type Options = Parameters<typeof apiClient.get>[1];
    vi.mocked(apiClient.get).mockImplementation((path: string, options?: Options) =>
      path === "/housekeeping/summary"
        ? Promise.resolve({
            items: [
              {
                resource_type: "agent",
                count: 1,
                oldest_since: "2026-11-01T00:00:00Z",
                newest_since: "2026-11-01T00:00:00Z",
                estimated_monthly_usd: null,
              },
            ],
            as_of: "2026-12-01T00:00:00Z",
            money_visible: false,
          })
        : previous(path, options),
    );
    renderHousekeepingAlone();

    expect(await screen.findByText(/1 thing to review|toReview/)).toBeInTheDocument();
    const band = document.querySelector("[data-dash-cell]")!.closest("section")!;
    expect(band.matches(NOTHING_SHOWN)).toBe(false);
  });
});

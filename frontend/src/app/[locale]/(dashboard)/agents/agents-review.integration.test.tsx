import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { NextIntlClientProvider } from "next-intl";
import en from "../../../../../messages/en.json";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { toast } from "sonner";

import AgentsPage from "./page";
import { ModelsToReview } from "@/components/agents/model-review";
import { apiClient } from "@/lib/api-client";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";
import type { Agent } from "@/types/agents";

/**
 * Housekeeping on the agents gallery: the banner, the To review filter, and what
 * each suggestion offers. Delete is the one that differs by who asks - a
 * never-published draft is deleted only by whoever created it, so anybody else
 * who may edit it is offered Archive.
 */

vi.unmock("next-intl");

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const search = vi.hoisted(() => ({ params: new URLSearchParams() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/agents",
  useSearchParams: () => search.params,
}));
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/hooks/use-organizations", async () => {
  const actual = await vi.importActual<typeof import("@/hooks/use-organizations")>(
    "@/hooks/use-organizations",
  );
  return { ...actual, useTenantId: () => "org-1" };
});
vi.mock("@/hooks/use-console-experience", () => ({
  useConsoleExperience: () => ({
    data: { presentation: { preferences: { housekeeping_hint_seen: true } } },
    save: { mutate: vi.fn() },
  }),
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return (
    <NextIntlClientProvider locale="en" messages={en} timeZone="UTC">
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    </NextIntlClientProvider>
  );
}

function agent(name: string, status: Agent["status"], overrides: Partial<Agent> = {}): Agent {
  return {
    id: `${name}-id`,
    slug: name.toLowerCase(),
    name,
    description: null,
    status,
    visibility: "private",
    owner_user_id: "me",
    current_version_id: status === "draft" ? null : "v1",
    has_avatar: false,
    can_run: true,
    can_edit: true,
    created_at: "2026-07-01T00:00:00Z",
    ...overrides,
  };
}

function finding(target: Agent, reason: string, days = 61): HousekeepingFinding {
  return {
    id: `f-${target.id}`,
    resource_type: "agent",
    resource_id: target.id,
    resource_name: target.name,
    rule: reason,
    reason_key: reason,
    params: { days },
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-01T00:00:00Z",
    snoozed_until: null,
  };
}

const IDLE = agent("Idle", "published");
const MINE = agent("Mine", "draft");
const THEIRS = agent("Theirs", "draft", { owner_user_id: "someone-else" });
const OLD = agent("Old", "archived");
const LIVE = agent("Live", "published");
const SHARED = agent("Shared", "published", { can_edit: false });
const AGENTS = [IDLE, MINE, THEIRS, OLD, LIVE, SHARED];
const FINDINGS = [
  finding(IDLE, "no_real_run"),
  finding(MINE, "never_published"),
  finding(THEIRS, "never_published"),
  finding(OLD, "archived_long", 200),
  finding(SHARED, "no_real_run"),
];

beforeEach(() => {
  search.params = new URLSearchParams();
  useAuthStore.setState({ user: { id: "me" } as User });
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.delete).mockReset().mockResolvedValue(undefined);
  vi.mocked(apiClient.get).mockImplementation((path, options) => {
    if (path === "/agents") {
      return Promise.resolve({ items: AGENTS, total: AGENTS.length, categories: [], tags: [] });
    }
    if (path === "/housekeeping/summary") {
      return Promise.resolve({
        as_of: "2026-12-01T00:00:00Z",
        money_visible: true,
        items: [
          {
            resource_type: "agent",
            count: FINDINGS.length,
            oldest_since: "2026-11-01T00:00:00Z",
            newest_since: "2026-11-01T00:00:00Z",
            estimated_monthly_usd: null,
          },
        ],
      });
    }
    if (path === "/housekeeping/findings") {
      const params = options?.params;
      const models = !Array.isArray(params) && params?.resource_type === "model_profile";
      return Promise.resolve(
        models ? { items: [], total: 0 } : { items: FINDINGS, total: FINDINGS.length },
      );
    }
    if (path.endsWith("/archive-impact"))
      return Promise.resolve({
        counts: {},
        items: [],
        others_watches: 0,
        hidden_tasks: 0,
        delegators: [],
        hidden_delegators: 0,
      });
    return Promise.resolve({ items: [], total: 0 });
  });
});

afterEach(() => {
  useAuthStore.setState({ user: null });
  window.localStorage.clear();
});

async function card(name: string) {
  return (await screen.findByRole("link", { name: `Open ${name}`, hidden: true })).parentElement!;
}

async function openReview(name: string) {
  await userEvent.click(await within(await card(name)).findByRole("button", { name: "Review" }));
}

describe("housekeeping on the agents gallery", () => {
  it("counts the agents to review and narrows the gallery to them", async () => {
    render(<AgentsPage />, { wrapper });

    const banner = await screen.findByText(/5 agents to review since Nov 1, 2026/);
    expect(screen.getByText("Live")).toBeInTheDocument();
    await userEvent.click(
      within(banner.closest("[role=status]") as HTMLElement).getByRole("button", {
        name: "Review",
      }),
    );

    expect(screen.getByRole("combobox", { name: "Filter by status" })).toHaveTextContent(
      "To review",
    );
    await waitFor(() => expect(screen.queryByText("Live")).toBeNull());
    for (const name of ["Idle", "Mine", "Theirs", "Old", "Shared"]) {
      expect(screen.getByText(name)).toBeInTheDocument();
    }
  });

  it("opens on the review list from a link, asking for archived agents too", async () => {
    search.params = new URLSearchParams("show=review");
    render(<AgentsPage />, { wrapper });

    expect(await screen.findByText("Old")).toBeInTheDocument();
    expect(screen.queryByText("Live")).toBeNull();
    expect(apiClient.get).toHaveBeenCalledWith("/agents", {
      params: { include_archived: "true" },
    });
  });

  it("says there is nothing to review once nothing waits", async () => {
    search.params = new URLSearchParams("show=review");
    const listed = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation((path, options) =>
      path === "/housekeeping/findings"
        ? Promise.resolve({ items: [], total: 0 })
        : listed(path, options),
    );
    render(<AgentsPage />, { wrapper });

    expect(await screen.findByText("Nothing to review")).toBeVisible();
  });

  it("says nothing matches, not that nothing waits, when a project hides every suggestion", async () => {
    search.params = new URLSearchParams("show=review&project=p1");
    const listed = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation((path, options) =>
      path === "/agents" && Array.isArray(options?.params)
        ? Promise.resolve({ items: [], total: 0, categories: [], tags: [] })
        : listed(path, options),
    );
    render(<AgentsPage />, { wrapper });

    expect(await screen.findByText("Nothing matches")).toBeVisible();
    expect(screen.queryByText("Nothing to review")).toBeNull();
  });

  it("reads the suggestions again when their failed read is retried", async () => {
    search.params = new URLSearchParams("show=review");
    const listed = vi.mocked(apiClient.get).getMockImplementation()!;
    let failing = true;
    vi.mocked(apiClient.get).mockImplementation((path, options) =>
      path === "/housekeeping/findings" && failing
        ? Promise.reject(new Error("Suggestions unavailable"))
        : listed(path, options),
    );
    render(<AgentsPage />, { wrapper });

    expect(await screen.findByText("Suggestions unavailable")).toBeVisible();
    failing = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByText("Old")).toBeInTheDocument();
    expect(screen.queryByText("Live")).toBeNull();
  });

  it("removes an archived binding the suggestion names from the agent's draft", async () => {
    const bound = {
      ...finding(LIVE, "archived_bindings"),
      rule: "agent_archived_bindings",
      params: {
        count: 2,
        bindings: [
          { type: "skill", id: "s1", name: "Refund policy" },
          { type: "mcp_connection", id: "m1", name: "Old wiki" },
          { type: "unknown", id: "x" },
        ],
      },
    };
    const spec = {
      name: "Live",
      skill_ids: ["s1", "s2"],
      skill_bindings: [],
      collection_ids: [],
      capabilities: [],
      mcp_servers: [{ account: "organization", connection_id: "m1" }],
    };
    const listed = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation((path, options) => {
      if (path === "/housekeeping/findings") return Promise.resolve({ items: [bound], total: 1 });
      if (path === "/agents/Live-id") {
        return Promise.resolve({ ...LIVE, draft_spec: spec, draft_revision: "r".repeat(64) });
      }
      return listed(path, options);
    });
    vi.mocked(apiClient.put).mockReset().mockResolvedValue({});
    render(<AgentsPage />, { wrapper });

    expect(
      await within(await card("Live")).findByText("2 archived items still linked"),
    ).toBeVisible();
    await openReview("Live");
    expect(screen.getByRole("menuitem", { name: "Remove Old wiki from the agent" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Archive" })).toBeNull();
    await userEvent.click(
      screen.getByRole("menuitem", { name: "Remove Refund policy from the agent" }),
    );

    await waitFor(() =>
      expect(apiClient.put).toHaveBeenCalledWith("/agents/Live-id/draft", {
        spec: { ...spec, skill_ids: ["s2"], skill_bindings: [] },
        expected_revision: "r".repeat(64),
      }),
    );
    expect(toast.success).toHaveBeenCalledWith(
      "Removed from the draft. Publish the agent for its runs to stop using it.",
      expect.objectContaining({ action: expect.objectContaining({ label: "Open agent" }) }),
    );
  });

  it("says so when removing an archived binding is refused", async () => {
    const bound = {
      ...finding(LIVE, "archived_bindings"),
      params: { count: 1, bindings: [{ type: "knowledge_base", id: "k1", name: "Handbook" }] },
    };
    const listed = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation((path, options) =>
      path === "/housekeeping/findings"
        ? Promise.resolve({ items: [bound], total: 1 })
        : path === "/agents/Live-id"
          ? Promise.reject(new Error("Agent unavailable"))
          : listed(path, options),
    );
    render(<AgentsPage />, { wrapper });

    await openReview("Live");
    await userEvent.click(screen.getByRole("menuitem", { name: "Remove Handbook from the agent" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Agent unavailable"));
  });

  it("badges an unused agent and offers to archive it", async () => {
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Idle");

    expect(await within(await card("Idle")).findByText("No real run in 61 days")).toBeVisible();
    expect(within(await card("Live")).queryByRole("button", { name: "Review" })).toBeNull();
    await openReview("Idle");
    expect(screen.queryByRole("menuitem", { name: "Delete…" })).toBeNull();
    await userEvent.click(screen.getByRole("menuitem", { name: "Archive" }));

    expect(
      await screen.findByRole("dialog", { name: "Archive Idle?" }, { timeout: 3000 }),
    ).toBeVisible();
  });

  it("shows no suggestion on an agent the caller may not edit", async () => {
    render(<AgentsPage />, { wrapper });
    await within(await card("Idle")).findByText("No real run in 61 days");

    expect(within(await card("Shared")).queryByText("No real run in 61 days")).toBeNull();
    expect(within(await card("Shared")).queryByRole("button", { name: "Review" })).toBeNull();
  });

  it("deletes a never-published draft for whoever created it, as a draft only", async () => {
    render(<AgentsPage />, { wrapper });
    await within(await card("Mine")).findByText("Never published");

    await openReview("Mine");
    expect(screen.queryByRole("menuitem", { name: "Archive" })).toBeNull();
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(/never published/);
    await userEvent.type(within(dialog).getByRole("textbox"), "mine");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() =>
      expect(apiClient.delete).toHaveBeenCalledWith("/agents/Mine-id", {
        params: { draft_only: "true" },
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("offers Archive, not Delete, on somebody else's draft", async () => {
    render(<AgentsPage />, { wrapper });
    await within(await card("Theirs")).findByText("Never published");

    await openReview("Theirs");

    expect(screen.getByRole("menuitem", { name: "Archive" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Delete…" })).toBeNull();
  });

  it("deletes an agent archived long ago for any editor", async () => {
    render(<AgentsPage />, { wrapper });
    await within(await card("Old")).findByText("Archived 200 days");

    await openReview("Old");
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(/every version of it/);
    await userEvent.type(within(dialog).getByRole("textbox"), "old");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(apiClient.delete).toHaveBeenCalledWith("/agents/Old-id"));
  });

  describe("models and costly models", () => {
    const unusedModel: HousekeepingFinding = {
      ...finding(LIVE, "model_never_used", 40),
      id: "f-model",
      resource_type: "model_profile",
      resource_id: "m1",
      resource_name: "Old GPT",
      rule: "model_profile_no_history",
    };

    function answer(byType: Record<string, HousekeepingFinding[]>, modelsInSummary = false) {
      const listed = vi.mocked(apiClient.get).getMockImplementation()!;
      vi.mocked(apiClient.get).mockImplementation((path, options) => {
        const params = options?.params;
        const type = Array.isArray(params) ? undefined : params?.resource_type;
        if (path === "/housekeeping/findings" && type !== undefined) {
          const items = byType[type] ?? [];
          return Promise.resolve({ items, total: items.length });
        }
        if (path === "/housekeeping/summary" && modelsInSummary) {
          return Promise.resolve({
            as_of: "2026-12-01T00:00:00Z",
            money_visible: true,
            items: ["agent", "model_profile"].map((resource_type) => ({
              resource_type,
              count: 1,
              oldest_since: "2026-11-01T00:00:00Z",
              newest_since: "2026-11-01T00:00:00Z",
              estimated_monthly_usd: null,
            })),
          });
        }
        return listed(path, options);
      });
    }

    it("gives the suggestion a line of its own, under who may use the agent", async () => {
      render(<AgentsPage />, { wrapper });

      const chip = await within(await card("Idle")).findByText("No real run in 61 days");
      const slot = chip.parentElement!.parentElement!;
      expect(slot.previousElementSibling).toHaveTextContent("Private");
      expect(slot).not.toHaveTextContent("Private");
    });

    it("leaves the models nothing uses to AI & services", async () => {
      search.params = new URLSearchParams("show=review");
      answer({ model_profile: [unusedModel] });
      render(<AgentsPage />, { wrapper });

      expect(await screen.findByText("Nothing to review")).toBeVisible();
      expect(screen.queryByRole("region", { name: "Models nothing uses" })).toBeNull();
    });

    it("counts only the agents on its banner, so it matches the cards To review shows", async () => {
      answer({ agent: [finding(IDLE, "no_real_run")], model_profile: [unusedModel] }, true);
      render(<AgentsPage />, { wrapper });

      expect(await screen.findByText(/^1 agent to review since Nov 1, 2026/)).toBeVisible();
      expect(screen.queryByText(/model/)).toBeNull();
    });

    it("lists the models nothing uses on AI & services inside the one banner counting them", async () => {
      answer({ model_profile: [unusedModel] }, true);
      render(<ModelsToReview />, { wrapper });

      const block = await screen.findByRole("region", {
        name: /^1 model to review since Nov 1, 2026/,
      });
      expect(within(block).getByText("Old GPT")).toBeVisible();
      expect(within(block).getByText("Never used")).toBeVisible();
      expect(screen.queryByRole("heading", { name: "Models nothing uses" })).toBeNull();
      expect(screen.queryByRole("status")).toBeNull();
      expect(within(block).queryByRole("button", { name: "Dismiss" })).toBeNull();
      const [review] = within(block).getAllByRole("button", { name: "Review" });

      await userEvent.tab();
      expect(review).toHaveFocus();
      await userEvent.keyboard("{Enter}");
      expect(await screen.findByRole("menuitem", { name: "Delete…" })).toBeVisible();
    });

    it("keeps the model rows, without a count, when the summary cannot be read", async () => {
      answer({ model_profile: [unusedModel] });
      const listed = vi.mocked(apiClient.get).getMockImplementation()!;
      vi.mocked(apiClient.get).mockImplementation((path, options) =>
        path === "/housekeeping/summary"
          ? Promise.reject(new Error("down"))
          : listed(path, options),
      );
      render(<ModelsToReview alone />, { wrapper });

      expect(await screen.findByText("Old GPT")).toBeVisible();
      expect(screen.getAllByRole("button", { name: "Review" })).toHaveLength(1);
      expect(screen.queryByText(/model to review since/)).toBeNull();
      expect(screen.queryByText("Nothing to review")).toBeNull();
    });

    it("keeps the model rows when the banner was dismissed on another visit", async () => {
      window.localStorage.setItem("housekeeping.banner.org-1.models", "2026-12-01T00:00:00Z");
      answer({ model_profile: [unusedModel] }, true);
      render(<ModelsToReview />, { wrapper });

      expect(await screen.findByText("Old GPT")).toBeVisible();
    });

    it("shows a model the caller hid instead of saying nothing is left to review", async () => {
      answer({ model_profile: [{ ...unusedModel, snoozed_until: "2027-01-09T12:00:00Z" }] });
      render(<ModelsToReview alone />, { wrapper });

      const hidden = await screen.findByRole("region", { name: "Hidden by you" });
      expect(within(hidden).getByText("Old GPT")).toBeVisible();
      expect(within(hidden).getByRole("button", { name: "Remind me now" })).toBeVisible();
      expect(screen.queryByText("Nothing to review")).toBeNull();
    });

    it("opens the model settings, not Archive, for an agent on a costly model", async () => {
      answer({
        agent: [
          {
            ...finding(LIVE, "expensive_model"),
            rule: "agent_expensive_model",
            params: {
              runs: 12,
              days: 30,
              profile: "Opus",
              cheaper_profile: "Haiku",
              per_run_usd: "0.4",
              cheaper_per_run_usd: "0.05",
            },
          },
        ],
      });
      render(<AgentsPage />, { wrapper });

      expect(
        await within(await card("Live")).findByText("Costly model, 12 runs in 30 days"),
      ).toBeVisible();
      await openReview("Live");

      expect(screen.queryByRole("menuitem", { name: "Archive" })).toBeNull();
      expect(screen.getByRole("menuitem", { name: "Open the model settings" })).toHaveAttribute(
        "href",
        "/agents/Live-id?focus=model",
      );
    });
  });
});

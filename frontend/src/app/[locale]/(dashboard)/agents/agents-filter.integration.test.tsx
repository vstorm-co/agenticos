import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { NextIntlClientProvider } from "next-intl";
import en from "../../../../../messages/en.json";
import uk from "../../../../../messages/uk.json";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AgentsPage from "./page";
import { qk } from "@/lib/query-keys";
import { apiClient } from "@/lib/api-client";
import type { Agent } from "@/types/agents";

/**
 * The agents gallery's status filter.
 *
 * It replaced a segmented control with a Select this session, and it does two
 * things rather than one: it narrows what is rendered, and it decides whether
 * archived agents are *fetched at all*. The second is easy to break while the
 * first still looks right - the list narrows correctly and the archived agents
 * are simply never there, which is indistinguishable from having none.
 */

vi.unmock("next-intl");

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// The locale-aware router wraps next/navigation's, which this file mocks in part.
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  // The header's "?" reads the path to decide whether this page has tips.
  usePathname: () => "/agents",
  // The System agents band opens for `?section=system`.
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));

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

function agent(name: string, status: Agent["status"]): Agent {
  return {
    id: `${name}-id`,
    slug: name.toLowerCase(),
    name,
    description: null,
    status,
    visibility: "private",
    owner_user_id: "u1",
    current_version_id: status === "published" ? "v1" : null,
    has_avatar: false,
    can_run: false,
    created_at: "2026-07-01T00:00:00Z",
  };
}

const AGENTS = [agent("Live", "published"), agent("Draft", "draft"), agent("Old", "archived")];
/** The facet's choices the server offers - every category on a visible agent. */
const CATEGORIES = ["reports", "sales"];

/** The category/tag facet the request carried, read out of either params shape. */
function facetOf(options: unknown): { category: string[]; tag: string[] } {
  const params = (options as { params?: Record<string, string> | [string, string][] } | undefined)
    ?.params;
  const pairs = Array.isArray(params)
    ? params
    : Object.entries(params ?? {}).map(([k, v]) => [k, v] as [string, string]);
  return {
    category: pairs.filter(([k]) => k === "category").map(([, v]) => v),
    tag: pairs.filter(([k]) => k === "tag").map(([, v]) => v),
  };
}

beforeEach(() => {
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.get).mockImplementation((path: string, options?: unknown) => {
    if (path === "/agents") {
      // The server applies the facet, so a non-matching category empties the page.
      const { category } = facetOf(options);
      if (category.length > 0 && !category.includes("sales")) {
        return Promise.resolve({ items: [], total: 0, categories: CATEGORIES, tags: [] });
      }
      return Promise.resolve({
        items: AGENTS,
        total: AGENTS.length,
        categories: CATEGORIES,
        tags: [],
      });
    }
    if (path === "/stats/attention") {
      return Promise.resolve({ from: "", to: "", items: attention.items });
    }
    return Promise.resolve({ items: [], total: 0 });
  });
  attention.items = [];
});

/** Tick one category in the facet menu - the choices are the server's, never typed. */
async function revealFilters() {
  const toggle = screen.getByRole("button", { name: /^Filters/ });
  if (toggle.getAttribute("aria-expanded") === "false") await userEvent.click(toggle);
}

async function pickCategory(name: string) {
  await revealFilters();
  await userEvent.click(screen.getByRole("button", { name: "Filter by category" }));
  await userEvent.click(await screen.findByRole("menuitemcheckbox", { name }));
}

/** The status Select, which has no `htmlFor` label of its own. */
function statusFilter() {
  return screen.getByRole("combobox", { name: "Filter by status" });
}

const attention = { items: [] as unknown[] };

describe("the agents gallery's attention badge", () => {
  it("flags an agent with answers rated down lately, and no other", async () => {
    attention.items = [
      {
        agent_id: "Live-id",
        name: "Live",
        rated_down: 2,
        failed_runs: 0,
        failing_suites: 0,
        can_edit: false,
      },
    ];
    render(<AgentsPage />, { wrapper });

    expect(await screen.findByRole("button", { name: /^Needs attention:/ })).toHaveAttribute(
      "title",
      "2 answers rated down",
    );
    expect(screen.getAllByRole("button", { name: /^Needs attention:/ })).toHaveLength(1);
    expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith("/stats/attention", expect.anything());
  });
});

describe("the agents gallery filter", () => {
  it("keeps status visible while secondary label filters are collapsed and reopened", async () => {
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Live");
    const toggle = screen.getByRole("button", { name: "Filters" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(statusFilter());
    await userEvent.click(screen.getByRole("option", { name: "draft" }));
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).not.toHaveTextContent("1");
    expect(statusFilter()).toBeVisible();
    await userEvent.click(toggle);
    expect(statusFilter()).toHaveTextContent("draft");
    expect(screen.getByText("Draft")).toBeVisible();
    expect(screen.queryByText("Live")).not.toBeInTheDocument();
  });

  it("shows every status on 'All'", async () => {
    render(<AgentsPage />, { wrapper });

    expect(await screen.findByText("Live")).toBeInTheDocument();
    expect(screen.getByText("Draft")).toBeInTheDocument();
    expect(screen.getByText("Old")).toBeInTheDocument();
  });

  it("asks the API for archived agents on 'All', or they could never be shown", async () => {
    // The filtering is client-side, so a request that omitted them would produce
    // a gallery that quietly cannot show an archived agent under any filter.
    render(<AgentsPage />, { wrapper });

    await waitFor(() =>
      expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith("/agents", {
        params: { include_archived: "true" },
      }),
    );
  });

  it("narrows to one status when one is chosen", async () => {
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Live");

    await userEvent.click(statusFilter());
    await userEvent.click(screen.getByRole("option", { name: "draft" }));

    expect(screen.getByText("Draft")).toBeInTheDocument();
    expect(screen.queryByText("Live")).toBeNull();
    expect(screen.queryByText("Old")).toBeNull();
  });

  it("stops fetching archived agents once they cannot be shown", async () => {
    // The reason the flag is derived from the filter rather than always on: two
    // of the four filters can never render an archived agent, so asking for them
    // is a larger response for nothing.
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Live");

    await userEvent.click(statusFilter());
    await userEvent.click(screen.getByRole("option", { name: "published" }));

    await waitFor(() =>
      expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith("/agents", undefined),
    );
  });

  it("keeps asking for archived agents when Archived is the filter", async () => {
    // The one that would break silently: filter to Archived, do not request them,
    // and the page renders "no agents match" forever.
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Live");

    await userEvent.click(statusFilter());
    await userEvent.click(screen.getByRole("option", { name: "archived" }));

    expect(await screen.findByText("Old")).toBeInTheDocument();
    expect(screen.queryByText("Live")).toBeNull();
  });

  it("drives the request with the category facet as tuple pairs", async () => {
    // The facet goes to the server so it filters the whole set, not the fetched
    // page - and a repeated key survives only as tuple pairs.
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Live");

    await pickCategory("sales");

    await waitFor(() => {
      const facets = vi
        .mocked(apiClient.get)
        .mock.calls.filter(([path]) => path === "/agents")
        .map(([, options]) => facetOf(options));
      expect(facets.some((f) => f.category.includes("sales"))).toBe(true);
    });
    // Live is still there: "sales" matches in the mock.
    expect(screen.getByText("Live")).toBeInTheDocument();
  });

  it("changes the query key with the facet, so a new selection is not answered from a stale page", async () => {
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Live");

    // A category the mock does not match empties the page - which only happens
    // if the facet actually reached a fresh request rather than a cached one.
    await pickCategory("reports");

    expect(await screen.findByText("Nothing matches")).toBeInTheDocument();
  });

  it("offers to create the first agent when there are none (#2072)", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0, categories: [], tags: [] });
    render(<AgentsPage />, { wrapper });

    expect(await screen.findByText("No agents yet")).toBeInTheDocument();
    // The empty-state create waits for the agent limit to be known.
    await waitFor(() =>
      expect(screen.getAllByRole("button", { name: "New agent" })).toHaveLength(2),
    );
    const create = screen.getAllByRole("button", { name: "New agent" });
    expect(create.filter((button) => button.hasAttribute("data-phone-create"))).toHaveLength(1);
    await userEvent.click(create[create.length - 1]!);

    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("shows the filter-empty copy, not 'no agents yet', for a zero-match facet", async () => {
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Live");

    await pickCategory("reports");

    expect(await screen.findByText("Nothing matches")).toBeInTheDocument();
    // The trap this guards: a zero-match server facet reading as an empty account.
    expect(screen.queryByText("No agents yet")).toBeNull();
    expect(screen.queryByText("Nobody has shared an agent with you yet.")).toBeNull();
  });

  it("clears the facet from the empty state, bringing the list back", async () => {
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Live");

    await pickCategory("reports");
    await screen.findByText("Nothing matches");
    await userEvent.keyboard("{Escape}");

    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));

    expect(await screen.findByText("Live")).toBeInTheDocument();
  });

  it("offers the server's categories as choices and hides a facet with none", async () => {
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Live");

    await revealFilters();
    await userEvent.click(screen.getByRole("button", { name: "Filter by category" }));

    const choices = await screen.findAllByRole("menuitemcheckbox");
    expect(choices.map((choice) => choice.textContent)).toEqual(["reports", "sales"]);
    // No agent carries a tag, so there is nothing to filter by and no menu for it.
    expect(screen.queryByRole("button", { name: "Filter by tag" })).toBeNull();
  });

  it("names the selection on the trigger and clears it from the menu", async () => {
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Live");

    await pickCategory("sales");
    await userEvent.click(await screen.findByRole("menuitemcheckbox", { name: "reports" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Filter by category" })).toHaveTextContent(
      "2 categories",
    );

    await revealFilters();
    await userEvent.click(screen.getByRole("button", { name: "Filter by category" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Clear filter" }));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Filter by category" })).toHaveTextContent(
        "All categories",
      ),
    );
  });

  it("searches by handle as well as by name", async () => {
    // The slug is what the agent is addressed by from Slack and the API, and it
    // is the one string on the card nobody could have typed by accident.
    render(<AgentsPage />, { wrapper });
    await screen.findByText("Live");

    await userEvent.type(screen.getByLabelText("Search agents"), "draft");

    expect(screen.getByText("Draft")).toBeInTheDocument();
    expect(screen.queryByText("Live")).toBeNull();
  });
});

it("shows a failed registry read with a retry instead of an empty gallery", async () => {
  const original = vi.mocked(apiClient.get).getMockImplementation();
  vi.mocked(apiClient.get).mockImplementation((path, options) =>
    path === "/agents"
      ? Promise.reject(new Error("Registry unavailable"))
      : original!(path, options),
  );
  render(<AgentsPage />, { wrapper });
  expect(await screen.findByRole("alert")).toHaveTextContent("Registry unavailable");
  expect(screen.queryByText("No agents yet")).not.toBeInTheDocument();
  const before = vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === "/agents").length;
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() =>
    expect(
      vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === "/agents").length,
    ).toBeGreaterThan(before),
  );
});

it("keeps cached agents visible and reports a failed refresh", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <NextIntlClientProvider locale="en" messages={en} timeZone="UTC">
      <QueryClientProvider client={client}>
        <AgentsPage />
      </QueryClientProvider>
    </NextIntlClientProvider>,
  );
  expect(await screen.findByText("Live")).toBeVisible();
  const original = vi.mocked(apiClient.get).getMockImplementation();
  vi.mocked(apiClient.get).mockImplementation((path, options) =>
    path === "/agents"
      ? Promise.reject(new Error("Refresh unavailable"))
      : original!(path, options),
  );
  await act(async () => {
    await client.invalidateQueries({ queryKey: qk.agents.all() });
  });
  expect(await screen.findByRole("alert")).toHaveTextContent("Refresh unavailable");
  expect(screen.getByText("Live")).toBeVisible();
  expect(screen.getByRole("button", { name: "Retry" })).toBeEnabled();
});

it("localizes every status filter option for Ukrainian readers", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <NextIntlClientProvider locale="uk" messages={uk} timeZone="UTC">
      <QueryClientProvider client={client}>
        <AgentsPage />
      </QueryClientProvider>
    </NextIntlClientProvider>,
  );
  await screen.findByText("Live");
  const filter = screen.getByRole("combobox", { name: uk.pages.agents.filterByStatus });
  expect(filter).toHaveTextContent("Усі");
  await userEvent.click(filter);
  for (const label of [
    uk.admin.all,
    uk.agents.statusPublished,
    uk.agents.statusDraft,
    uk.agents.statusArchived,
  ]) {
    expect(screen.getByRole("option", { name: label })).toBeVisible();
  }
});

describe("archiving from the gallery", () => {
  it("dims the agent's card while its archive is in flight", async () => {
    const listed = vi.mocked(apiClient.get).getMockImplementation()!;
    type Options = Parameters<typeof apiClient.get>[1];
    vi.mocked(apiClient.get).mockImplementation((path: string, options?: Options) =>
      path === "/agents"
        ? Promise.resolve({
            items: AGENTS.map((each) => ({ ...each, can_edit: true })),
            total: AGENTS.length,
            categories: CATEGORIES,
            tags: [],
          })
        : path === "/agents/Live-id/archive-impact"
          ? Promise.resolve({
              counts: {},
              items: [],
              others_watches: 0,
              hidden_tasks: 0,
              delegators: [],
              hidden_delegators: 0,
            })
          : listed(path, options),
    );
    vi.mocked(apiClient.post).mockReturnValueOnce(new Promise(() => {}));
    render(<AgentsPage />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "More actions for Live" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Archive" }));
    await userEvent.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Archive" }),
    );

    await waitFor(() =>
      expect(
        screen.getByRole("link", { name: "Open Live", hidden: true }).parentElement,
      ).toHaveClass("opacity-50"),
    );
    expect(
      screen.getByRole("link", { name: "Open Draft", hidden: true }).parentElement,
    ).not.toHaveClass("opacity-50");
    expect(apiClient.post).toHaveBeenCalledWith("/agents/Live-id/archive", {});
  });
});

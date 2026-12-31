import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import GroupsPage from "./page";
import GroupPage from "./[id]/page";
import { toast } from "sonner";

import { apiClient } from "@/lib/api-client";
import { useAuthStore, useOrgStore } from "@/stores";
import { permissionsOf, ROLE_CATALOG } from "@/test-utils/role-catalog";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: {
      ...actual.apiClient,
      get: vi.fn(),
      post: vi.fn(),
      patch: vi.fn(),
      delete: vi.fn(),
      raw: vi.fn(),
    },
  };
});
const saveBlob = vi.hoisted(() => vi.fn());
vi.mock("@/lib/file-access", () => ({ saveBlob }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => "/groups",
  useParams: () => ({}),
  redirect: vi.fn(),
  permanentRedirect: vi.fn(),
}));

const FINANCE = {
  id: "g-fin",
  organization_id: "org-1",
  name: "Finance",
  description: "Invoices and budgets",
  icon: "banknote",
  monthly_budget_usd: "50.000000" as string | null,
  member_count: 2,
  created_at: "2026-10-01T00:00:00Z",
};

let shared: unknown[];
/** Who is in Finance - a test making the reader its lead puts them here. */
let financeMembers: unknown[];

const QUALITY = {
  group_id: "g-fin",
  from_date: "2026-09-12",
  to_date: "2026-10-11",
  likes: 3,
  dislikes: 1,
  top_agents: [],
  down_rated: [],
};

let agents: Record<string, unknown>[] = [];

/** The test catalog's roles, plus `runs:view` where a test reads spend. */
function serve(
  role: string,
  { seesSpend = false, groupsFailed = false, managesBudget = false, noGroups = false } = {},
) {
  const granted = permissionsOf(role);
  if (managesBudget)
    granted.permissions = [...granted.permissions, { permission: "budgets:manage", scope: "all" }];
  if (seesSpend)
    granted.permissions = [...granted.permissions, { permission: "runs:view", scope: "all" }];
  vi.mocked(apiClient.get).mockImplementation((url: string) => {
    if (url === "/tasks/boards") return Promise.resolve([]);
    if (url === "/agents") return Promise.resolve({ items: agents, total: agents.length });
    if (url === "/roles/catalog") return Promise.resolve(ROLE_CATALOG);
    if (url.startsWith("/me/permissions")) return Promise.resolve(granted);
    if (url === "/orgs/org-1/groups")
      return groupsFailed
        ? Promise.reject(new Error("Controlled group read refusal"))
        : Promise.resolve(noGroups ? { items: [], total: 0 } : { items: [FINANCE], total: 1 });
    if (url === "/orgs/org-1/groups/spend")
      return Promise.resolve({
        since: "2026-10-01T00:00:00Z",
        items: [{ group_id: "g-fin", spent_usd: "41.500000", run_count: 12 }],
      });
    if (url === "/orgs/org-1/groups/g-fin/resources")
      return Promise.resolve({ items: shared, total: shared.length });
    if (url === "/orgs/org-1/groups/g-fin/quality") return Promise.resolve(QUALITY);
    if (url === "/orgs/org-1/groups/g-fin/members")
      return Promise.resolve({ items: financeMembers, total: financeMembers.length });
    return Promise.resolve({ items: [], total: 0 });
  });
}

async function mount(page: ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  await act(async () => {
    render(
      <QueryClientProvider client={client}>
        <Suspense>{page}</Suspense>
      </QueryClientProvider>,
    );
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  useOrgStore.setState({ activeOrgId: "org-1", refusedOrgIds: [] });
  shared = [];
  agents = [];
  financeMembers = [];
});

/** The group's form, from the page's "…" menu. */
async function openEditor() {
  await userEvent.click(await screen.findByRole("button", { name: "More actions" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Edit group" }));
}

describe("the groups page", () => {
  it("lists the departments, each opening its own page", async () => {
    serve("viewer");
    await mount(<GroupsPage />);

    const link = await screen.findByRole("link", { name: "Finance" });
    expect(link).toHaveAttribute("href", "/groups/g-fin");
    expect(screen.queryByRole("button", { name: "Add departments" })).toBeNull();
  });

  it("adds departments from the templates for somebody who manages members", async () => {
    serve("owner");
    vi.mocked(apiClient.post).mockResolvedValue(FINANCE);
    await mount(<GroupsPage />);

    await userEvent.click(await screen.findByRole("button", { name: "Add departments" }));
    await userEvent.click(screen.getByRole("button", { name: /Add 5 departments/ }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalledTimes(5));
    expect(apiClient.post).toHaveBeenCalledWith("/orgs/org-1/groups", {
      name: "Sales",
      description: "Customers, deals and the pipeline.",
      icon: "briefcase",
    });
  });

  it("opens the forms and the members from the list", async () => {
    serve("owner");
    await mount(<GroupsPage />);

    await userEvent.click(await screen.findByRole("button", { name: "New group" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    await userEvent.click(screen.getByRole("button", { name: "Members of Finance" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("opens the group form from the empty state's New group, not the templates", async () => {
    serve("owner", { noGroups: true });
    await mount(<GroupsPage />);

    await screen.findByText("No groups yet");
    const creates = screen.getAllByRole("button", { name: "New group" });
    await userEvent.click(creates[creates.length - 1]!);
    expect(await screen.findByRole("dialog")).toHaveAccessibleName(/group/i);
    expect(screen.getByLabelText("Name")).toBeInTheDocument();
  });

  it("gives a new group a mark, and takes it back on a second click", async () => {
    serve("owner");
    vi.mocked(apiClient.post).mockResolvedValue(FINANCE);
    await mount(<GroupsPage />);

    await userEvent.click(await screen.findByRole("button", { name: "New group" }));
    await userEvent.type(screen.getByLabelText("Name"), "Legal");
    await userEvent.click(screen.getByRole("button", { name: "Money" }));
    await userEvent.click(screen.getByRole("button", { name: "Scales" }));
    await userEvent.click(screen.getByRole("button", { name: "Scales" }));
    await userEvent.click(screen.getByRole("button", { name: "Scales" }));
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/orgs/org-1/groups", {
        name: "Legal",
        description: null,
        icon: "scale",
      }),
    );
  });

  it("caps a department's month, and lifts the cap when the box is emptied (#2072)", async () => {
    serve("owner", { managesBudget: true });
    vi.mocked(apiClient.patch).mockResolvedValue(FINANCE);
    await mount(<GroupPage params={Promise.resolve({ id: "g-fin" })} />);

    await openEditor();
    const budget = screen.getByLabelText("Monthly budget (USD)");
    expect(budget).toHaveValue("50");
    await userEvent.clear(budget);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith(
        "/orgs/org-1/groups/g-fin",
        expect.objectContaining({ monthly_budget_usd: null }),
      ),
    );

    await openEditor();
    await userEvent.clear(screen.getByLabelText("Monthly budget (USD)"));
    await userEvent.type(screen.getByLabelText("Monthly budget (USD)"), "80");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenLastCalledWith(
        "/orgs/org-1/groups/g-fin",
        expect.objectContaining({
          monthly_budget_usd: "80",
          monetary_inputs: { monthly_budget_usd: { amount: "80", currency: "USD" } },
        }),
      ),
    );
  });
});

describe("one group's page", () => {
  it("shows its lead the department's answer quality, without runs:view (#2101)", async () => {
    serve("member");
    useAuthStore.setState({ user: { id: "u-lead" } as never });
    financeMembers = [{ user_id: "u-lead", email: "lead@acme.test", is_lead: true }];
    await mount(<GroupPage params={Promise.resolve({ id: "g-fin" })} />);

    expect(await screen.findByText("Answer quality")).toBeInTheDocument();
    expect(await screen.findByText("helpful - 3 of 4 ratings")).toBeInTheDocument();
    // The month's spend stays with whoever sees runs.
    expect(screen.queryByText("This month")).toBeNull();
  });

  it("shows a member who neither leads it nor sees runs none of it", async () => {
    serve("member");
    useAuthStore.setState({ user: { id: "u-anna" } as never });
    financeMembers = [{ user_id: "u-anna", email: "anna@acme.test", is_lead: false }];
    await mount(<GroupPage params={Promise.resolve({ id: "g-fin" })} />);

    expect(await screen.findByText("Nothing is shared with Finance yet")).toBeInTheDocument();
    expect(screen.queryByText("Answer quality")).toBeNull();
    expect(apiClient.get).not.toHaveBeenCalledWith("/orgs/org-1/groups/g-fin/quality", {
      params: {},
    });
  });

  it("shows what was shared with the department, by kind", async () => {
    serve("viewer");
    shared = [
      { kind: "skill", id: "s1", name: "month-end-close", level: "use" },
      { kind: "agent", id: "a1", name: "Accounts payable", level: "read" },
    ];
    await mount(<GroupPage params={Promise.resolve({ id: "g-fin" })} />);

    expect(await screen.findByRole("link", { name: /month-end-close/ })).toHaveAttribute(
      "href",
      "/skills/s1",
    );
    expect(screen.getByRole("link", { name: /Accounts payable/ })).toHaveAttribute(
      "href",
      "/agents/a1",
    );
    expect(screen.getByText("can use")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit group" })).toBeNull();
  });

  it("draws its agents as cards that open a chat, or the agent itself where it cannot run", async () => {
    serve("owner");
    const base = { kind: "agent", status: "published", visibility: "org", has_avatar: false };
    agents = [
      { ...base, id: "a1", name: "Accounts payable", slug: "ap", can_run: true },
      { ...base, id: "a2", name: "Closer", slug: "closer", can_run: false },
    ];
    shared = [
      { kind: "agent", id: "a1", name: "Accounts payable", level: "use" },
      { kind: "agent", id: "a2", name: "Closer", level: "read" },
    ];
    await mount(<GroupPage params={Promise.resolve({ id: "g-fin" })} />);

    expect(
      await screen.findByRole("link", { name: "Start a chat with Accounts payable" }),
    ).toHaveAttribute("href", "/chat?with=a1");
    expect(screen.getByRole("link", { name: "Open Closer" })).toHaveAttribute("href", "/agents/a2");
    await userEvent.click(
      screen.getByRole("button", { name: "Agent, app, skill or knowledge base" }),
    );
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("says how to give a department something when it has nothing", async () => {
    serve("owner");
    await mount(<GroupPage params={Promise.resolve({ id: "g-fin" })} />);

    expect(await screen.findByText("Nothing is shared with Finance yet")).toBeInTheDocument();
    // The empty state's own way forward, beside the header's.
    const adds = screen.getAllByRole("button", { name: "Add to this group" });
    await userEvent.click(adds[adds.length - 1]!);
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    await openEditor();
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "2 members" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("shows the month against the cap and exports it, for someone who sees spend (#2072)", async () => {
    serve("owner", { seesSpend: true });
    vi.mocked(apiClient.raw).mockResolvedValue(new Response("member,agent,runs,cost_usd"));
    await mount(<GroupPage params={Promise.resolve({ id: "g-fin" })} />);

    expect(await screen.findByText("$41.50")).toBeInTheDocument();
    expect(screen.getByText("of the $50.00 monthly cap - $8.50 left")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    await waitFor(() =>
      expect(saveBlob).toHaveBeenCalledWith(expect.anything(), "Finance-spend.csv"),
    );
  });

  it("shows no amount until the month's spend is known", async () => {
    serve("owner", { seesSpend: true });
    const answer = vi.mocked(apiClient.get).getMockImplementation()!;
    let arrive = () => {};
    vi.mocked(apiClient.get).mockImplementation(async (url, ...rest) => {
      if (url === "/orgs/org-1/groups/spend")
        await new Promise<void>((resolve) => {
          arrive = resolve;
        });
      return answer(url, ...rest);
    });
    await mount(<GroupPage params={Promise.resolve({ id: "g-fin" })} />);

    await screen.findByText("This month");
    // The answer quality below loads too; only the month is left waiting.
    await waitFor(() => expect(screen.getAllByRole("status", { name: "Loading" })).toHaveLength(1));
    expect(document.body).not.toHaveTextContent("$");
    expect(document.body).not.toHaveTextContent("0 runs");

    arrive();
    expect(await screen.findByText("$41.50")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading" })).toBeNull();
  });

  it("says a department without a cap has none, and a failed export says why", async () => {
    FINANCE.monthly_budget_usd = null;
    serve("owner", { seesSpend: true });
    vi.mocked(apiClient.raw).mockRejectedValue(new Error("boom"));
    await mount(<GroupPage params={Promise.resolve({ id: "g-fin" })} />);

    expect(await screen.findByText("spent this month - no monthly cap")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(saveBlob).not.toHaveBeenCalled();
    FINANCE.monthly_budget_usd = "50.000000";
  });

  it("says when the group is not one of this organization's", async () => {
    serve("viewer");
    await mount(<GroupPage params={Promise.resolve({ id: "g-gone" })} />);

    expect(await screen.findByText("Group not found")).toBeInTheDocument();
  });
});

it("puts shared resources before the department's usage panels", async () => {
  serve("owner", { seesSpend: true });
  shared = [{ kind: "skill", id: "s1", name: "month-end-close", level: "use" }];
  await mount(<GroupPage params={Promise.resolve({ id: "g-fin" })} />);
  const resources = await screen.findByText("Agents for this group");
  const usage = await screen.findByText("This month");
  expect(resources.compareDocumentPosition(usage) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

it("retries a failed department read without labelling it not found", async () => {
  serve("owner", { groupsFailed: true });
  shared = [{ kind: "skill", id: "s1", name: "month-end-close", level: "use" }];
  await mount(<GroupPage params={Promise.resolve({ id: "g-fin" })} />);
  expect(await screen.findByRole("button", { name: "Retry" })).toBeVisible();
  expect(screen.queryByText("Group not found")).toBeNull();
  serve("owner");
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("Agents for this group")).toBeVisible();
});

it("clears an unmatched group search from the shared empty state", async () => {
  serve("viewer");
  await mount(<GroupsPage />);
  await screen.findByRole("link", { name: "Finance" });
  const search = screen.getByRole("textbox", { name: "Search departments…" });
  await userEvent.type(search, "unmatched");
  await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(search).toHaveValue("");
  expect(screen.getByText("Finance")).toBeVisible();
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { it, expect, vi } from "vitest";
import { ExploreCatalog, SidebarPins } from "./catalog";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { Perm } from "@/types/permissions";
import type { Agent } from "@/types/agents";
import type { Artifact } from "@/types/artifact";

const can = vi.fn((_permission: string) => true);
const get = vi.fn();
const retryPermissions = vi.fn();
const retryAgents = vi.fn();
const permissionError = vi.fn<() => Error | null>(() => null);
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can, error: permissionError(), refetch: retryPermissions }),
}));
vi.mock("@/lib/api-client", () => ({ apiClient: { get: (url: string) => get(url) } }));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents, refetch: retryAgents }) }));
const ask = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-ask-agenticos", () => ({ useAskAgenticOS: () => ask }));
vi.mock("@/components/onboarding/page-help", () => ({ PageHelp: () => null }));

const agent: Agent = {
  id: "help",
  slug: "support",
  name: "Support assistant",
  description: "Find answers in product guides and prepare replies.",
  status: "published",
  can_run: true,
  current_version_id: "v1",
  visibility: "private",
  owner_user_id: null,
  my_departments: ["Engineering", "Support"],
  categories: ["Operations"],
  tags: ["Product"],
};
const agents: Agent[] = [
  agent,
  {
    ...agent,
    id: "sales",
    slug: "sales",
    name: "Sales coach",
    description: "Prepare for your next customer meeting.",
    my_departments: ["Sales"],
  },
  { ...agent, id: "private", name: "Restricted", can_run: false },
];
const app: Artifact = {
  id: "reports",
  title: "Weekly reports",
  name: "reports",
  agent_id: null,
  visibility: "org",
  environment_id: null,
  environment_name: null,
  owner_user_id: null,
  public_url: null,
  live: false,
  archived_at: null,
  published_at: "",
  created_at: "",
  updated_at: null,
  current_version: {
    id: "version",
    number: 1,
    media_type: "text/html",
    size_bytes: 100,
    run_id: null,
    restored_from: null,
    consent_state: "not_needed",
    created_at: "",
  },
};
const NOTHING = { items: [], total: 0 };
/** Only the apps listing answers with anything; projects and tables are empty. */
const listed = (url: string, apps: Artifact[]) =>
  url.startsWith("/apps") ? { items: apps, total: apps.length } : NOTHING;

/** Radix opens on the keyboard in jsdom, where a pointer cannot be captured. */
async function pick(filter: string, option: string) {
  screen.getByRole("combobox", { name: filter }).focus();
  await userEvent.keyboard("{Enter}");
  await userEvent.click(await screen.findByRole("option", { name: option }));
}

it("uses the full authorized catalog, isolates pins and drops revoked entries", async () => {
  useAuthStore.setState({
    user: { id: "viewer", email: "viewer@example.com", is_active: true, created_at: "" },
  });
  useOrgStore.setState({ activeOrgId: "team" });
  get.mockImplementation(async (url: string) =>
    url.startsWith("/apps")
      ? {
          items: url.includes("skip=0")
            ? [{ ...app, id: "archived", title: "Archived", archived_at: "yesterday" }]
            : [app],
          total: 2,
        }
      : NOTHING,
  );
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  const view = (
    <QueryClientProvider client={client}>
      <ExploreCatalog />
      <aside>
        <SidebarPins />
      </aside>
    </QueryClientProvider>
  );
  const { rerender } = render(view);
  const user = userEvent.setup();
  await screen.findByText("Weekly reports");
  expect(screen.queryByText("Archived")).toBeNull();
  expect(screen.queryByText("Restricted")).toBeNull();
  expect(screen.getAllByRole("listitem")).toHaveLength(3);
  expect(screen.queryByLabelText("All departments")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Filters" }));
  await pick("All departments", "Engineering");
  expect(screen.getAllByRole("listitem")).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Clear filters" }));
  await user.type(screen.getByPlaceholderText("Search everything here"), "product guides");
  await user.click(screen.getByRole("button", { name: "Pin Support assistant" }));
  await user.clear(screen.getByPlaceholderText("Search everything here"));
  const sidebar = within(screen.getByRole("complementary"));
  expect(sidebar.getByRole("link")).toHaveAttribute("href", "/chat?with=help");
  await user.click(screen.getByRole("button", { name: "Pinned" }));
  expect(screen.getAllByRole("listitem")).toHaveLength(1);
  act(() => useOrgStore.setState({ activeOrgId: "other" }));
  expect(sidebar.queryByRole("link")).toBeNull();
  act(() => useOrgStore.setState({ activeOrgId: "team" }));
  expect(sidebar.getByRole("link")).toBeVisible();
  can.mockImplementation((permission) => permission !== Perm.agentsView);
  rerender(
    <QueryClientProvider client={client}>
      <ExploreCatalog />
      <aside>
        <SidebarPins />
      </aside>
    </QueryClientProvider>,
  );
  expect(sidebar.queryByRole("link")).toBeNull();
  expect(screen.queryByText("Support assistant")).toBeNull();
});

it("orders recent visits, unpins from the sidebar and combines filters", async () => {
  can.mockReturnValue(true);
  useAuthStore.setState({
    user: { id: "reviewer", email: "another@example.com", is_active: true, created_at: "" },
  });
  useOrgStore.setState({ activeOrgId: "team" });
  get.mockImplementation(async (url: string) => listed(url, [app]));
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  const navigate = vi.fn();
  render(
    <QueryClientProvider client={client}>
      <ExploreCatalog />
      <aside>
        <SidebarPins onNavigate={navigate} />
      </aside>
    </QueryClientProvider>,
  );
  const user = userEvent.setup();
  await screen.findByText("Weekly reports");
  const click = async (name: string) => user.click(screen.getByRole("button", { name }));
  // Each kind under its own heading, and none for a kind there is nothing of.
  expect(
    within(screen.getByRole("region", { name: "Apps" })).getByText("Weekly reports"),
  ).toBeVisible();
  expect(screen.getByRole("region", { name: "Agents" })).toBeVisible();
  expect(screen.queryByRole("region", { name: "Tables" })).toBeNull();
  await click("My departments");
  expect(screen.getAllByRole("listitem")).toHaveLength(2);
  await click("All available");
  await click("Filters");
  await pick("All departments", "Organization-wide");
  expect(screen.getAllByRole("listitem")).toHaveLength(1);
  await click("Clear filters");
  await pick("All types", "Apps");
  await pick("All categories", "Operations");
  expect(screen.getByText("No matches")).toBeVisible();
  await click("Clear filters");
  await pick("All tags", "Product");
  expect(screen.queryByText("Weekly reports")).toBeNull();
  await click("Clear filters");
  await user.click(screen.getByRole("link", { name: /Open/ }));
  await click("Pin Weekly reports");
  await click("Pin Support assistant");
  const side = within(screen.getByRole("complementary"));
  await user.click(side.getByRole("link", { name: "Support assistant" }));
  expect(navigate).toHaveBeenCalledOnce();
  await user.click(side.getByRole("button", { name: "Unpin Weekly reports" }));
  await click("Recently used");
  expect(
    screen.getAllByRole("listitem").map((card) => within(card).getByRole("heading").textContent),
  ).toEqual(["Support assistant", "Weekly reports"]);
});
it("retries a failed listing without showing cached entries as successful", async () => {
  can.mockReturnValue(true);
  permissionError.mockReturnValue(new Error("Offline"));
  useOrgStore.setState({ activeOrgId: "retry" });
  useAuthStore.setState({
    user: { id: "user", email: "user@example.com", is_active: true, created_at: "" },
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  get.mockRejectedValueOnce(new Error("Offline")).mockResolvedValue({ items: [], total: 0 });
  render(
    <QueryClientProvider client={client}>
      <ExploreCatalog />
    </QueryClientProvider>,
  );
  await userEvent.click(within(await screen.findByRole("alert")).getByRole("button"));
  expect(retryPermissions).toHaveBeenCalledOnce();
  expect(retryAgents).toHaveBeenCalledOnce();
});

it("shows private agents without optional metadata and retries only permissions on denial", async () => {
  can.mockImplementation((permission) => permission === Perm.agentsView);
  permissionError.mockReturnValue(null);
  useAuthStore.setState({
    user: { id: "other", email: "other@example.com", is_active: true, created_at: "" },
  });
  useOrgStore.setState({ activeOrgId: "empty" });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const basic = { ...agent, id: "empty", name: "Drafting", description: null };
  delete basic.my_departments;
  agents.push(basic);
  try {
    const view = () => (
      <QueryClientProvider client={client}>
        <ExploreCatalog />
      </QueryClientProvider>
    );
    const { rerender } = render(view());
    expect(screen.getByText("Drafting")).toBeVisible();
    permissionError.mockReturnValue(new Error("Offline"));
    can.mockReturnValue(false);
    retryAgents.mockClear();
    rerender(view());
    await userEvent.click(within(screen.getByRole("alert")).getByRole("button"));
    expect(retryAgents).not.toHaveBeenCalled();
  } finally {
    agents.pop();
  }
});

const viewport = vi.hoisted(() => ({ phone: false }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => viewport.phone }));
it("lists every card on a phone, with the filters behind one button", async () => {
  viewport.phone = true;
  try {
    can.mockReturnValue(true);
    get.mockImplementation(async (url: string) => listed(url, [app]));
    useAuthStore.setState({
      user: { id: "mobile", email: "mobile@example.com", is_active: true, created_at: "" },
    });
    useOrgStore.setState({ activeOrgId: "team" });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ExploreCatalog />
      </QueryClientProvider>,
    );
    await screen.findByText("Weekly reports");
    expect(screen.getAllByRole("listitem").length).toBeGreaterThan(1);
    expect(screen.queryByLabelText("All types")).toBeNull();
    expect(screen.queryByLabelText("All departments")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Filters" }));
    expect(screen.getByLabelText("All departments")).toBeVisible();
    await pick("All types", "Apps");
    await pick("All types", "All types");
    await userEvent.keyboard("{Escape}");
    await userEvent.type(screen.getByLabelText("Search everything here"), "sales");
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
  } finally {
    viewport.phone = false;
  }
});

it("finds who does a task in the person's own words, and hands on what nobody does", async () => {
  can.mockReturnValue(true);
  permissionError.mockReturnValue(null);
  get.mockImplementation(async (url: string) => listed(url, [app]));
  useAuthStore.setState({
    user: { id: "asker", email: "asker@example.com", is_active: true, created_at: "" },
  });
  useOrgStore.setState({ activeOrgId: "team" });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ExploreCatalog />
    </QueryClientProvider>,
  );
  await screen.findByText("Weekly reports");
  const search = screen.getByLabelText("Search everything here");
  await userEvent.type(search, "meetings with a customer");
  expect(screen.getAllByRole("listitem")).toHaveLength(1);
  expect(screen.getByRole("heading", { name: "Sales coach" })).toBeVisible();
  await userEvent.clear(search);
  await userEvent.type(search, "translate contracts");
  expect(screen.getByText("No matches")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Ask AgenticOS" }));
  expect(ask).toHaveBeenCalledExactlyOnceWith("translate contracts");
});

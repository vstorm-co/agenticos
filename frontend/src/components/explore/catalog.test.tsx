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
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can }) }));
vi.mock("@/lib/api-client", () => ({ apiClient: { get: (url: string) => get(url) } }));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents }) }));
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
it("uses the full authorized catalog, isolates pins and drops revoked entries", async () => {
  useAuthStore.setState({
    user: { id: "viewer", email: "viewer@example.com", is_active: true, created_at: "" },
  });
  useOrgStore.setState({ activeOrgId: "team" });
  get.mockImplementation(async (url: string) => ({
    items: url.includes("skip=0")
      ? [{ ...app, id: "archived", title: "Archived", archived_at: "yesterday" }]
      : [app],
    total: 2,
  }));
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
  expect(screen.getAllByRole("article")).toHaveLength(3);
  await user.selectOptions(screen.getByLabelText("All departments"), "Engineering");
  expect(screen.getAllByRole("article")).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Clear filters" }));
  await user.type(screen.getByPlaceholderText("Search agents and apps"), "product guides");
  await user.click(screen.getByRole("button", { name: "Pin Support assistant" }));
  await user.click(screen.getByRole("button", { name: "Clear filters" }));
  const sidebar = within(screen.getByRole("complementary"));
  expect(sidebar.getByRole("link")).toHaveAttribute("href", "/chat?new=workspace&answerer=help");
  await user.click(screen.getByRole("button", { name: "Pinned" }));
  expect(screen.getAllByRole("article")).toHaveLength(1);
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

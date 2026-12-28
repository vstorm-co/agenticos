import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import * as navigation from "next/navigation";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SkillsPage from "./page";
import type { SkillSection, SkillSummary } from "@/types/providers";
import { useOrgStore } from "@/stores/org-store";

/**
 * Arranging the Skills page.
 *
 * The plain grid unless the address asks for sections, the choice kept in the address,
 * the plain paged grid one pick away, and the search narrowing the sections
 * the server arranges rather than a page the browser happens to hold.
 */

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/lib/api-client", () => ({
  apiClient: { get, post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
  ApiError: class extends Error {},
}));
const layout = vi.hoisted(() => ({ phone: false }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => layout.phone }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true, isLoading: false }),
}));
vi.mock("@/components/agents/add-to-agent", () => ({ AddToAgent: () => null }));
vi.mock("@/components/skills/proposed-changes", () => ({ ProposedChanges: () => null }));
vi.mock("@/components/skills/skill-gallery-dialog", () => ({ SkillGalleryDialog: () => null }));
vi.mock("@/components/skills/create-skill-dialog", () => ({ CreateSkillDialog: () => null }));

function skill(name: string, overrides: Partial<SkillSummary> = {}): SkillSummary {
  return {
    id: `id-${name}`,
    name,
    description: `What ${name} is for.`,
    category: null,
    visibility: "org",
    file_count: 0,
    built_in: false,
    excerpt: "",
    ...overrides,
  };
}

const REFUNDS = skill("refunds");
const BY: Record<string, SkillSection[]> = {
  agent: [
    {
      key: "agent:a2",
      kind: "agent",
      count: 1,
      agent: { id: "a2", name: "Billing", slug: "billing" },
      items: [REFUNDS],
    },
    {
      key: "agent:a1",
      kind: "agent",
      count: 2,
      agent: { id: "a1", name: "Support desk", slug: "support-desk" },
      items: [REFUNDS, skill("tone")],
    },
    { key: "unused", kind: "unused", count: 1, items: [skill("lonely")] },
  ],
  origin: [
    { key: "origin:org", kind: "org", count: 2, items: [REFUNDS, skill("tone")] },
    {
      key: "origin:gallery:finance",
      kind: "gallery",
      industry: "finance",
      count: 1,
      items: [skill("ledger-close", { built_in: true, gallery_industry: "finance" })],
    },
  ],
};

function answer(url: string) {
  const path = new URL(url, "http://test");
  if (path.pathname === "/skills/sections") {
    const arrange = path.searchParams.get("arrange") ?? "agent";
    return Promise.resolve({
      arrange,
      sections: BY[arrange] ?? [],
      total: 3,
      categories: [],
      suggested_categories: [],
    });
  }
  if (path.pathname === "/skills") {
    return Promise.resolve({
      items: [REFUNDS, skill("tone"), skill("lonely")],
      total: 3,
      categories: [],
      suggested_categories: [],
    });
  }
  return Promise.resolve({ items: [], total: 0 });
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function requested(prefix: string): string[] {
  return get.mock.calls.map(([url]) => String(url)).filter((url) => url.startsWith(prefix));
}

async function arrangeBy(current: string, next: string) {
  await userEvent.click(screen.getByRole("button", { name: current }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: next }));
}

beforeEach(async () => {
  const { ReadonlyURLSearchParams } = await vi.importActual<typeof navigation>("next/navigation");
  vi.clearAllMocks();
  layout.phone = false;
  window.history.replaceState({}, "", "/skills?arrange=agent");
  vi.spyOn(navigation, "useSearchParams").mockImplementation(
    () => new ReadonlyURLSearchParams(window.location.search),
  );
  get.mockImplementation(answer);
});

describe("arranging the skills page", () => {
  it("opens the plain paged grid by default without loading sections", async () => {
    window.history.replaceState({}, "", "/skills");
    render(<SkillsPage />, { wrapper });
    expect(await screen.findByText("lonely")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "No sections" })).toBeVisible();
    expect(requested("/skills/sections")).toEqual([]);
    expect(requested("/skills?")).toContain("/skills?sort=name&skip=0&limit=50");
  });

  it("arranges by agent when explicitly chosen, a shared skill under each of its agents", async () => {
    render(<SkillsPage />, { wrapper });

    expect(await screen.findByText("Support desk")).toBeInTheDocument();
    expect(screen.getByText("Billing")).toBeInTheDocument();
    expect(screen.getByText("Not used by an agent you can see")).toBeInTheDocument();
    expect(screen.getAllByText("refunds")).toHaveLength(2);
    expect(requested("/skills/sections")).toContain("/skills/sections?arrange=agent&sort=name");
    expect(requested("/skills?")).toEqual([]);
  });

  it("shows the plain paged grid when picked, and keeps the pick in the address", async () => {
    render(<SkillsPage />, { wrapper });
    await screen.findByText("Support desk");

    await arrangeBy("By agent", "No sections");

    expect(await screen.findByText("lonely")).toBeInTheDocument();
    expect(screen.queryByText("Support desk")).not.toBeInTheDocument();
    expect(requested("/skills?")).toContain("/skills?sort=name&skip=0&limit=50");
    expect(window.location.search).toBe("");

    await arrangeBy("No sections", "By agent");
    expect(await screen.findByText("Support desk")).toBeInTheDocument();
    expect(window.location.search).toBe("?arrange=agent");
  });

  it("splits shipped skills by gallery industry when arranged by origin", async () => {
    render(<SkillsPage />, { wrapper });
    await screen.findByText("Support desk");

    await arrangeBy("By agent", "By origin");

    expect(await screen.findByText("Built-in · Finance and insurance")).toBeInTheDocument();
    expect(screen.getByText("Organization")).toBeInTheDocument();
    expect(window.location.search).toBe("?arrange=origin");
  });

  it("narrows the arranged sections with the search, on the server", async () => {
    render(<SkillsPage />, { wrapper });
    await screen.findByText("Support desk");

    await userEvent.type(screen.getByPlaceholderText("Search skills…"), "refund");

    await waitFor(() =>
      expect(requested("/skills/sections")).toContain(
        "/skills/sections?arrange=agent&sort=name&q=refund",
      ),
    );
  });

  it("says there is nothing yet when no section holds a skill", async () => {
    get.mockImplementation((url: string) =>
      url.startsWith("/skills/sections")
        ? Promise.resolve({ arrange: "agent", sections: [], total: 0, categories: [] })
        : answer(url),
    );
    render(<SkillsPage />, { wrapper });

    expect(await screen.findByText("No skills yet")).toBeInTheDocument();
  });
});

describe("the To review view", () => {
  it("is picked in the Filters sheet on a phone, whose button counts it and holds the tour", async () => {
    layout.phone = true;
    window.history.replaceState({}, "", "/skills");
    render(<SkillsPage />, { wrapper });
    await screen.findByText("refunds");
    expect(screen.queryByRole("combobox", { name: "Show" })).toBeNull();
    const filters = screen.getByRole("button", { name: "Filters" });
    expect(document.querySelector('[data-tour="skills-archived"]')).toBe(filters);

    await userEvent.click(filters);
    const sheet = await screen.findByRole("dialog", { name: "Filters" });
    await userEvent.click(within(sheet).getByRole("combobox", { name: "Show" }));
    await userEvent.click(screen.getByRole("option", { name: "Archived" }));
    await waitFor(() => expect(window.location.search).toBe("?show=archived"));
    await userEvent.click(within(sheet).getByRole("button", { name: "Done" }));

    expect(await screen.findByRole("button", { name: "Filters 1" })).toHaveAttribute(
      "data-filters-active",
    );
  });

  it("drops the group and category filters, which suggestions do not carry", async () => {
    window.history.replaceState({}, "", "/skills?group=g1");
    get.mockImplementation((url: string) =>
      new URL(url, "http://test").pathname === "/skills"
        ? Promise.resolve({
            items: [REFUNDS],
            total: 1,
            categories: ["devops"],
            suggested_categories: [],
          })
        : answer(url),
    );
    render(<SkillsPage />, { wrapper });
    await screen.findByText("refunds");
    await userEvent.click(screen.getByRole("button", { name: "Filters 1" }));
    expect(await screen.findByRole("button", { name: /All categories/ })).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Filter by group" })).toBeVisible();

    await userEvent.click(screen.getByRole("combobox", { name: "Show" }));
    await userEvent.click(screen.getByRole("option", { name: "To review" }));

    await waitFor(() => expect(window.location.search).toBe("?show=review"));
    expect(screen.getByRole("combobox", { name: "Show" })).toHaveTextContent("To review");
    expect(screen.queryByRole("button", { name: /All categories/ })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Filter by group" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Name" })).toBeNull();
  });

  it("counts the skills it shows rather than waiting on the catalog's count", async () => {
    window.history.replaceState({}, "", "/skills?show=review");
    useOrgStore.setState({ activeOrgId: "org-1" });
    get.mockImplementation((url: string) => {
      const path = new URL(url, "http://test").pathname;
      if (path === "/housekeeping/findings") {
        return Promise.resolve({
          items: [
            {
              id: "f1",
              resource_type: "skill",
              resource_id: REFUNDS.id,
              resource_name: REFUNDS.name,
              rule: "skill_unused",
              reason_key: "unused",
              params: { days: 90 },
              estimated_monthly_usd: null,
              personal: false,
              evidence_as_of: "2026-12-01T00:00:00Z",
              first_seen_at: "2026-11-01T00:00:00Z",
              snoozed_until: null,
            },
          ],
          total: 1,
        });
      }
      if (path === "/skills") {
        return Promise.resolve({
          items: [REFUNDS],
          total: 1,
          categories: [],
          suggested_categories: [],
        });
      }
      return answer(url);
    });
    render(<SkillsPage />, { wrapper });

    expect(await screen.findByText("1 skill")).toBeVisible();
    useOrgStore.setState({ activeOrgId: null });
  });

  it("still opens from a link that says ?view=, and leaves it for ?show=", async () => {
    window.history.replaceState({}, "", "/skills?view=review");
    get.mockImplementation(answer);
    render(<SkillsPage />, { wrapper });
    await userEvent.click(await screen.findByRole("button", { name: /^Filters/ }));

    expect(await screen.findByRole("combobox", { name: "Show" })).toHaveTextContent("To review");

    await userEvent.click(screen.getByRole("combobox", { name: "Show" }));
    await userEvent.click(screen.getByRole("option", { name: "Archived" }));

    await waitFor(() => expect(window.location.search).toBe("?show=archived"));
  });
});

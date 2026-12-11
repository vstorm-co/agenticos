import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { SkillSummary } from "@/types/providers";
import { SkillReview, SkillsReview, useSkillsReview, skillOf } from "./skills-review";

function Review({ search, onOpen }: { search: string; onOpen: (id: string) => void }) {
  return <SkillsReview review={useSkillsReview(search, true)} search={search} onOpen={onOpen} />;
}

/**
 * The skills To review view: the catalog's own cards, asked for by the ids the
 * suggestions name, since the skill list is paged by the server. A skill in use is
 * archived through its impact dialog, a fork is archived at once, and a skill
 * archived long is deleted by typing its name.
 */

vi.mock("@/components/agents/add-to-agent", () => ({
  AddToAgent: () => null,
}));

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } };
});
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => "org-1" }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function finding(overrides: Partial<HousekeepingFinding>): HousekeepingFinding {
  return {
    id: `f-${overrides.resource_id}`,
    resource_type: "skill",
    resource_id: "s1",
    resource_name: "refunds",
    rule: "skill_unused",
    reason_key: "not_loaded",
    params: { days: 61 },
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-01T00:00:00Z",
    snoozed_until: null,
    ...overrides,
  };
}

const UNUSED = finding({ resource_id: "s1", resource_name: "refunds" });
const FORK = finding({
  resource_type: "skill_fork",
  resource_id: "k1",
  resource_name: "formal",
  rule: "fork_unused",
  reason_key: "fork_unused",
  params: { days: 30, skill_id: "s2", skill_name: "tone" },
});
const OLD = finding({
  resource_id: "s3",
  resource_name: "legacy",
  rule: "archived_long",
  reason_key: "archived_long",
  params: { days: 200 },
});

function summary(id: string, name: string, archived = false): SkillSummary {
  return {
    id,
    name,
    description: `${name} described`,
    category: null,
    visibility: "org",
    file_count: 0,
    built_in: false,
    excerpt: "",
    archived_at: archived ? "2026-05-01T00:00:00Z" : null,
  };
}

const CATALOG = [summary("s1", "refunds"), summary("s2", "tone"), summary("s3", "legacy", true)];

let catalog: SkillSummary[];
let suggestions: HousekeepingFinding[] | Error;
let listFails: Error | null;

beforeEach(() => {
  vi.clearAllMocks();
  suggestions = [UNUSED, FORK, OLD];
  catalog = CATALOG;
  listFails = null;
  vi.mocked(apiClient.get).mockImplementation(async (path: string, options?: unknown) => {
    if (path.startsWith("/skills?")) {
      if (listFails) throw listFails;
      const params = new URLSearchParams(path.split("?")[1]);
      const ids = params.getAll("id");
      if (ids.length > 100) throw new Error("422: at most 100 ids");
      const archived = params.get("archived") === "true";
      const needle = (params.get("q") ?? "").toLowerCase();
      const items = catalog.filter(
        (skill) =>
          ids.includes(skill.id) &&
          (skill.archived_at !== null) === archived &&
          skill.name.includes(needle),
      );
      return { items, total: items.length, categories: [], suggested_categories: [] };
    }
    if (path === "/housekeeping/findings") {
      if (suggestions instanceof Error) throw suggestions;
      const type = (options as { params: { resource_type: string } }).params.resource_type;
      const items = suggestions.filter((each) => each.resource_type === type);
      return { items, total: items.length, as_of: null };
    }
    if (path.endsWith("/archive-impact")) {
      return { agents: [], hidden_agents: 0, sessions_cancelled: 0, checks_cancelled: 0 };
    }
    throw new Error(`unexpected GET ${path}`);
  });
  vi.mocked(apiClient.post).mockResolvedValue({});
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
});

async function row(name: string) {
  return (await screen.findByText(name)).closest("[data-slot=resource-card]") as HTMLElement;
}

async function review(name: string, action: string) {
  await userEvent.click(within(await row(name)).getByRole("button", { name: "Review" }));
  await userEvent.click(screen.getByRole("menuitem", { name: action }));
}

describe("the skills to review", () => {
  it("reads the cards of more suggestions than one request may name", async () => {
    const many = Array.from(
      { length: 150 },
      (_, index) => `skill-${String(index).padStart(3, "0")}`,
    );
    catalog = many.map((id) => summary(id, id));
    suggestions = many.map((id) => finding({ resource_id: id, resource_name: id }));
    render(<Review search="" onOpen={vi.fn()} />, { wrapper });

    expect(await screen.findByText("skill-149")).toBeVisible();
    expect(screen.getByText("skill-000")).toBeVisible();
    expect(document.querySelectorAll("[data-slot=resource-card]")).toHaveLength(150);
  });

  it("shows each skill's own card with why, a fork's on its skill, and opens one", async () => {
    const onOpen = vi.fn();
    render(<Review search="" onOpen={onOpen} />, { wrapper });

    expect(within(await row("refunds")).getByText("Not loaded in 61 days")).toBeVisible();
    expect(within(await row("tone")).getByText("Fork unused for 30 days")).toBeVisible();
    expect(within(await row("legacy")).getByText("Archived 200 days")).toBeVisible();
    expect(screen.getAllByRole("button", { name: "Review" })).toHaveLength(3);

    await userEvent.click(screen.getByRole("button", { name: /^tone/ }));
    expect(onOpen).toHaveBeenCalledWith("s2");
    expect(skillOf(FORK)).toBe("s2");
  });

  it("asks the catalog for the skills the suggestions name, narrowed by the search", async () => {
    const { rerender } = render(<Review search="ton" onOpen={vi.fn()} />, { wrapper });

    expect(await row("tone")).toBeVisible();
    expect(screen.queryByText("refunds")).toBeNull();
    expect(apiClient.get).toHaveBeenCalledWith(expect.stringMatching(/id=s1&id=s2/));

    rerender(<Review search="nothing like it" onOpen={vi.fn()} />);
    expect(await screen.findByText("No skill matches")).toBeVisible();
  });

  it("says when the cards could not be read", async () => {
    listFails = new Error("Skills unavailable");
    render(<Review search="" onOpen={vi.fn()} />, { wrapper });

    expect(await screen.findByText("Skills unavailable")).toBeVisible();
    listFails = null;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await row("refunds")).toBeVisible();
  });

  it("says when nothing waits", async () => {
    suggestions = [];
    render(<Review search="" onOpen={vi.fn()} />, { wrapper });

    expect(await screen.findByText("Nothing to review")).toBeVisible();
  });

  it("says when the suggestions could not be read, and reads them again", async () => {
    suggestions = new Error("Suggestions unavailable");
    render(<Review search="" onOpen={vi.fn()} />, { wrapper });

    expect(await screen.findByText("Suggestions unavailable")).toBeVisible();
    suggestions = [UNUSED];
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await row("refunds")).toBeVisible();
  });

  it("archives an unused skill through what archiving reaches", async () => {
    render(<Review search="" onOpen={vi.fn()} />, { wrapper });
    await review("refunds", "Archive");

    const dialog = await screen.findByRole("dialog", { name: "Archive refunds?" });
    await userEvent.click(await within(dialog).findByRole("button", { name: "Archive" }));

    expect(apiClient.post).toHaveBeenCalledWith("/skills/s1/archive");
    expect(apiClient.get).toHaveBeenCalledWith("/skills/s1/archive-impact");
  });

  it("archives a fork nobody reads", async () => {
    render(<Review search="" onOpen={vi.fn()} />, { wrapper });
    await review("tone", "Archive fork");

    expect(apiClient.post).toHaveBeenCalledWith("/skills/s2/forks/k1/archive");
    expect(screen.queryByRole("menuitem", { name: "Delete…" })).toBeNull();
  });

  it("deletes a skill archived long after a plain confirmation", async () => {
    render(<Review search="" onOpen={vi.fn()} />, { wrapper });
    await review("legacy", "Delete…");

    const dialog = await screen.findByRole("dialog", { name: "Delete legacy?" });
    expect(within(dialog).getByText(/versions and forks/)).toBeVisible();
    const confirm = within(dialog).getByRole("button", { name: "Delete" });
    expect(within(dialog).queryByRole("textbox")).toBeNull();
    await userEvent.click(confirm);

    expect(apiClient.delete).toHaveBeenCalledWith("/skills/s3");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("keeps the delete open and says why when it is refused", async () => {
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("Agents use this skill"));
    render(<Review search="" onOpen={vi.fn()} />, { wrapper });
    await review("legacy", "Delete…");

    const dialog = await screen.findByRole("dialog", { name: "Delete legacy?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    expect(toast.error).toHaveBeenCalledWith("Agents use this skill");
    expect(screen.getByRole("dialog", { name: "Delete legacy?" })).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("the skill page's Usage card", () => {
  function page(skillId: string) {
    const onArchive = vi.fn();
    const onDelete = vi.fn();
    render(<SkillReview skillId={skillId} onArchive={onArchive} onDelete={onDelete} />, {
      wrapper,
    });
    return { onArchive, onDelete };
  }

  async function choose(item: RegExp) {
    const card = await screen.findByRole("region", { name: "Usage" });
    await userEvent.click(within(card).getByRole("button", { name: "Review" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: item }));
  }

  it("archives the skill through the page's own dialog", async () => {
    const { onArchive, onDelete } = page("s1");
    await choose(/^Archive$/);
    expect(onArchive).toHaveBeenCalledOnce();
    expect(onDelete).not.toHaveBeenCalled();
  });

  it("deletes a skill archived long ago through the page's own dialog", async () => {
    const { onDelete } = page("s3");
    await choose(/^Delete/);
    expect(onDelete).toHaveBeenCalledOnce();
  });

  it("reviews a fork nobody reads on its skill's page, and archives the fork", async () => {
    page("s2");
    expect(await screen.findByText(/Fork unused for 30 days/)).toBeVisible();
    await choose(/^Archive fork$/);
    expect(apiClient.post).toHaveBeenCalledWith(expect.stringContaining("k1"));
  });

  it("prefers the skill's own suggestion to a fork's", async () => {
    suggestions = [FORK, finding({ resource_id: "s2", resource_name: "tone" })];
    const { onArchive } = page("s2");
    await choose(/^Archive$/);
    expect(onArchive).toHaveBeenCalledOnce();
    expect(screen.queryByText(/Fork unused/)).toBeNull();
  });

  it("offers no Review menu for a skill with nothing suggested", async () => {
    page("s9");
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/housekeeping/findings", expect.anything()),
    );
    expect(screen.queryByRole("button", { name: "Review" })).toBeNull();
  });
});

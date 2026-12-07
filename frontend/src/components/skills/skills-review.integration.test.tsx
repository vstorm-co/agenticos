import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { SkillsReview, skillOf } from "./skills-review";

/**
 * The skills To review view: built from the suggestions, since the skill list is
 * paged by the server. A skill in use is archived through its impact dialog, a
 * fork is archived at once, and a skill archived long is deleted by typing its name.
 */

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

let suggestions: HousekeepingFinding[] | Error;

beforeEach(() => {
  vi.clearAllMocks();
  suggestions = [UNUSED, FORK, OLD];
  vi.mocked(apiClient.get).mockImplementation(async (path: string, options?: unknown) => {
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
  return (await screen.findByRole("button", { name })).closest("li") as HTMLElement;
}

async function review(name: string, action: string) {
  await userEvent.click(within(await row(name)).getByRole("button", { name: "Review" }));
  await userEvent.click(screen.getByRole("menuitem", { name: action }));
}

describe("the skills to review", () => {
  it("lists each skill and fork with why, and opens the skill a row is about", async () => {
    const onOpen = vi.fn();
    render(<SkillsReview search="" onOpen={onOpen} />, { wrapper });

    expect(within(await row("refunds")).getByText("Not loaded in 61 days")).toBeVisible();
    expect(
      within(await row("formal (fork of tone)")).getByText("Fork unused for 30 days"),
    ).toBeVisible();
    expect(within(await row("legacy")).getByText("Archived 200 days")).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "formal (fork of tone)" }));
    expect(onOpen).toHaveBeenCalledWith("s2");
    expect(skillOf(UNUSED)).toBe("s1");
  });

  it("narrows to the search, by the skill's name or the fork's skill", async () => {
    const { rerender } = render(<SkillsReview search="TONE" onOpen={vi.fn()} />, { wrapper });

    expect(await screen.findByRole("button", { name: "formal (fork of tone)" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "refunds" })).toBeNull();

    rerender(<SkillsReview search="nothing like it" onOpen={vi.fn()} />);
    expect(await screen.findByText("No skill matches")).toBeVisible();
  });

  it("says when nothing waits", async () => {
    suggestions = [];
    render(<SkillsReview search="" onOpen={vi.fn()} />, { wrapper });

    expect(await screen.findByText("Nothing to review")).toBeVisible();
  });

  it("says when the suggestions could not be read, and reads them again", async () => {
    suggestions = new Error("Suggestions unavailable");
    render(<SkillsReview search="" onOpen={vi.fn()} />, { wrapper });

    expect(await screen.findByText("Suggestions unavailable")).toBeVisible();
    suggestions = [UNUSED];
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("button", { name: "refunds" })).toBeVisible();
  });

  it("archives an unused skill through what archiving reaches", async () => {
    render(<SkillsReview search="" onOpen={vi.fn()} />, { wrapper });
    await review("refunds", "Archive");

    const dialog = await screen.findByRole("dialog", { name: "Archive refunds?" });
    await userEvent.click(await within(dialog).findByRole("button", { name: "Archive" }));

    expect(apiClient.post).toHaveBeenCalledWith("/skills/s1/archive");
    expect(apiClient.get).toHaveBeenCalledWith("/skills/s1/archive-impact");
  });

  it("archives a fork nobody reads", async () => {
    render(<SkillsReview search="" onOpen={vi.fn()} />, { wrapper });
    await review("formal (fork of tone)", "Archive fork");

    expect(apiClient.post).toHaveBeenCalledWith("/skills/s2/forks/k1/archive");
    expect(screen.queryByRole("menuitem", { name: "Delete…" })).toBeNull();
  });

  it("deletes a skill archived long only once its name is typed", async () => {
    render(<SkillsReview search="" onOpen={vi.fn()} />, { wrapper });
    await review("legacy", "Delete…");

    const dialog = await screen.findByRole("dialog", { name: "Delete legacy?" });
    expect(within(dialog).getByText(/versions and forks/)).toBeVisible();
    const confirm = within(dialog).getByRole("button", { name: "Delete" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox"), "legacy");
    await userEvent.click(confirm);

    expect(apiClient.delete).toHaveBeenCalledWith("/skills/s3");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("keeps the delete open and says why when it is refused", async () => {
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("Agents use this skill"));
    render(<SkillsReview search="" onOpen={vi.fn()} />, { wrapper });
    await review("legacy", "Delete…");

    const dialog = await screen.findByRole("dialog", { name: "Delete legacy?" });
    await userEvent.type(within(dialog).getByRole("textbox"), "legacy");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    expect(toast.error).toHaveBeenCalledWith("Agents use this skill");
    expect(screen.getByRole("dialog", { name: "Delete legacy?" })).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

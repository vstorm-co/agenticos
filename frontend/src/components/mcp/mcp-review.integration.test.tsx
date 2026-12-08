import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { McpReview, serverKeyOf } from "./mcp-review";

/**
 * The MCP servers To review view: built from the suggestions, since the catalog
 * is paged by the server and an archived server has no catalog row. A server
 * nobody calls is archived through its impact dialog, and one archived long is
 * deleted by typing its name.
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } };
});
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }));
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
    resource_type: "mcp_connection",
    resource_id: "c1",
    resource_name: "Team wiki",
    rule: "mcp_unused",
    reason_key: "not_called",
    params: { days: 61, checks_per_day: 96, outage_alerts: 2, server_key: "notion" },
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-01T00:00:00Z",
    snoozed_until: null,
    ...overrides,
  };
}

const UNUSED = finding({ resource_id: "c1", resource_name: "Team wiki" });
const UNLISTED = finding({
  resource_id: "c2",
  resource_name: "Internal tools",
  params: { days: 70, checks_per_day: 0, outage_alerts: 0 },
});
const OLD = finding({
  resource_id: "c3",
  resource_name: "Old tracker",
  rule: "archived_long",
  reason_key: "archived_long",
  params: { days: 200, server_key: "linear" },
});

let suggestions: HousekeepingFinding[] | Error;

beforeEach(() => {
  vi.clearAllMocks();
  suggestions = [UNUSED, UNLISTED, OLD];
  vi.mocked(apiClient.get).mockImplementation(async (path: string, options?: unknown) => {
    if (path === "/housekeeping/findings") {
      if (suggestions instanceof Error) throw suggestions;
      const type = (options as { params: { resource_type: string } }).params.resource_type;
      const items = suggestions.filter((each) => each.resource_type === type);
      return { items, total: items.length, as_of: null };
    }
    if (path.endsWith("/archive-impact")) {
      return { agents: [], hidden_agents: 0, routines: 0, watches: 0, workflows: 0 };
    }
    throw new Error(`unexpected GET ${path}`);
  });
  vi.mocked(apiClient.post).mockResolvedValue({});
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
});

async function row(name: string) {
  return (await screen.findByText(name)).closest("li") as HTMLElement;
}

async function review(name: string, action: string) {
  await userEvent.click(within(await row(name)).getByRole("button", { name: "Review" }));
  await userEvent.click(screen.getByRole("menuitem", { name: action }));
}

describe("the MCP servers to review", () => {
  it("lists each server with why, and opens the one a row is about", async () => {
    const onOpen = vi.fn();
    render(<McpReview search="" onOpen={onOpen} />, { wrapper });

    expect(within(await row("Team wiki")).getByText("Not called in 61 days")).toBeVisible();
    expect(within(await row("Old tracker")).getByText("Archived 200 days")).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Team wiki" }));
    expect(onOpen).toHaveBeenCalledWith("notion");
  });

  it("opens a custom server by its connection, and nothing for one archived long", async () => {
    const onOpen = vi.fn();
    render(<McpReview search="" onOpen={onOpen} />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: "Internal tools" }));
    expect(onOpen).toHaveBeenCalledWith("c2");
    expect(screen.queryByRole("button", { name: "Old tracker" })).toBeNull();
    expect(serverKeyOf(UNLISTED)).toBe("c2");
    expect(serverKeyOf(OLD)).toBeNull();
  });

  it("explains what archiving stops", async () => {
    render(<McpReview search="" onOpen={vi.fn()} />, { wrapper });
    await userEvent.click(within(await row("Team wiki")).getByRole("button", { name: "Review" }));

    expect(
      screen.getByText(
        /stops its health check, which runs up to 96 times a day; it raised 2 outage alerts/,
      ),
    ).toBeVisible();
  });

  it("says a switched-off server is not checked", async () => {
    render(<McpReview search="" onOpen={vi.fn()} />, { wrapper });
    await userEvent.click(
      within(await row("Internal tools")).getByRole("button", { name: "Review" }),
    );

    expect(screen.getByText(/It is switched off\./)).toBeVisible();
  });

  it("narrows to the search by the server's name", async () => {
    const { rerender } = render(<McpReview search="WIKI" onOpen={vi.fn()} />, { wrapper });

    expect(await screen.findByRole("button", { name: "Team wiki" })).toBeVisible();
    expect(screen.queryByText("Old tracker")).toBeNull();

    rerender(<McpReview search="nothing like it" onOpen={vi.fn()} />);
    expect(await screen.findByText("No servers found")).toBeVisible();
  });

  it("says when nothing waits", async () => {
    suggestions = [];
    render(<McpReview search="" onOpen={vi.fn()} />, { wrapper });

    expect(await screen.findByText("Nothing to review")).toBeVisible();
  });

  it("says when the suggestions could not be read, and reads them again", async () => {
    suggestions = new Error("Suggestions unavailable");
    render(<McpReview search="" onOpen={vi.fn()} />, { wrapper });

    expect(await screen.findByText("Suggestions unavailable")).toBeVisible();
    suggestions = [UNUSED];
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("button", { name: "Team wiki" })).toBeVisible();
  });

  it("archives a server nobody calls through what archiving reaches", async () => {
    render(<McpReview search="" onOpen={vi.fn()} />, { wrapper });
    await review("Team wiki", "Archive");

    const dialog = await screen.findByRole("dialog", { name: "Archive Team wiki?" });
    await userEvent.click(await within(dialog).findByRole("button", { name: "Archive" }));

    expect(apiClient.get).toHaveBeenCalledWith("/mcp-connections/c1/archive-impact");
    expect(apiClient.post).toHaveBeenCalledWith("/mcp-connections/c1/archive");
  });

  it("closes the archive dialog without archiving", async () => {
    render(<McpReview search="" onOpen={vi.fn()} />, { wrapper });
    await review("Team wiki", "Archive");

    const dialog = await screen.findByRole("dialog", { name: "Archive Team wiki?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("deletes a server archived long only once its name is typed", async () => {
    render(<McpReview search="" onOpen={vi.fn()} />, { wrapper });
    await review("Old tracker", "Delete…");

    const dialog = await screen.findByRole("dialog", { name: "Delete Old tracker?" });
    expect(within(dialog).getByText(/credential and tool selection/)).toBeVisible();
    const confirm = within(dialog).getByRole("button", { name: "Delete" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox"), "Old tracker");
    await userEvent.click(confirm);

    expect(apiClient.delete).toHaveBeenCalledWith("/mcp-connections/c3");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("keeps the delete open and says why when it is refused", async () => {
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("An agent binds this server"));
    render(<McpReview search="" onOpen={vi.fn()} />, { wrapper });
    await review("Old tracker", "Delete…");

    const dialog = await screen.findByRole("dialog", { name: "Delete Old tracker?" });
    await userEvent.type(within(dialog).getByRole("textbox"), "Old tracker");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    expect(toast.error).toHaveBeenCalledWith("An agent binds this server");
    expect(screen.getByRole("dialog", { name: "Delete Old tracker?" })).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("one's own connections to review", () => {
  const OWN = finding({
    resource_id: "p1",
    resource_name: "My notes",
    rule: "mcp_personal_unused",
    reason_key: "personal_not_called",
    params: { days: 75, last_called_at: null, server_key: "notion" },
    personal: true,
  });
  const OWN_ARCHIVED = finding({
    resource_id: "p2",
    resource_name: "Old mail",
    rule: "archived_long",
    reason_key: "archived_long",
    params: { days: 200, server_key: "gmail" },
    personal: true,
  });

  beforeEach(() => {
    suggestions = [UNUSED, OWN, OWN_ARCHIVED];
  });

  it("marks them as the reader's own and says why", async () => {
    render(<McpReview search="" onOpen={vi.fn()} />, { wrapper });

    const own = await row("My notes");
    expect(within(own).getByText("Yours")).toBeVisible();
    expect(within(own).getByText("Not called by you in 75 days")).toBeVisible();
    expect(within(await row("Team wiki")).queryByText("Yours")).toBeNull();
    await userEvent.click(within(own).getByRole("button", { name: "Review" }));
    expect(screen.getByText(/You have not called its tools for 75 days/)).toBeVisible();
  });

  it("archives one through the reader's own connections", async () => {
    render(<McpReview search="" onOpen={vi.fn()} />, { wrapper });
    await review("My notes", "Archive");

    const dialog = await screen.findByRole("dialog", { name: "Archive My notes?" });
    await userEvent.click(await within(dialog).findByRole("button", { name: "Archive" }));

    expect(apiClient.get).toHaveBeenCalledWith("/me/mcp-connections/p1/archive-impact");
    expect(apiClient.post).toHaveBeenCalledWith("/me/mcp-connections/p1/archive");
  });

  it("deletes one archived long through the reader's own connections", async () => {
    render(<McpReview search="" onOpen={vi.fn()} />, { wrapper });
    await review("Old mail", "Delete…");

    const dialog = await screen.findByRole("dialog", { name: "Delete Old mail?" });
    expect(within(dialog).getByText(/No routine or watch of yours uses it/)).toBeVisible();
    await userEvent.type(within(dialog).getByRole("textbox"), "Old mail");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    expect(apiClient.delete).toHaveBeenCalledWith("/me/mcp-connections/p2");
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { NextIntlClientProvider } from "next-intl";
import en from "../../../../../messages/en.json";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import WorkflowsPage from "./page";
import { apiClient } from "@/lib/api-client";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { WorkflowRead } from "@/lib/workflows/types";

/**
 * Housekeeping on the workflows list: the banner, the To review filter, and what
 * each suggestion offers - Archive for a workflow nothing starts, Delete behind
 * its typed name for a draft nobody published or one archived for long.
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
const search = vi.hoisted(() => ({ params: new URLSearchParams() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/workflows",
  useSearchParams: () => search.params,
}));
const layout = vi.hoisted(() => ({ phone: false }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => layout.phone }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true, isLoading: false }),
}));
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

function workflow(name: string, status: WorkflowRead["status"]): WorkflowRead {
  return {
    id: `${name}-id`,
    slug: name.toLowerCase(),
    name,
    description: null,
    status,
    visibility: "org",
    owner_user_id: "me",
    current_version_id: status === "draft" ? null : "v1",
    live_trigger: null,
    tags: [],
    trigger_active: null,
    draft_revision: 0,
    entry_node: null,
    step_count: 0,
    last_run: null,
    created_at: "2026-07-01T00:00:00Z",
    updated_at: "2026-07-01T00:00:00Z",
  };
}

function finding(target: WorkflowRead, reason: string, days = 61): HousekeepingFinding {
  return {
    id: `f-${target.id}`,
    resource_type: "workflow",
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

const IDLE = workflow("Idle", "published");
const SKETCH = workflow("Sketch", "draft");
const OLD = workflow("Old", "archived");
const SHELVED = workflow("Shelved", "archived");
const LIVE = workflow("Busy", "published");
const WORKFLOWS = [IDLE, SKETCH, OLD, SHELVED, LIVE];
const FINDINGS = [
  finding(IDLE, "no_run"),
  finding(SKETCH, "never_published"),
  finding(OLD, "archived_long", 200),
  // Archived since the nightly pass: the suggestion to archive it no longer applies.
  finding(SHELVED, "no_run"),
];

function serve(findings: Promise<unknown> | (() => Promise<unknown>)) {
  vi.mocked(apiClient.get).mockImplementation((path: string) => {
    if (path === "/workflows")
      return Promise.resolve({ items: WORKFLOWS, total: WORKFLOWS.length });
    if (path === "/housekeeping/summary") {
      return Promise.resolve({
        as_of: "2026-12-01T00:00:00Z",
        money_visible: true,
        items: [
          {
            resource_type: "workflow",
            count: 3,
            oldest_since: "2026-11-01T00:00:00Z",
            newest_since: "2026-11-01T00:00:00Z",
            estimated_monthly_usd: null,
          },
        ],
      });
    }
    if (path === "/housekeeping/findings") {
      return typeof findings === "function" ? findings() : findings;
    }
    return Promise.resolve({ items: [], total: 0 });
  });
}

beforeEach(() => {
  search.params = new URLSearchParams();
  layout.phone = false;
  window.history.replaceState({}, "", "/workflows");
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.post)
    .mockReset()
    .mockResolvedValue({ ...IDLE, status: "archived" });
  vi.mocked(apiClient.delete).mockReset().mockResolvedValue(undefined);
  serve(Promise.resolve({ items: FINDINGS, total: FINDINGS.length }));
});

afterEach(() => {
  window.localStorage.clear();
});

async function card(name: string) {
  return (await screen.findByRole("link", { name: `Open ${name}`, hidden: true })).parentElement!;
}

async function openReview(name: string) {
  await userEvent.click(await within(await card(name)).findByRole("button", { name: "Review" }));
}

async function showFilters() {
  const toggle = screen.queryByRole("button", { name: /^Filters/ });
  if (toggle?.getAttribute("aria-expanded") === "false") await userEvent.click(toggle);
}

describe("housekeeping on the workflows list", () => {
  it("counts the workflows to review and narrows the list to them", async () => {
    render(<WorkflowsPage />, { wrapper });

    const banner = await screen.findByText(/3 workflows to review since Nov 1, 2026/);
    await within(await card("Idle")).findByText("No run in 61 days");
    await userEvent.click(
      within(banner.closest("[role=status]") as HTMLElement).getByRole("button", {
        name: "Review",
      }),
    );

    await showFilters();
    expect(screen.getByRole("combobox", { name: "Filter by status" })).toHaveTextContent(
      "To review",
    );
    await waitFor(() => expect(screen.queryByText("Busy")).toBeNull());
    expect(screen.queryByText("Shelved")).toBeNull();
    for (const name of ["Idle", "Sketch", "Old"]) {
      expect(screen.getByText(name)).toBeInTheDocument();
    }
  });

  it("is picked in the Filters sheet on a phone, whose button counts it", async () => {
    layout.phone = true;
    render(<WorkflowsPage />, { wrapper });
    await card("Busy");
    expect(screen.queryByRole("combobox", { name: "Filter by status" })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Filters" }));
    const sheet = await screen.findByRole("dialog", { name: "Filters" });
    await userEvent.click(within(sheet).getByRole("combobox", { name: "Filter by status" }));
    await userEvent.click(screen.getByRole("option", { name: "To review (3)" }));
    await userEvent.click(within(sheet).getByRole("button", { name: "Done" }));

    expect(await screen.findByRole("button", { name: "Filters 1" })).toHaveAttribute(
      "data-filters-active",
    );
    await waitFor(() => expect(screen.queryByText("Busy")).toBeNull());
  });

  it("leaves the review list for a status chosen in the filter", async () => {
    search.params = new URLSearchParams("show=review");
    render(<WorkflowsPage />, { wrapper });
    await within(await card("Idle")).findByText("No run in 61 days");

    await showFilters();
    await userEvent.click(screen.getByRole("combobox", { name: "Filter by status" }));
    await userEvent.click(screen.getByRole("option", { name: "Live" }));

    expect(await screen.findByText("Busy")).toBeInTheDocument();
    expect(screen.queryByText("Sketch")).toBeNull();
  });

  it("says there is nothing to review once nothing waits, and clears back to every workflow", async () => {
    search.params = new URLSearchParams("show=review");
    serve(Promise.resolve({ items: [], total: 0 }));
    render(<WorkflowsPage />, { wrapper });

    expect(await screen.findByText("Nothing to review")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));

    expect(await screen.findByText("Busy")).toBeInTheDocument();
  });

  it("reads the suggestions again when their failed read is retried", async () => {
    search.params = new URLSearchParams("show=review");
    let failing = true;
    serve(() =>
      failing
        ? Promise.reject(new Error("Suggestions unavailable"))
        : Promise.resolve({ items: FINDINGS, total: FINDINGS.length }),
    );
    render(<WorkflowsPage />, { wrapper });

    expect(await screen.findByText("Suggestions unavailable")).toBeVisible();
    failing = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("Old")).toBeInTheDocument();
    expect(screen.queryByText("Busy")).toBeNull();
  });

  it("archives a workflow nothing starts", async () => {
    render(<WorkflowsPage />, { wrapper });
    await within(await card("Idle")).findByText("No run in 61 days");

    await openReview("Idle");
    expect(screen.queryByRole("menuitem", { name: "Delete…" })).toBeNull();
    await userEvent.click(screen.getByRole("menuitem", { name: "Archive" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith("/workflows/Idle-id/archive"));
  });

  it("deletes a draft nobody published after a plain confirmation", async () => {
    render(<WorkflowsPage />, { wrapper });
    await within(await card("Sketch")).findByText("Never published");

    await openReview("Sketch");
    expect(screen.queryByRole("menuitem", { name: "Archive" })).toBeNull();
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete Sketch?" });
    expect(dialog).toHaveTextContent(/audit entries stay/);
    const confirm = within(dialog).getByRole("button", { name: "Delete" });
    expect(within(dialog).queryByRole("textbox")).toBeNull();
    await userEvent.click(confirm);

    await waitFor(() => expect(apiClient.delete).toHaveBeenCalledWith("/workflows/Sketch-id"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("deletes a workflow archived long ago, and Cancel leaves it", async () => {
    render(<WorkflowsPage />, { wrapper });
    await within(await card("Old")).findByText("Archived 200 days");

    await openReview("Old");
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    await userEvent.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(apiClient.delete).not.toHaveBeenCalled();

    await openReview("Old");
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(apiClient.delete).toHaveBeenCalledWith("/workflows/Old-id"));
  });

  it("drops a suggestion to archive once the workflow is archived", async () => {
    render(<WorkflowsPage />, { wrapper });
    await within(await card("Idle")).findByText("No run in 61 days");

    expect(within(await card("Shelved")).queryByRole("button", { name: "Review" })).toBeNull();
    expect(within(await card("Busy")).queryByRole("button", { name: "Review" })).toBeNull();
  });
});

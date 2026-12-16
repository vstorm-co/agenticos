import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { KBReview } from "@/components/kb/kb-review";
import { apiClient } from "@/lib/api-client";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { SyncSourceRead } from "@/lib/rag-api";
import type { KnowledgeBase } from "@/types";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => "org-1" }));
vi.mock("@/stores", () => ({
  useAuthStore: (select: (state: { user: { id: string } }) => unknown) =>
    select({ user: { id: "me" } }),
}));
vi.mock("@/hooks/use-members", () => ({ useMembers: () => ({ members: [] }) }));

const FINDINGS = "/housekeeping/findings?knowledge_base";
const USAGE = "/housekeeping/resources/knowledge_base/kb1/usage";
const PLANNED = "/housekeeping/planned-actions?knowledge_base";

const KB = {
  id: "kb1",
  name: "Support wiki",
  is_default: false,
  archived_at: null,
} as KnowledgeBase;

function source(overrides: Partial<SyncSourceRead> = {}): SyncSourceRead {
  return {
    id: "s1",
    organization_id: "org-1",
    name: "Drive",
    connector_type: "google_drive",
    collection_name: null,
    knowledge_base_id: "kb1",
    config: {},
    secret_id: null,
    organizational_unit: null,
    sync_mode: "incremental",
    schedule_minutes: 60,
    is_active: true,
    last_sync_at: null,
    last_sync_status: null,
    last_error: null,
    created_at: null,
    ...overrides,
  };
}

function finding(overrides: Partial<HousekeepingFinding> = {}): HousekeepingFinding {
  return {
    id: "f1",
    resource_type: "knowledge_base",
    resource_id: "kb1",
    resource_name: "Support wiki",
    rule: "kb_sync_cadence",
    reason_key: "synced_more_than_searched",
    params: { source_id: "s1", proposed_schedule_minutes: 1440, syncs: 720, search_days: 9 },
    estimated_monthly_usd: null,
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-12T00:00:00Z",
    snoozed_until: null,
    ...overrides,
  };
}

const routes: Record<string, unknown> = {};

beforeEach(() => {
  vi.clearAllMocks();
  for (const key of Object.keys(routes)) delete routes[key];
  routes[USAGE] = null;
  routes[PLANNED] = { items: [] };
  vi.mocked(apiClient.get).mockImplementation(async (path: string, options?: unknown) => {
    const type = (options as { params?: { resource_type?: string } } | undefined)?.params
      ?.resource_type;
    const key = type ? `${path}?${type}` : path;
    if (!(key in routes)) throw new Error(`unexpected GET ${key}`);
    return routes[key];
  });
});

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function review({
  found = [finding()],
  kb = KB,
  sources = [source()],
}: {
  found?: HousekeepingFinding[];
  kb?: KnowledgeBase;
  sources?: SyncSourceRead[];
} = {}) {
  routes[FINDINGS] = { items: found, total: found.length, as_of: null };
  const props = {
    onArchive: vi.fn(),
    onDelete: vi.fn(),
    onUpdateSource: vi.fn().mockResolvedValue({}),
  };
  render(<KBReview kb={kb} sources={sources} {...props} />, { wrapper });
  return props;
}

async function openMenu() {
  await userEvent.click(await screen.findByRole("button", { name: "Review" }));
}

describe("the knowledge base review", () => {
  it("says when housekeeping will pause the base, and pauses it now on request", async () => {
    routes[PLANNED] = {
      items: [
        {
          id: "p1",
          resource_type: "knowledge_base",
          resource_id: "kb1",
          warned_at: "2026-12-01T00:00:00Z",
          due_at: "2026-12-08T12:00:00Z",
          done_at: null,
          source_ids: [],
        },
      ],
    };
    const { onUpdateSource } = review({
      found: [finding({ reason_key: "not_searched", params: { days: 75 } })],
    });

    expect(await screen.findByText("Syncs pause Dec 8")).toBeVisible();
    await openMenu();
    expect(
      await screen.findByText(
        "Housekeeping will pause this base's scheduled syncs on Dec 8, 2026. Keep it to stop this; Remind me later doesn't.",
      ),
    ).toBeVisible();
    await userEvent.click(screen.getByRole("menuitem", { name: "Pause scheduled syncs" }));
    await userEvent.click(screen.getByRole("button", { name: "Pause syncs" }));
    await waitFor(() => expect(onUpdateSource).toHaveBeenCalledWith("s1", { is_active: false }));
  });

  it("offers pausing the syncs when the suggestion shown has no pause of its own", async () => {
    routes[PLANNED] = {
      items: [
        {
          id: "p1",
          resource_type: "knowledge_base",
          resource_id: "kb1",
          warned_at: "2026-12-01T00:00:00Z",
          due_at: "2026-12-08T12:00:00Z",
          done_at: null,
          source_ids: [],
        },
      ],
    };
    review();
    await openMenu();

    expect(await screen.findByRole("menuitem", { name: "Change schedule" })).toBeVisible();
    expect(screen.getByRole("menuitem", { name: "Pause scheduled syncs" })).toBeVisible();
  });

  it("opens a planned pause with no suggestion to review from its badge", async () => {
    routes[PLANNED] = {
      items: [
        {
          id: "p1",
          resource_type: "knowledge_base",
          resource_id: "kb1",
          warned_at: "2026-12-01T00:00:00Z",
          due_at: "2026-12-08T12:00:00Z",
          done_at: null,
          source_ids: [],
        },
      ],
    };
    const { onUpdateSource } = review({ found: [] });

    await userEvent.click(await screen.findByRole("button", { name: "Syncs pause Dec 8" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Pause now" }));
    await userEvent.click(screen.getByRole("button", { name: "Pause syncs" }));

    await waitFor(() => expect(onUpdateSource).toHaveBeenCalledWith("s1", { is_active: false }));
  });

  it("shows no suggestion when there is none about this base", async () => {
    review({ found: [finding({ resource_id: "other" })] });

    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: "Review" })).toBeNull();
  });

  it("changes the proposed source's schedule once confirmed", async () => {
    const { onUpdateSource } = review();
    await openMenu();
    await userEvent.click(screen.getByRole("menuitem", { name: "Change schedule" }));

    expect(screen.getByText("Change how often Drive syncs?")).toBeVisible();
    expect(
      screen.getByText(
        "The source syncs every hour now and will sync daily. What the knowledge base already holds does not change.",
      ),
    ).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Change schedule" }));

    await waitFor(() =>
      expect(onUpdateSource).toHaveBeenCalledWith("s1", { schedule_minutes: 1440 }),
    );
    await waitFor(() => expect(screen.queryByText("Change how often Drive syncs?")).toBeNull());
  });

  it("keeps the dialog open and says so when the change is refused, and closes on cancel", async () => {
    const { onUpdateSource } = review();
    onUpdateSource.mockRejectedValueOnce(new Error("nope"));
    await openMenu();
    await userEvent.click(screen.getByRole("menuitem", { name: "Change schedule" }));
    await userEvent.click(screen.getByRole("button", { name: "Change schedule" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.getByText("Change how often Drive syncs?")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByText("Change how often Drive syncs?")).toBeNull());
  });

  it("offers no schedule change for a source that is paused or not this base's", async () => {
    review({ sources: [source({ is_active: false })] });
    await openMenu();

    expect(screen.queryByRole("menuitem", { name: "Change schedule" })).toBeNull();
  });

  it("pauses every scheduled source of an unsearched base, or archives it", async () => {
    const { onUpdateSource, onArchive } = review({
      found: [
        finding({ reason_key: "not_searched", rule: "knowledge_unsearched", params: { days: 75 } }),
      ],
      sources: [
        source(),
        source({ id: "s2", schedule_minutes: 1440 }),
        source({ id: "s3", schedule_minutes: null }),
      ],
    });
    await openMenu();
    await userEvent.click(screen.getByRole("menuitem", { name: "Pause scheduled syncs" }));

    expect(screen.getByText("Pause the scheduled syncs of Support wiki?")).toBeVisible();
    expect(screen.getByText(/^Its 2 scheduled sources stop syncing/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Pause syncs" }));
    await waitFor(() => expect(onUpdateSource).toHaveBeenCalledTimes(2));
    expect(onUpdateSource).toHaveBeenNthCalledWith(1, "s1", { is_active: false });
    expect(onUpdateSource).toHaveBeenNthCalledWith(2, "s2", { is_active: false });

    await openMenu();
    await userEvent.click(screen.getByRole("menuitem", { name: "Archive" }));
    expect(onArchive).toHaveBeenCalledOnce();
  });

  it("closes the pause dialog on cancel without pausing anything", async () => {
    const { onUpdateSource } = review({
      found: [finding({ reason_key: "not_searched", params: { days: 75 } })],
    });
    await openMenu();
    await userEvent.click(screen.getByRole("menuitem", { name: "Pause scheduled syncs" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    await waitFor(() =>
      expect(screen.queryByText("Pause the scheduled syncs of Support wiki?")).toBeNull(),
    );
    expect(onUpdateSource).not.toHaveBeenCalled();
  });

  it("neither pauses nor archives the default base when nothing syncs on a schedule", async () => {
    review({
      found: [finding({ reason_key: "not_searched", params: { days: 75 } })],
      kb: { ...KB, is_default: true },
      sources: [],
    });
    await openMenu();

    expect(screen.queryByRole("menuitem", { name: "Pause scheduled syncs" })).toBeNull();
    expect(screen.queryByRole("menuitem", { name: "Archive" })).toBeNull();
  });

  it("offers deleting a base archived long ago", async () => {
    const { onDelete } = review({
      found: [
        finding({ reason_key: "archived_long", rule: "archived_long", params: { days: 200 } }),
      ],
      kb: { ...KB, archived_at: "2026-05-01T00:00:00Z" },
    });
    await openMenu();
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));

    expect(onDelete).toHaveBeenCalledOnce();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { toast } from "sonner";

import { apiClient } from "@/lib/api-client";
import type {
  HousekeepingFinding,
  HousekeepingSummary,
  HousekeepingSummaryItem,
} from "@/lib/housekeeping-api";
import { HousekeepingWidget } from "./housekeeping";

const state = vi.hoisted(() => ({
  summary: { data: undefined, isLoading: false, error: null, refetch: vi.fn() } as {
    data: HousekeepingSummary | undefined;
    isLoading: boolean;
    error: Error | null;
    refetch: () => void;
  },
  findings: [] as HousekeepingFinding[],
  findingsError: null as Error | null,
  refetchFindings: vi.fn(),
  types: [] as unknown[],
}));
vi.mock("@/hooks/use-housekeeping-findings", () => ({
  useHousekeepingSummary: () => state.summary,
  useHousekeepingFindings: (types: unknown) => {
    state.types = types as unknown[];
    return {
      findings: state.findings,
      error: state.findingsError,
      refetch: state.refetchFindings,
    };
  },
  useHousekeepingDecisions: () => ({ snooze: { mutateAsync: vi.fn() } }),
}));
vi.mock("@/hooks/use-console-experience", () => ({
  useConsoleExperience: () => ({
    data: { presentation: { preferences: { housekeeping_hint_seen: true } } },
    save: { mutate: vi.fn() },
  }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/api-client", () => ({
  apiClient: {
    get: vi.fn(async () => ({ items: [], total: 0 })),
    post: vi.fn(async () => ({ id: "x", name: "x", is_active: false })),
    patch: vi.fn(async () => ({ id: "x", name: "x", is_active: false })),
  },
}));
const dialog = vi.hoisted(() => (kind: string) => {
  function ArchiveDialog({
    onOpenChange,
    ...props
  }: { onOpenChange: (open: boolean) => void } & object) {
    const target = Object.values(props).find(
      (value): value is { name: string } => typeof value === "object" && value !== null,
    );
    return (
      <div role="dialog" aria-label={`archive ${kind} ${target?.name ?? ""}`}>
        <span>{"scope" in props ? String(props.scope) : ""}</span>
        <button type="button" onClick={() => onOpenChange(false)}>
          close
        </button>
      </div>
    );
  }
  return ArchiveDialog;
});
vi.mock("@/components/kb/archive-kb-dialog", () => ({ ArchiveKBDialog: dialog("base") }));
vi.mock("@/components/skills/archive-skill-dialog", () => ({
  ArchiveSkillDialog: dialog("skill"),
}));
vi.mock("@/components/mcp/archive-mcp-connection-dialog", () => ({
  ArchiveMcpConnectionDialog: dialog("server"),
}));
vi.mock("@/components/agents/archive-agent-dialog", () => ({
  ArchiveAgentDialog: ({ agent, onClose }: { agent: { name: string }; onClose: () => void }) => (
    <div role="dialog" aria-label={`archive ${agent.name}`}>
      <button type="button" onClick={onClose}>
        close
      </button>
    </div>
  ),
}));

function item(overrides: Partial<HousekeepingSummaryItem> = {}): HousekeepingSummaryItem {
  return {
    resource_type: "routine",
    count: 3,
    oldest_since: "2026-11-01T00:00:00Z",
    newest_since: "2026-11-20T00:00:00Z",
    estimated_monthly_usd: "30",
    ...overrides,
  };
}

function finding(overrides: Partial<HousekeepingFinding> = {}): HousekeepingFinding {
  return {
    id: `f-${Math.random()}`,
    resource_type: "routine",
    resource_id: "r1",
    resource_name: "Daily digest",
    rule: "routine_unread",
    reason_key: "output_unread",
    params: { days: 31 },
    estimated_monthly_usd: "10",
    personal: false,
    evidence_as_of: "2026-12-01T00:00:00Z",
    first_seen_at: "2026-11-10T00:00:00Z",
    snoozed_until: null,
    ...overrides,
  };
}

function summarize(items: HousekeepingSummaryItem[], moneyVisible = true) {
  state.summary = {
    data: { items, as_of: "2026-12-01T00:00:00Z", money_visible: moneyVisible },
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  };
}

function show() {
  return render(
    <QueryClientProvider client={queryClient}>
      <NextIntlClientProvider locale="en" messages={messages}>
        <HousekeepingWidget
          title="Housekeeping"
          hint=""
          period={{ preset: "30d", from: "", to: "" }}
        />
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

function rows() {
  return within(screen.getAllByRole("list")[1]!).getAllByRole("listitem");
}

let queryClient: QueryClient;
const refreshedSuggestions = () =>
  expect(vi.mocked(queryClient.invalidateQueries)).toHaveBeenCalledWith({
    queryKey: ["housekeeping"],
  });

beforeEach(() => {
  queryClient = new QueryClient();
  vi.spyOn(queryClient, "invalidateQueries");
  vi.mocked(apiClient.post).mockClear();
  vi.mocked(apiClient.patch).mockClear();
  state.findings = [];
  state.findingsError = null;
  state.refetchFindings.mockReset();
  summarize([]);
});

describe("the housekeeping card", () => {
  it("takes no space while it loads or with nothing to review, and says so in a preview", () => {
    state.summary = { data: undefined, isLoading: true, error: null, refetch: vi.fn() };
    const { container, unmount } = show();
    expect(container.querySelector("[data-widget-empty]")).not.toBeNull();
    unmount();

    summarize([]);
    const empty = show();
    expect(empty.container.querySelector("[data-widget-empty]")).not.toBeNull();
    expect(screen.getByText("Nothing to review.")).toBeInTheDocument();
  });

  it("shows a failed read rather than hiding, and retries it", async () => {
    const refetch = vi.fn();
    state.summary = { data: undefined, isLoading: false, error: new Error("502"), refetch };
    const { container } = show();

    expect(container.querySelector("[data-widget-empty]")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("keeps a failed refetch visible after a read that found nothing", () => {
    state.summary = {
      data: { items: [], as_of: "2026-12-01T00:00:00Z", money_visible: true },
      isLoading: false,
      error: new Error("502"),
      refetch: vi.fn(),
    };
    const { container } = show();

    expect(container.querySelector("[data-widget-empty]")).toBeNull();
    expect(screen.getByRole("button", { name: /retry/i })).toBeVisible();
  });

  it("counts what waits, what it saves and each type, linking each to its review", () => {
    summarize([
      item(),
      item({ resource_type: "agent", count: 2, estimated_monthly_usd: "16" }),
      item({ resource_type: "watch", count: 1, estimated_monthly_usd: null }),
      item({ resource_type: "knowledge_base", count: 2, estimated_monthly_usd: null }),
      item({ resource_type: "workflow", count: 1, estimated_monthly_usd: null }),
      item({ resource_type: "skill", count: 1, estimated_monthly_usd: null }),
      item({ resource_type: "skill_fork", count: 1, estimated_monthly_usd: null }),
      item({ resource_type: "mcp_connection", count: 2, estimated_monthly_usd: null }),
      item({ resource_type: "channel_bot", count: 1, estimated_monthly_usd: null }),
      item({ resource_type: "api_key", count: 1, estimated_monthly_usd: null }),
      item({ resource_type: "secret", count: 2, estimated_monthly_usd: null }),
      item({ resource_type: "eval_suite", count: 1, estimated_monthly_usd: null }),
    ]);
    const { container } = show();

    expect(container.querySelector("[data-widget-empty]")).toBeNull();
    expect(screen.getByText(/18 things to review/)).toBeVisible();
    expect(screen.getByText(/about \$46\.00 a month/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Routines 3" })).toHaveAttribute(
      "href",
      "/routines?show=review",
    );
    expect(screen.getByRole("link", { name: "Watches 1" })).toHaveAttribute(
      "href",
      "/routines?show=review",
    );
    expect(screen.getByRole("link", { name: "Knowledge bases 2" })).toHaveAttribute(
      "href",
      "/rag?show=review",
    );
    expect(screen.getByRole("link", { name: "Agents 2" })).toHaveAttribute(
      "href",
      "/agents?show=review",
    );
    for (const name of ["Skills 1", "Skill forks 1"]) {
      expect(screen.getByRole("link", { name })).toHaveAttribute("href", "/skills?show=review");
    }
    expect(screen.getByRole("link", { name: "MCP servers 2" })).toHaveAttribute(
      "href",
      "/mcp-servers?show=review",
    );
    expect(screen.getByRole("link", { name: "Channel bots 1" })).toHaveAttribute(
      "href",
      "/channels?show=review",
    );
    expect(screen.getByRole("link", { name: "API keys 1" })).toHaveAttribute(
      "href",
      "/settings/api-keys?show=review",
    );
    expect(screen.getByRole("link", { name: "Vault keys 2" })).toHaveAttribute(
      "href",
      "/vault?show=review",
    );
    expect(screen.getByRole("link", { name: "Eval suites 1" })).toHaveAttribute(
      "href",
      "/evals?show=review",
    );
    expect(screen.getByRole("link", { name: "Workflows 1" })).toHaveAttribute(
      "href",
      "/workflows?show=review",
    );
    expect(state.types).toEqual([
      "agent",
      "workflow",
      "routine",
      "watch",
      "knowledge_base",
      "skill",
      "skill_fork",
      "mcp_connection",
      "channel_bot",
      "api_key",
      "secret",
      "eval_suite",
      "model_profile",
    ]);
  });

  it("leaves the amount out for somebody who may not see spending", () => {
    summarize([item({ estimated_monthly_usd: null })], false);
    show();

    expect(screen.getByText(/3 things to review/)).toBeVisible();
    expect(screen.queryByText(/a month/)).toBeNull();
  });

  it("leaves the amount out when no suggestion carries one", () => {
    summarize([item({ estimated_monthly_usd: null })]);
    show();

    expect(screen.queryByText(/a month/)).toBeNull();
  });

  it("lists one suggestion per resource, the largest saving first, three at most", () => {
    summarize([item({ count: 5 })]);
    state.findings = [
      finding({ resource_id: "a", resource_name: "Cheap", estimated_monthly_usd: "2" }),
      finding({ resource_id: "b", resource_name: "Dear", estimated_monthly_usd: "40" }),
      finding({
        resource_id: "b",
        resource_name: "Dear",
        reason_key: "same_answer",
        estimated_monthly_usd: "5",
      }),
      finding({ resource_id: "c", resource_name: "Middle", estimated_monthly_usd: "12" }),
      finding({ resource_id: "d", resource_name: "Least", estimated_monthly_usd: null }),
    ];
    show();

    expect(rows().map((row) => within(row).getByRole("link").textContent)).toEqual([
      "Dear",
      "Middle",
      "Cheap",
    ]);
    expect(screen.getAllByText("Nobody reads the output")).toHaveLength(3);
  });

  it("orders by age where amounts are hidden or equal", () => {
    summarize([item({ estimated_monthly_usd: null })], false);
    state.findings = [
      finding({
        resource_id: "n",
        resource_name: "Newer",
        estimated_monthly_usd: null,
        first_seen_at: "2026-11-20T00:00:00Z",
      }),
      finding({
        resource_id: "o",
        resource_name: "Older",
        estimated_monthly_usd: null,
        first_seen_at: "2026-11-02T00:00:00Z",
      }),
    ];
    show();

    expect(rows().map((row) => within(row).getByRole("link").textContent)).toEqual([
      "Older",
      "Newer",
    ]);
  });

  it.each([
    [finding({ resource_type: "routine", resource_id: "r9" }), "/routines?routine=r9"],
    [finding({ resource_type: "watch", resource_id: "w9" }), "/routines?watch=w9"],
    [finding({ resource_type: "workflow", resource_id: "wf9" }), "/workflows/wf9"],
    [finding({ resource_type: "knowledge_base", resource_id: "kb9" }), "/rag/kb9"],
    [finding({ resource_type: "skill", resource_id: "s9" }), "/skills?skill=s9"],
    [
      finding({ resource_type: "skill_fork", resource_id: "f9", params: { skill_id: "s9" } }),
      "/skills?skill=s9",
    ],
    [finding({ resource_type: "api_key", resource_id: "k9" }), "/settings/api-keys?show=review"],
    [finding({ resource_type: "secret", resource_id: "s9" }), "/vault?show=review"],
    [
      finding({
        resource_type: "mcp_connection",
        resource_id: "c9",
        params: { server_key: "notion/server" },
      }),
      "/mcp-servers?server=notion%2Fserver",
    ],
    [finding({ resource_type: "mcp_connection", resource_id: "c8" }), "/mcp-servers?show=review"],
    [finding({ resource_type: "channel_bot", resource_id: "b9" }), "/channels?show=review"],
    [
      finding({ resource_type: "eval_suite", resource_id: "e1", params: { agent_id: "a3" } }),
      "/agents/a3?tab=evals",
    ],
    [finding({ resource_type: "eval_suite", resource_id: "e2" }), "/evals?show=review"],
    [finding({ resource_type: "model_profile", resource_id: "m9" }), "/agents?show=review"],
    [
      finding({
        resource_type: "agent",
        resource_id: "a8",
        rule: "agent_expensive_model",
        reason_key: "expensive_model",
      }),
      "/agents/a8?focus=model",
    ],
    [
      finding({ resource_type: "agent", resource_id: "a9", reason_key: "archived_long" }),
      "/agents/a9",
    ],
    [
      finding({ resource_type: "agent", resource_id: "a7", reason_key: "never_published" }),
      "/agents/a7",
    ],
  ])("opens %#'s own place from its link and from Open", async (subject, href) => {
    summarize([item()]);
    state.findings = [subject];
    show();

    expect(within(rows()[0]!).getByRole("link")).toHaveAttribute("href", href);
    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    expect(screen.getByRole("menuitem", { name: "Open" })).toHaveAttribute("href", href);
  });

  it("names a routine nobody named", () => {
    summarize([item()]);
    state.findings = [finding({ resource_name: "" })];
    show();

    expect(screen.getByRole("link", { name: "Unnamed routine" })).toBeVisible();
  });

  it("archives an unused agent through the shared confirmation", async () => {
    summarize([item({ resource_type: "agent", count: 1 })]);
    state.findings = [
      finding({
        resource_type: "agent",
        resource_id: "a1",
        resource_name: "Helpdesk",
        reason_key: "not_called",
      }),
    ];
    show();

    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Archive" }));
    await userEvent.click(
      within(screen.getByRole("dialog", { name: "archive Helpdesk" })).getByRole("button", {
        name: "close",
      }),
    );

    expect(screen.queryByRole("dialog")).toBeNull();
    refreshedSuggestions();
  });

  it.each([
    [
      "Archive",
      finding({ resource_type: "workflow", resource_id: "wf1", reason_key: "no_run" }),
      "post",
      "/workflows/wf1/archive",
    ],
    ["Pause", finding({ resource_id: "r1", parent_id: "a1" }), "patch", "/agents/a1/triggers/r1"],
    [
      "Archive",
      finding({ resource_id: "r1", parent_id: "a1", reason_key: "paused_long" }),
      "post",
      "/agents/a1/triggers/r1/archive",
    ],
    ["Pause", finding({ resource_type: "watch", resource_id: "w1" }), "patch", "/me/watches/w1"],
    [
      "Archive",
      finding({ resource_type: "watch", resource_id: "w1" }),
      "post",
      "/me/watches/w1/archive",
    ],
    [
      "Archive fork",
      finding({
        resource_type: "skill_fork",
        resource_id: "f1",
        reason_key: "fork_unused",
        params: { skill_id: "s1" },
      }),
      "post",
      "/skills/s1/forks/f1/archive",
    ],
    [
      "Deactivate",
      finding({ resource_type: "channel_bot", resource_id: "b1", reason_key: "no_message" }),
      "post",
      "/channels/bots/b1/deactivate",
    ],
    [
      "Pause",
      finding({
        resource_type: "eval_suite",
        resource_id: "e1",
        parent_id: "a1",
        reason_key: "schedule_unchanged",
      }),
      "patch",
      "/agents/a1/eval-suites/e1",
    ],
  ] as const)(
    "acts on a suggestion it can undo from the card: %s (%#)",
    async (action, subject, method, path) => {
      summarize([item()]);
      state.findings = [subject];
      show();

      await userEvent.click(screen.getByRole("button", { name: "Review" }));
      expect(screen.getByRole("menuitem", { name: "Open" })).toBeVisible();
      await userEvent.click(screen.getByRole("menuitem", { name: action }));

      await waitFor(() =>
        expect(vi.mocked(apiClient[method]).mock.calls.map(([url]) => url)).toContain(path),
      );
      await waitFor(refreshedSuggestions);
    },
  );

  it.each([
    [
      finding({
        resource_type: "knowledge_base",
        resource_name: "Docs",
        reason_key: "not_searched",
      }),
      "archive base Docs",
      "",
    ],
    [
      finding({ resource_type: "skill", resource_name: "Tone", reason_key: "not_loaded" }),
      "archive skill Tone",
      "",
    ],
    [
      finding({ resource_type: "mcp_connection", resource_name: "wiki", reason_key: "not_called" }),
      "archive server wiki",
      "organization",
    ],
    [
      finding({
        resource_type: "mcp_connection",
        resource_name: "mine",
        reason_key: "personal_not_called",
        personal: true,
      }),
      "archive server mine",
      "personal",
    ],
  ])("archives through the resource's own confirmation: %#", async (subject, name, scope) => {
    summarize([item()]);
    state.findings = [subject];
    show();

    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Archive" }));
    const confirmation = screen.getByRole("dialog", { name });
    if (scope) expect(confirmation).toHaveTextContent(scope);
    await userEvent.click(within(confirmation).getByRole("button", { name: "close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    refreshedSuggestions();
  });

  it.each([
    finding({ resource_type: "api_key", resource_id: "k1", reason_key: "unused" }),
    finding({ resource_type: "secret", resource_id: "v1", reason_key: "unreferenced" }),
    finding({ resource_type: "model_profile", resource_id: "m1", reason_key: "unused" }),
    finding({ resource_type: "knowledge_base", reason_key: "archived_long" }),
    finding({
      resource_type: "knowledge_base",
      reason_key: "not_searched",
      params: { is_default: true },
    }),
    finding({ resource_type: "channel_bot", reason_key: "deactivated_long" }),
    finding({ resource_id: "r1", parent_id: "a1", reason_key: "same_answer" }),
    finding({ resource_id: "r1", reason_key: "output_unread" }),
    finding({ resource_type: "eval_suite", reason_key: "schedule_unchanged" }),
    finding({ resource_type: "workflow", reason_key: "never_published" }),
    finding({ resource_type: "watch", reason_key: "fires_more_than_read" }),
  ])("only opens what cannot be undone or needs a decision there: %#", async (subject) => {
    summarize([item()]);
    state.findings = [subject];
    show();

    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    expect(screen.getByRole("menuitem", { name: "Open" })).toBeVisible();
    for (const name of ["Archive", "Pause", "Deactivate", "Delete…", "Revoke"]) {
      expect(screen.queryByRole("menuitem", { name })).toBeNull();
    }
  });

  it("archives a watch paused for long without offering to pause it again", async () => {
    summarize([item()]);
    state.findings = [
      finding({ resource_type: "watch", resource_id: "w1", reason_key: "paused_long" }),
    ];
    show();

    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    expect(screen.queryByRole("menuitem", { name: "Pause" })).toBeNull();
    await userEvent.click(screen.getByRole("menuitem", { name: "Archive" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Watch archived"));
    refreshedSuggestions();
  });

  it("says why a watch could not be paused", async () => {
    vi.mocked(apiClient.patch).mockRejectedValueOnce(new Error("nope"));
    summarize([item()]);
    state.findings = [finding({ resource_type: "watch", resource_id: "w1" })];
    show();

    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Pause" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("says when the suggestions could not be read, and retries them", async () => {
    summarize([item()]);
    state.findingsError = new Error("502");
    show();

    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(state.refetchFindings).toHaveBeenCalledOnce();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import { toast } from "sonner";

import { TooltipProvider } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import type {
  HousekeepingFinding,
  HousekeepingSummary,
  HousekeepingSummaryItem,
  HousekeepingWeeklySeries,
} from "@/lib/housekeeping-api";
import { HousekeepingWidget } from "./housekeeping";

const state = vi.hoisted(() => ({
  summary: { data: undefined, isLoading: false, error: null, refetch: vi.fn() } as {
    data: HousekeepingSummary | undefined;
    isLoading: boolean;
    error: Error | null;
    refetch: () => void;
  },
  weekly: { data: undefined, error: null, refetch: vi.fn() } as {
    data: HousekeepingWeeklySeries | undefined;
    error: Error | null;
    refetch: () => void;
  },
  findings: [] as HousekeepingFinding[],
  findingsError: null as Error | null,
  refetchFindings: vi.fn(),
  types: [] as unknown[],
  maySetUp: true,
  historyArgs: [] as unknown[],
  recentHistory: false,
  recentArgs: [] as unknown[],
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (perm: string) => perm === "org:settings" && state.maySetUp }),
}));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => "org-1" }));
vi.mock("@/hooks/use-housekeeping-findings", () => ({
  HISTORY_PAGE_SIZE: 20,
  useRecentOwnHistory: (...args: unknown[]) => {
    state.recentArgs = args;
    return { recent: state.recentHistory, isLoading: false };
  },
  useHousekeepingSummary: () => state.summary,
  useHousekeepingWeekly: () => state.weekly,
  useHousekeepingFindings: (types: unknown) => {
    state.types = types as unknown[];
    return {
      findings: state.findings,
      error: state.findingsError,
      refetch: state.refetchFindings,
    };
  },
  useHousekeepingDecisions: () => ({ snooze: { mutateAsync: vi.fn() } }),
  useHousekeepingHistory: (...args: unknown[]) => {
    state.historyArgs = args;
    return {
      isLoading: false,
      isFetching: false,
      error: null,
      data: {
        total: 1,
        items: [
          {
            id: "h1",
            at: new Date().toISOString(),
            kind: "kept",
            actor_user_id: null,
            actor_name: null,
            resource_type: "routine",
            resource_id: "r1",
            resource_name: "Daily digest",
            reason: null,
            days: null,
            params: {},
            fields: [],
          },
        ],
      },
      refetch: vi.fn(),
    };
  },
}));
vi.mock("@/hooks/use-console-experience", () => ({
  useConsoleExperience: () => ({
    data: { presentation: { preferences: { housekeeping_hint_seen: true } } },
    save: { mutate: vi.fn() },
  }),
}));
vi.mock("../primitives/trend-chart", () => ({
  TrendChart: ({
    data,
    money,
    seriesName,
  }: {
    data: { label: string; value: number }[];
    money: boolean;
    seriesName: string;
  }) => (
    <ol aria-label={`${seriesName} trend in ${money ? "dollars" : "counts"}`}>
      {data.map((point) => (
        <li key={point.label}>{`${point.label}: ${point.value}`}</li>
      ))}
    </ol>
  ),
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

function summarize(items: HousekeepingSummaryItem[], moneyVisible = true, enabled = true) {
  state.summary = {
    data: { items, as_of: "2026-12-01T00:00:00Z", money_visible: moneyVisible, enabled },
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  };
}

function show(personal = false) {
  return render(
    <QueryClientProvider client={queryClient}>
      <NextIntlClientProvider locale="en" messages={messages}>
        <TooltipProvider>
          <HousekeepingWidget
            title="Housekeeping"
            hint=""
            period={{ preset: "30d", from: "", to: "" }}
            options={personal ? { personal: true } : undefined}
          />
        </TooltipProvider>
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

function rows() {
  const first = screen.getByRole("heading", { name: "Worth looking at first" }).parentElement!;
  return within(first).getAllByRole("listitem");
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
  state.weekly = { data: undefined, error: null, refetch: vi.fn() };
  state.findingsError = null;
  state.refetchFindings.mockReset();
  state.maySetUp = true;
  state.recentHistory = false;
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

  it("tells an administrator housekeeping is off and links to the setting", () => {
    summarize([], true, false);
    const { container } = show();

    expect(screen.getByText("Housekeeping is off.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Switch it on" })).toHaveAttribute(
      "href",
      "/orgs/org-1/members?tab=governance",
    );
    expect(container.querySelector("[data-widget-empty]")).toBeNull();
  });

  it("opens the caller's history from its empty state", async () => {
    show();

    await userEvent.click(screen.getByRole("button", { name: "History" }));
    const dialog = screen.getByRole("dialog", { name: "Suggestions to review" });
    expect(within(dialog).getByRole("tab", { name: "History" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(within(dialog).getByText("Daily digest")).toBeInTheDocument();

    await userEvent.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Suggestions to review" })).toBeNull(),
    );
  });

  it("puts the Me tab's own card away while housekeeping is off", () => {
    state.maySetUp = false;
    summarize([], true, false);
    const { container } = show(true);

    expect(container.querySelector("[data-widget-empty]")).not.toBeNull();
    expect(screen.queryByText("Housekeeping is off.")).toBeNull();
  });

  it("keeps the Me tab's own card in view with nothing to review while last week left history", () => {
    const quiet = show(true);
    expect(quiet.container.querySelector("[data-widget-empty]")).not.toBeNull();
    expect(state.recentArgs).toEqual([true]);
    quiet.unmount();

    state.recentHistory = true;
    const { container } = show(true);
    expect(container.querySelector("[data-widget-empty]")).toBeNull();
    expect(screen.getByText("Nothing to review.")).toBeVisible();
    expect(screen.getByRole("button", { name: "History" })).toBeVisible();
  });

  it("reads no history to decide on a card the person placed", () => {
    state.recentHistory = true;
    const { container } = show();
    expect(state.recentArgs).toEqual([false]);
    expect(container.querySelector("[data-widget-empty]")).not.toBeNull();
  });

  it("tells a member housekeeping is off without a link they could not use", () => {
    state.maySetUp = false;
    summarize([], true, false);
    show();

    expect(screen.getByText("Housekeeping is off.")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Switch it on" })).toBeNull();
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
      data: { items: [], as_of: "2026-12-01T00:00:00Z", money_visible: true, enabled: true },
      isLoading: false,
      error: new Error("502"),
      refetch: vi.fn(),
    };
    const { container } = show();

    expect(container.querySelector("[data-widget-empty]")).toBeNull();
    expect(screen.getByRole("button", { name: /retry/i })).toBeVisible();
  });

  it("counts what waits and what it saves, and reads every type", () => {
    summarize([item(), item({ resource_type: "agent", count: 2, estimated_monthly_usd: "16" })]);
    const { container } = show();

    expect(container.querySelector("[data-widget-empty]")).toBeNull();
    expect(screen.getByText(/5 things to review/)).toBeVisible();
    expect(screen.getByText(/about \$46\.00 a month/)).toBeVisible();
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

  it.each([
    ["routine", "Routines", "/routines?show=review"],
    ["watch", "Watches", "/routines?show=review"],
    ["knowledge_base", "Knowledge bases", "/rag?show=review"],
    ["agent", "Agents", "/agents?show=review"],
    ["skill", "Skills", "/skills?show=review"],
    ["skill_fork", "Skill forks", "/skills?show=review"],
    ["mcp_connection", "MCP servers", "/mcp-servers?show=review"],
    ["channel_bot", "Channel bots", "/channels?show=review"],
    ["api_key", "API keys", "/settings/api-keys?show=review"],
    ["secret", "Vault keys", "/vault?show=review"],
    ["eval_suite", "Eval suites", "/evals/suites"],
    ["workflow", "Workflows", "/workflows?show=review"],
    ["model_profile", "Models", "/orgs/org-1/members?tab=assistant"],
  ] as const)("links the %s bar to its review", (type, name, href) => {
    summarize([item({ resource_type: type })]);
    show();

    expect(screen.getByRole("link", { name })).toHaveAttribute("href", href);
  });

  it("folds the smallest types into one bar past four, ranked by the measure shown", async () => {
    summarize([
      item({ resource_type: "routine", count: 6, estimated_monthly_usd: "1" }),
      item({ resource_type: "agent", count: 5, estimated_monthly_usd: "2" }),
      item({ resource_type: "workflow", count: 4, estimated_monthly_usd: null }),
      item({ resource_type: "secret", count: 2, estimated_monthly_usd: null }),
      item({ resource_type: "api_key", count: 1, estimated_monthly_usd: "4" }),
      item({ resource_type: "watch", count: 1, estimated_monthly_usd: null }),
    ]);
    show();

    expect(screen.queryByRole("link", { name: "API keys" })).toBeNull();
    expect(screen.getByText("2 other types").closest("div")).toHaveTextContent("2");

    await userEvent.click(screen.getByRole("button", { name: "Saving" }));

    expect(screen.getByRole("link", { name: "API keys" })).toHaveTextContent("$4.00");
    expect(screen.queryByRole("link", { name: "Vault keys" })).toBeNull();
    expect(screen.getByText("2 other types").closest("div")).toHaveTextContent("no amount");
  });

  it("adds up the amounts the folded types name", async () => {
    summarize([
      item({ resource_type: "routine", count: 6 }),
      item({ resource_type: "agent", count: 5 }),
      item({ resource_type: "workflow", count: 4 }),
      item({ resource_type: "secret", count: 2 }),
      item({ resource_type: "api_key", count: 1, estimated_monthly_usd: "0.5" }),
      item({ resource_type: "watch", count: 1, estimated_monthly_usd: "0.25" }),
    ]);
    show();

    await userEvent.click(screen.getByRole("button", { name: "Saving" }));

    expect(screen.getByText("2 other types").closest("div")).toHaveTextContent("$0.75");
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
    [finding({ resource_type: "eval_suite", resource_id: "e2" }), "/evals/suites"],
    [
      finding({ resource_type: "model_profile", resource_id: "m9" }),
      "/orgs/org-1/members?tab=assistant",
    ],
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

  it("draws one bar per type, largest first, by count or by saving", async () => {
    summarize([
      item({ resource_type: "agent", count: 2, estimated_monthly_usd: "16" }),
      item({ resource_type: "routine", count: 3, estimated_monthly_usd: "30" }),
      item({ resource_type: "watch", count: 1, estimated_monthly_usd: null }),
    ]);
    show();

    const names = () =>
      screen
        .getAllByRole("link")
        .map((link) => link.getAttribute("aria-label"))
        .filter((label) => ["Agents", "Routines", "Watches"].includes(label ?? ""));
    expect(names()).toEqual(["Routines", "Agents", "Watches"]);
    expect(screen.getByRole("link", { name: "Routines" })).toHaveTextContent("3");

    await userEvent.click(screen.getByRole("button", { name: "Saving" }));

    expect(screen.getByRole("button", { name: "Saving" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("link", { name: "Routines" })).toHaveTextContent("$30.00");
    expect(screen.getByRole("link", { name: "Watches" })).toHaveTextContent("no amount");
    expect(names()).toEqual(["Routines", "Agents", "Watches"]);
  });

  it("offers no saving to somebody who may not see spending", () => {
    summarize([item({ estimated_monthly_usd: null })], false);
    show();

    expect(screen.queryByRole("group", { name: "Show" })).toBeNull();
    expect(screen.getByRole("list", { name: "Count trend in counts" })).toBeInTheDocument();
  });

  it("draws the last eight weeks in the measure chosen, with a table to read them from", async () => {
    summarize([item()]);
    state.weekly = {
      data: {
        weeks: [
          { week_start: "2026-11-30", count: 4, estimated_monthly_usd: "12.5" },
          { week_start: "2026-12-07", count: 3, estimated_monthly_usd: null },
        ],
        money_visible: true,
      },
      error: null,
      refetch: vi.fn(),
    };
    show();

    const counts = screen.getByRole("list", { name: "Count trend in counts" });
    expect(
      within(counts)
        .getAllByRole("listitem")
        .map((point) => point.textContent),
    ).toEqual(["Nov 30: 4", "Dec 7: 3"]);
    expect(
      screen.getByRole("table", { name: "Open suggestions at the end of each week" }),
    ).toHaveTextContent("Nov 304Dec 73");

    await userEvent.click(screen.getByRole("button", { name: "Saving" }));

    const dollars = screen.getByRole("list", { name: "Saving trend in dollars" });
    expect(
      within(dollars)
        .getAllByRole("listitem")
        .map((point) => point.textContent),
    ).toEqual(["Nov 30: 12.5", "Dec 7: 0"]);
    expect(
      screen.getByRole("table", { name: "Possible monthly saving at the end of each week" }),
    ).toHaveTextContent("Nov 30$12.50Dec 7$0.00");
    expect(
      screen.getByText("Possible monthly saving at the end of each week", { selector: "p" }),
    ).toBeInTheDocument();
  });

  it("shows a failed trend read in its place and retries it", async () => {
    summarize([item()]);
    const refetch = vi.fn();
    state.weekly = { data: undefined, error: new Error("502"), refetch };
    show();

    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("lists every suggestion in one table, each with its own Review", async () => {
    summarize([item({ count: 3 })]);
    state.findings = [
      finding({ id: "a", resource_id: "a", resource_name: "Cheap", estimated_monthly_usd: "2" }),
      finding({ id: "b", resource_id: "b", resource_name: "", estimated_monthly_usd: "40" }),
      finding({ id: "c", resource_id: "c", resource_name: "Free", estimated_monthly_usd: null }),
    ];
    show();

    await userEvent.click(screen.getByRole("button", { name: "Review all" }));

    const dialog = screen.getByRole("dialog", { name: "Suggestions to review" });
    const body = within(dialog).getAllByRole("row").slice(1);
    expect(body.map((row) => within(row).getAllByRole("cell")[0]!.textContent)).toEqual([
      "Unnamed routine",
      "Cheap",
      "Free",
    ]);
    expect(within(body[0]!).getByText("$40.00")).toBeInTheDocument();
    expect(within(body[0]!).getByText("Routines")).toBeInTheDocument();
    expect(within(body[2]!).getByText("—")).toBeInTheDocument();
    expect(within(body[0]!).getByRole("link", { name: "Unnamed routine" })).toHaveAttribute(
      "href",
      "/routines?routine=b",
    );
    expect(within(dialog).getAllByRole("button", { name: "Review" })).toHaveLength(3);
  });

  it.each([
    [true, 1],
    [false, 0],
  ])(
    "lists the reader's own history beside the suggestions (may change settings: %s)",
    async (maySetUp, links) => {
      state.maySetUp = maySetUp;
      summarize([item()]);
      state.findings = [finding()];
      show();

      await userEvent.click(screen.getByRole("button", { name: "Review all" }));
      const dialog = screen.getByRole("dialog", { name: "Suggestions to review" });
      await userEvent.click(within(dialog).getByRole("tab", { name: "History" }));

      expect(within(dialog).getByText("Daily digest")).toBeInTheDocument();
      expect(state.historyArgs).toEqual([0, 20, true, { actor: null, type: null }]);
      const all = within(dialog).queryAllByRole("link", {
        name: "See the organization's whole history",
      });
      expect(all).toHaveLength(links);
      if (links) expect(all[0]).toHaveAttribute("href", "/orgs/org-1/members?tab=governance");
    },
  );

  it("leaves the saving column out of the table for somebody who may not see spending", async () => {
    summarize([item({ estimated_monthly_usd: null })], false);
    state.findings = [finding({ estimated_monthly_usd: null })];
    show();

    await userEvent.click(screen.getByRole("button", { name: "Review all" }));

    const dialog = screen.getByRole("dialog", { name: "Suggestions to review" });
    expect(within(dialog).queryByRole("columnheader", { name: "Saving a month" })).toBeNull();
  });

  it("shows failed suggestions in place of the short list and keeps the table closed", async () => {
    summarize([item()]);
    state.findingsError = new Error("502");
    show();

    expect(screen.getByRole("button", { name: "Review all" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(state.refetchFindings).toHaveBeenCalledOnce();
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
      "Pause",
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
    for (const name of ["Archive", "Pause", "Delete…", "Revoke"]) {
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

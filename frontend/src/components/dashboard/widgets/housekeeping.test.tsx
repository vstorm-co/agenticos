import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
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
    <NextIntlClientProvider locale="en" messages={messages}>
      <HousekeepingWidget
        title="Housekeeping"
        hint=""
        period={{ preset: "30d", from: "", to: "" }}
      />
    </NextIntlClientProvider>,
  );
}

function rows() {
  return within(screen.getAllByRole("list")[1]!).getAllByRole("listitem");
}

beforeEach(() => {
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
      expect(screen.getByRole("link", { name })).toHaveAttribute("href", "/skills?view=review");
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
    [finding({ resource_type: "watch", resource_id: "w9" }), "/routines?show=review"],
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
  });

  it("says when the suggestions could not be read, and retries them", async () => {
    summarize([item()]);
    state.findingsError = new Error("502");
    show();

    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(state.refetchFindings).toHaveBeenCalledOnce();
  });
});

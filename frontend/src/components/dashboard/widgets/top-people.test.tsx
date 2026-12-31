import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import type { Period } from "@/lib/dashboard/period";
import type { PeopleWithoutUse, PersonUsageRow } from "@/types/stats";

import { TopPeopleWidget } from "./top-people";
import type { DashboardWidgetProps } from "./types";

const usePeopleUsageMock = vi.fn();
const useUsageStatsMock = vi.fn();
vi.mock("@/hooks", () => ({
  usePeopleUsage: (...args: unknown[]) => usePeopleUsageMock(...args),
  useUsageStats: (...args: unknown[]) => useUsageStatsMock(...args),
  useAgents: () => ({ agents: [] }),
}));
vi.mock("@/components/providers/currency-provider", () => ({
  useMoney: () => ({ format: (value: number) => `$${value}` }),
}));

const PERIOD: Period = { preset: "30d", from: "2026-12-01", to: "2026-12-28" };
const copy = messages.dashboard.widgets["top-people"];

function person(name: string, runs: number, background = "0"): PersonUsageRow {
  return {
    user_id: name,
    email: `${name}@example.com`,
    full_name: name,
    runs,
    automatic_runs: 0,
    cost_usd: "0.50",
    background_usd: background,
    last_run_at: runs > 0 ? "2026-12-20T09:30:00Z" : null,
  };
}

function serve(
  byUser: PersonUsageRow[],
  active: number,
  withoutUse: PeopleWithoutUse | null = null,
) {
  const settled = { isLoading: false, error: null, refetch: vi.fn() };
  usePeopleUsageMock.mockReturnValue({ ...settled, byUser, withoutUse });
  useUsageStatsMock.mockReturnValue({
    ...settled,
    usage: { active_users: { active, total_members: 9 } },
  });
}

function renderWidget(options?: DashboardWidgetProps["options"]) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TopPeopleWidget title="Who is using it" hint="" period={PERIOD} options={options} />
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  usePeopleUsageMock.mockReset();
  useUsageStatsMock.mockReset();
});

describe("the people who are using it", () => {
  it("leaves out somebody agents only worked for", () => {
    serve([person("Ada", 4), person("Grace", 0)], 1);
    renderWidget();

    expect(screen.getByText("Ada")).toBeInTheDocument();
    expect(screen.queryByText("Grace")).toBeNull();
    expect(screen.queryByText(/ran at least one agent/)).toBeNull();
  });

  it("says nobody has used an agent when everybody only cost money", () => {
    serve([person("Grace", 0)], 0);
    renderWidget();

    expect(screen.getByText(copy.empty.title)).toBeInTheDocument();
  });

  it("counts the active people it does not name", () => {
    serve([person("Ada", 4), person("Grace", 0)], 3);
    renderWidget();

    expect(screen.getByText("2 more people ran at least one agent")).toBeInTheDocument();
  });

  it("says when each of them last used an agent, not when one last ran for them", () => {
    serve([person("Ada", 4)], 1);
    renderWidget();

    expect(screen.getByRole("columnheader", { name: "Last used" })).toBeInTheDocument();
  });
});

describe("the runs behind a number", () => {
  const opens = (name: string | RegExp) =>
    new URL(screen.getByRole("link", { name }).getAttribute("href") ?? "", "http://console.test");

  it.each([[undefined], ["agent-1"]])(
    "are the ones the person started, on a card for the agent %s",
    (agentId) => {
      serve([person("Ada", 4)], 1);
      renderWidget({ agentId });

      const link = opens(/Ada/);
      expect(link.pathname).toBe("/runs");
      expect(Object.fromEntries(link.searchParams)).toEqual({
        person: "Ada",
        source: "person",
        period: "30d",
        ...(agentId ? { agent: agentId } : {}),
      });
    },
  );

  it("are everybody's own under See all", () => {
    serve([person("Ada", 4)], 1);
    renderWidget();

    expect(opens("See all").search).toBe("?source=person&period=30d");
  });

  it("are the group's on a card for a group", () => {
    serve([person("Ada", 4)], 1);
    renderWidget({ groupId: "group-1" });

    expect(opens("See all").search).toBe("?source=person&group=group-1&period=30d");
    expect(opens(/Ada/).search).toBe("?person=Ada&source=person&group=group-1&period=30d");
  });
});

describe("what the platform did for people on its own", () => {
  it("stands beside the cost of those it worked for, and nobody else", () => {
    serve([person("Ada", 4, "0.20"), person("Grace", 2)], 2);
    renderWidget();

    const row = (name: string) => screen.getByText(name).closest("tr");
    expect(row("Ada")).toHaveTextContent("$0.5+$0.2 platform work");
    expect(row("Grace")).not.toHaveTextContent("platform work");
  });

  it("breaks that line on a narrow card, where a long translation would leave no room for the name", () => {
    serve([person("Ada", 4, "0.20")], 1);
    renderWidget();

    expect(screen.getByText("+$0.2 platform work")).toHaveClass(
      "w-max",
      "max-w-32",
      "whitespace-normal",
      "@[40rem]/widget:max-w-none",
    );
  });

  it.each<[string, PersonUsageRow[], string | undefined, string]>([
    ["under the list", [person("Ada", 4)], undefined, "/runs?tab=spend&by=person&period=30d"],
    ["when nobody used an agent at all", [], undefined, "/runs?tab=spend&by=person&period=30d"],
    ["in one group", [], "g-1", "/runs?group=g-1&tab=spend&by=person&period=30d"],
  ])("counts the people it alone worked for %s, and opens them", (_, byUser, groupId, href) => {
    serve(byUser, byUser.length, { people: 3, cost_usd: "0.42" });
    renderWidget({ groupId });

    expect(
      screen.getByRole("link", {
        name: "3 people did not use an agent, but work for them cost $0.42",
      }),
    ).toHaveAttribute("href", href);
  });

  it("offers no page for them on a card about one agent, which that page could not show", () => {
    serve([], 0, { people: 1, cost_usd: "0.10" });
    renderWidget({ agentId: "agent-1" });

    const line = screen.getByText("1 person did not use an agent, but work for them cost $0.1");
    expect(line.closest("a")).toBeNull();
  });

  it("says nothing when it worked for nobody else", () => {
    serve([person("Ada", 4)], 1, { people: 0, cost_usd: "0" });
    renderWidget();

    expect(screen.queryByText(/did not use an agent/)).toBeNull();
  });
});

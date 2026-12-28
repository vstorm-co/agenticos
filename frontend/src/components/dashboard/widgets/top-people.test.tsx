import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../../messages/en.json";
import type { Period } from "@/lib/dashboard/period";
import type { PersonUsageRow } from "@/types/stats";

import { TopPeopleWidget } from "./top-people";

const usePeopleUsageMock = vi.fn();
const useUsageStatsMock = vi.fn();
vi.mock("@/hooks", () => ({
  usePeopleUsage: (...args: unknown[]) => usePeopleUsageMock(...args),
  useUsageStats: (...args: unknown[]) => useUsageStatsMock(...args),
}));
vi.mock("@/components/providers/currency-provider", () => ({
  useMoney: () => ({ format: (value: number) => `$${value}` }),
}));

const PERIOD: Period = { preset: "30d", from: "2026-12-01", to: "2026-12-28" };
const copy = messages.dashboard.widgets["top-people"];

function person(name: string, runs: number): PersonUsageRow {
  return {
    user_id: name,
    email: `${name}@example.com`,
    full_name: name,
    runs,
    cost_usd: "0.50",
    background_usd: "0",
    last_run_at: runs > 0 ? "2026-12-20T09:30:00Z" : null,
  };
}

function serve(byUser: PersonUsageRow[], active: number) {
  const settled = { isLoading: false, error: null, refetch: vi.fn() };
  usePeopleUsageMock.mockReturnValue({ ...settled, byUser });
  useUsageStatsMock.mockReturnValue({
    ...settled,
    usage: { active_users: { active, total_members: 9 } },
  });
}

function renderWidget() {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <TopPeopleWidget title="Who is using it" hint="" period={PERIOD} />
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
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SpendByPerson } from "./spend-by-person";
import { customPeriod } from "@/lib/dashboard/period";
import { apiClient } from "@/lib/api-client";
import type { PersonUsageRow } from "@/types/stats";

/**
 * The people's rows against the bill above them.
 *
 * Evals, improvements and indexing are in the bill and in nobody's row, so a table
 * that says nothing about them looks wrong by that much.
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { ...actual.apiClient, get: vi.fn() } };
});
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true }),
}));

const JULY = { from: "2026-07-01", to: "2026-07-31" };
const AUGUST = { from: "2026-08-01", to: "2026-08-31" };
const SEPTEMBER = { from: "2026-09-01", to: "2026-09-30" };
const LINE = /of the spend above belongs to nobody in this table/;
const FOR_EVERYBODY =
  /for example evals, improvements, indexing and private WhatsApp chats with people without/;

function person(id: string, cost_usd: string, background_usd = "0", runs = 1): PersonUsageRow {
  return {
    user_id: id,
    email: `${id}@example.com`,
    full_name: `Person ${id}`,
    runs,
    automatic_runs: 0,
    cost_usd,
    background_usd,
    last_run_at: runs ? "2026-07-04T09:30:00Z" : null,
  };
}

const PEOPLE = [person("u1", "1.10", "0.30"), person("u2", "0.54")];

/** Answers by window: its people and its bill. What a window leaves out never arrives. */
function serve(months: Record<string, { people?: PersonUsageRow[]; bill?: object }>, active = 0) {
  vi.mocked(apiClient.get).mockImplementation((path: string, options?: unknown) => {
    const params = (options as { params?: Record<string, string> } | undefined)?.params;
    if (!params?.from) return Promise.resolve({});
    const month = months[params.from.slice(0, 10)]!;
    if (path === "/spend") return month.bill ? Promise.resolve(month.bill) : new Promise(() => {});
    if (params.group_by === "user")
      return month.people ? Promise.resolve({ by_user: month.people }) : new Promise(() => {});
    return Promise.resolve({ active_users: { active, total_members: active } });
  });
}

function table(groupId?: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return function at(month: typeof JULY) {
    return (
      <QueryClientProvider client={client}>
        <SpendByPerson period={customPeriod(month.from, month.to)} groupId={groupId} />
      </QueryClientProvider>
    );
  };
}

/** Lets the last answer on `path` reach the table. */
async function settled(path: string) {
  const last = vi.mocked(apiClient.get).mock.calls.findLastIndex(([asked]) => asked === path);
  await act(async () => void (await vi.mocked(apiClient.get).mock.results[last]!.value));
}

beforeEach(() => vi.mocked(apiClient.get).mockReset());

describe("the people's rows against the bill", () => {
  it("says how much of the bill is in nobody's row", async () => {
    serve({ [JULY.from]: { people: PEOPLE, bill: { window_cost_usd: "3.00" } } });
    render(table()(JULY));

    expect(await screen.findByText(LINE)).toHaveTextContent(/^\$1\.06 of the spend above/);
    expect(screen.getByText(FOR_EVERYBODY)).toBeVisible();
    expect(
      screen.getByText(
        /^Runs counts what a person started themselves\. Automatic counts what ran in their name/,
      ),
    ).toBeVisible();
  });

  it("asks for the bill of the very days the table covers", async () => {
    serve({ [JULY.from]: { people: PEOPLE, bill: { window_cost_usd: "3.00" } } });
    render(table()(JULY));
    await screen.findByText(LINE);

    expect(apiClient.get).toHaveBeenCalledWith("/spend", {
      params: { from: "2026-07-01T00:00:00.000Z", to: "2026-07-31T23:59:59.999Z" },
    });
  });

  it("sets a group's people against that group's bill alone", async () => {
    serve({ [JULY.from]: { people: PEOPLE, bill: { window_cost_usd: "3.00" } } });
    render(table("group-1")(JULY));

    // A group's bill holds no indexing and no runs of people without an account.
    expect(await screen.findByText(LINE)).toHaveTextContent(
      /for example evals and improvements\.$/,
    );
    expect(apiClient.get).toHaveBeenCalledWith("/spend", {
      params: {
        from: "2026-07-01T00:00:00.000Z",
        to: "2026-07-31T23:59:59.999Z",
        group_id: "group-1",
      },
    });
  });

  it.each([
    // In floating point 0.70 and 0.10 add up to a little less than 0.80.
    ["the rows hold the whole bill", { window_cost_usd: "0.80" }],
    ["the bill is not known", {}],
  ])("says nothing when %s", async (_when, bill) => {
    serve({ [JULY.from]: { people: [person("u1", "0.70", "0.10")], bill } });
    render(table()(JULY));

    expect(await screen.findByText("Person u1")).toBeVisible();
    expect(screen.queryByText(LINE)).toBeNull();
  });

  it("counts in what people the table has no room for cost", async () => {
    const full = Array.from({ length: 100 }, (_, index) => person(`p${index}`, "0.01"));
    serve({ [JULY.from]: { people: full, bill: { window_cost_usd: "5.00" } } }, 104);
    render(table()(JULY));

    expect(await screen.findByText("4 more people are not listed")).toBeVisible();
    expect(await screen.findByText(LINE)).toHaveTextContent(/^\$4\.00 of the spend above/);
  });

  it("is about as sure of the amount as the bill is", async () => {
    const bill = {
      window_cost_usd: "3.00",
      window_retained_usd: "0.50",
      from_date: "2026-07-08T00:00:00Z",
      to_date: null,
    };
    serve({ [JULY.from]: { people: PEOPLE, bill } });
    render(table()(JULY));

    expect(await screen.findByText(LINE)).toHaveTextContent(/^≈ \$1\.06 of the spend above/);
  });

  it("never sets one window's people against another's bill", async () => {
    serve({
      [JULY.from]: { people: PEOPLE, bill: { window_cost_usd: "3.00" } },
      [AUGUST.from]: { people: [person("u3", "0.10")] },
    });
    const at = table();
    const view = render(at(JULY));
    await screen.findByText(LINE);

    view.rerender(at(AUGUST));

    expect(await screen.findByText("Person u3")).toBeInTheDocument();
    expect(screen.queryByText(LINE)).toBeNull();
  });

  it("says nothing while what it holds is of two windows before this one", async () => {
    serve({
      [JULY.from]: { people: PEOPLE, bill: { window_cost_usd: "3.00" } },
      [AUGUST.from]: { bill: { window_cost_usd: "9.00" } },
      [SEPTEMBER.from]: {},
    });
    const at = table();
    const view = render(at(JULY));
    await screen.findByText(LINE);

    view.rerender(at(AUGUST));
    await waitFor(() => expect(screen.queryByText(LINE)).toBeNull());
    await settled("/spend");
    view.rerender(at(SEPTEMBER));

    expect(screen.getByText("Person u1")).toBeInTheDocument();
    expect(screen.queryByText(LINE)).toBeNull();
  });
});

describe("a person's name", () => {
  it.each([
    ["their own use", person("u1", "1.10", "0.30"), "person=u1&source=conversation"],
    [
      "work done in their name",
      { ...person("u1", "1.10", "0", 0), automatic_runs: 2 },
      "person=u1&source=conversation",
    ],
    [
      "a routine on a free model",
      { ...person("u1", "0", "0.30", 0), automatic_runs: 2 },
      "person=u1&source=conversation",
    ],
    ["a run on a free model", person("u1", "0"), "person=u1&source=conversation"],
    ["platform work alone", person("u1", "0", "0.30", 0), "person=u1&source=platform_work"],
  ])("opens the runs behind the row: %s", async (_what, row, asked) => {
    serve({ [JULY.from]: { people: [row], bill: {} } });
    render(table()(JULY));

    expect(await screen.findByRole("link", { name: "Person u1" })).toHaveAttribute(
      "href",
      `/runs?${asked}&period=2026-07-01..2026-07-31`,
    );
  });

  it("keeps the group whose table it stands in", async () => {
    serve({ [JULY.from]: { people: PEOPLE, bill: {} } });
    render(table("group-1")(JULY));

    expect(await screen.findByRole("link", { name: "Person u1" })).toHaveAttribute(
      "href",
      "/runs?person=u1&group=group-1&source=conversation&period=2026-07-01..2026-07-31",
    );
  });
});

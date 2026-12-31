import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SpendByPerson } from "./spend-by-person";
import { customPeriod } from "@/lib/dashboard/period";
import { apiClient } from "@/lib/api-client";
import type { Permission } from "@/types/permissions";
import type { PeopleWithoutUse, PersonUsageRow } from "@/types/stats";

/**
 * Who is spending, on the Spend tab.
 *
 * The load-bearing case is the refusal: this breakdown names the organization's
 * people, so a caller without `runs:view` must not see it - and not by a request
 * that 403s after the card is on screen, but by the card never rendering and its
 * question never being asked. The rest proves it obeys the tab's window, and that
 * a failed request reads as a failure rather than as "nobody spent anything".
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { ...actual.apiClient, get: vi.fn() } };
});

// Full-key echo, so a chrome string is assertable and unambiguous.
vi.mock("next-intl", async () => ({
  useLocale: () => "en",
  useTranslations: (await import("@/test-utils/intl")).keyTranslations((namespace, key) =>
    namespace ? `${namespace}.${key}` : key,
  ),
}));

const auth = {
  can: (_permission: Permission) => true,
  canAll: () => true,
  scopeOf: () => "all" as const,
  role: "owner",
  isAppAdmin: false,
  isLoading: false,
  error: null,
};
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => auth }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function holds(...held: Permission[]) {
  return (permission: Permission) => held.includes(permission);
}

const PEOPLE: PersonUsageRow[] = [
  {
    user_id: "u1",
    email: "k.nowak@example.com",
    full_name: "Katarzyna Nowak",
    runs: 24,
    automatic_runs: 3,
    cost_usd: "1.1000",
    background_usd: "0.3000",
    last_run_at: "2026-08-04T09:30:00Z",
  },
  {
    user_id: "u2",
    email: "j.wisniewski@example.com",
    full_name: null,
    runs: 16,
    automatic_runs: 0,
    cost_usd: "0.5400",
    background_usd: "0",
    last_run_at: "2026-08-03T17:05:00Z",
  },
];

/** As many people as one answer can name, so the list may have left somebody out. */
const FULL_LIST = Array.from({ length: 100 }, (_, index) => ({
  ...PEOPLE[0]!,
  user_id: `u${index}`,
  full_name: `Person ${index}`,
}));

function serve(
  byUser: PersonUsageRow[] | null,
  { active = 0, withoutUse = null }: { active?: number; withoutUse?: PeopleWithoutUse | null } = {},
) {
  vi.mocked(apiClient.get).mockImplementation((_path: string, options?: unknown) => {
    const params = (options as { params?: Record<string, string> } | undefined)?.params;
    if (params?.group_by === "user")
      return Promise.resolve({ by_user: byUser, people_without_use: withoutUse });
    return Promise.resolve({ active_users: { active, total_members: active } });
  });
}

function usageCalls() {
  return vi.mocked(apiClient.get).mock.calls.filter(([path]) => path === "/stats/usage");
}

beforeEach(() => {
  vi.mocked(apiClient.get).mockReset();
  auth.can = () => true;
});

describe("the per-person spend breakdown", () => {
  it("names the people who spent, and what their runs cost", async () => {
    serve(PEOPLE);

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, { wrapper });

    // Data-borne, not chrome: the names and figures came from the response.
    expect(await screen.findByText("Katarzyna Nowak")).toBeVisible();
    expect(screen.getByText("$1.10")).toBeVisible();
    // No display name stored - the email identifies the person instead.
    expect(screen.getByText("j.wisniewski@example.com")).toBeVisible();
    expect(screen.getByText("pages.runs.perPersonDisclosure")).toBeVisible();
  });

  it("breaks the platform work heading below a desktop, so the amount under it stays on screen", async () => {
    serve(PEOPLE);

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, { wrapper });

    expect(
      await screen.findByRole("columnheader", { name: "pages.runs.platformWork" }),
    ).toHaveClass("max-lg:whitespace-normal");
  });

  it("shows what the platform did for each of them apart from the cost", async () => {
    serve(PEOPLE);

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, { wrapper });

    expect(
      await screen.findByRole("columnheader", { name: "pages.runs.platformWork" }),
    ).toBeVisible();
    expect(screen.getByRole("row", { name: /Katarzyna Nowak/ })).toHaveTextContent("$1.10$0.30");
    expect(screen.getByText(/^pages\.runs\.platformWorkHint/)).toBeVisible();
  });

  it("counts what ran without a person apart from what they started, except on a phone", async () => {
    serve(PEOPLE);

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, { wrapper });

    expect(await screen.findByRole("row", { name: /Katarzyna Nowak/ })).toHaveTextContent(
      "243$1.10",
    );
    expect(screen.getByRole("columnheader", { name: "pages.runs.automaticRuns" })).toHaveClass(
      "hidden",
      "sm:table-cell",
    );
    expect(screen.getByText("pages.runs.runsOfPersonHint")).toHaveClass("max-sm:hidden");
  });

  it("names somebody who used no agent but cost money", async () => {
    const away = {
      ...PEOPLE[1]!,
      runs: 0,
      automatic_runs: 0,
      cost_usd: "0",
      background_usd: "0.1200",
      last_run_at: null,
    };
    serve([PEOPLE[0]!, away], { withoutUse: { people: 1, cost_usd: "0.1200" } });

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, { wrapper });

    expect(await screen.findByRole("row", { name: /j\.wisniewski/ })).toHaveTextContent("$0.12");
  });

  it.each([
    ["used an agent", { active: 101 }],
    ["only cost money", { active: 100, withoutUse: { people: 1, cost_usd: "0.1200" } }],
  ])("says when a full list leaves out somebody who %s", async (_who, counts) => {
    serve(FULL_LIST, counts);

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, { wrapper });

    expect(await screen.findByText("pages.runs.peopleNotListed")).toBeVisible();
  });

  it("claims nobody is missing from a full list that names everybody", async () => {
    serve(FULL_LIST, { active: 100 });

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, { wrapper });

    expect(await screen.findByText("Person 99")).toBeVisible();
    await waitFor(() => expect(usageCalls()).toHaveLength(2));
    expect(screen.queryByText("pages.runs.peopleNotListed")).toBeNull();
  });

  it("asks for no headcount when the list has room left", async () => {
    serve(PEOPLE, { active: 5 });

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, { wrapper });

    expect(await screen.findByText("Katarzyna Nowak")).toBeVisible();
    expect(usageCalls()).toHaveLength(1);
    expect(screen.queryByText("pages.runs.peopleNotListed")).toBeNull();
  });

  it("asks /stats/usage for the org's people over the window it was handed", async () => {
    serve(PEOPLE);

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, { wrapper });

    await waitFor(() => expect(usageCalls().length).toBeGreaterThan(0));
    const [, options] = usageCalls().find(
      ([, opts]) => (opts as { params?: Record<string, string> }).params?.group_by === "user",
    )!;
    const params = (options as { params: Record<string, string> }).params;
    expect(params.group_by).toBe("user");
    expect(params.scope).toBe("org");
    expect(params.limit).toBe("100");
    expect(params.from).toBe("2026-07-08");
    expect(params.to).toBe("2026-08-07");
  });

  it("asks for one group's people, and counts the unlisted ones in that group alone", async () => {
    serve(FULL_LIST, { active: 101 });

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} groupId="group-1" />, {
      wrapper,
    });

    expect(await screen.findByText("pages.runs.peopleNotListed")).toBeVisible();
    const groups = usageCalls().map(
      ([, options]) => (options as { params: Record<string, string> }).params.group_id,
    );
    expect(groups).toEqual(["group-1", "group-1"]);
  });

  it("marks the people of the last window while the next one is on its way", async () => {
    serve(PEOPLE);
    const view = render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, {
      wrapper,
    });
    const table = await screen.findByRole("table");
    expect(table.closest("[aria-busy='true']")).toBeNull();

    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
    view.rerender(<SpendByPerson period={customPeriod("2026-08-01", "2026-08-07")} />);

    expect(screen.getByRole("row", { name: /Katarzyna Nowak/ })).toBeInTheDocument();
    expect(screen.getByRole("table").closest("[aria-busy='true']")).toHaveClass("opacity-50");
  });

  describe("when the window moves and the headcount is asked on its own", () => {
    const JULY = { from: "2026-07-01", to: "2026-07-31" };
    const AUGUST = { from: "2026-08-01", to: "2026-08-31" };

    /** July's list is full and leaves people out; August's headcount never arrives. */
    function serveMonths(august: PersonUsageRow[]) {
      vi.mocked(apiClient.get).mockImplementation((_path: string, options?: unknown) => {
        const { params } = options as { params: Record<string, string> };
        const isJuly = params.from === JULY.from;
        if (params.group_by === "user")
          return Promise.resolve({ by_user: isJuly ? FULL_LIST : august });
        return isJuly
          ? Promise.resolve({ active_users: { active: 130, total_members: 130 } })
          : new Promise(() => {});
      });
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      return function at(month: typeof JULY) {
        return (
          <QueryClientProvider client={client}>
            <SpendByPerson period={customPeriod(month.from, month.to)} />
          </QueryClientProvider>
        );
      };
    }

    it("marks the line about people not listed until its own answer is there", async () => {
      const at = serveMonths([{ ...PEOPLE[0]!, user_id: "new" }, ...FULL_LIST.slice(1)]);
      const view = render(at(JULY));
      const line = await screen.findByText("pages.runs.peopleNotListed");
      expect(line.closest("[aria-busy='true']")).toBeNull();

      view.rerender(at(AUGUST));

      expect(await screen.findByText("Katarzyna Nowak")).toBeInTheDocument();
      expect(
        screen.getByText("pages.runs.peopleNotListed").closest("[aria-busy='true']"),
      ).not.toBeNull();
    });

    it("neither waits for a headcount it does not ask for nor repeats the last one", async () => {
      const at = serveMonths(PEOPLE);
      const view = render(at(AUGUST));
      await screen.findByText("Katarzyna Nowak");
      view.rerender(at(JULY));
      await screen.findByText("pages.runs.peopleNotListed");

      view.rerender(at(AUGUST));

      expect(screen.getByText("Katarzyna Nowak").closest("[aria-busy='true']")).toBeNull();
      expect(screen.queryByText("pages.runs.peopleNotListed")).toBeNull();
    });
  });

  it("is absent for a caller without runs:view, and never asks who spent", async () => {
    // The refusal that is the point: not disabled, not a 403 after the fact - the
    // card is not rendered and the question is never put to the server.
    auth.can = holds("agents:view", "agents:run");
    serve(PEOPLE);

    const { container } = render(
      <SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />,
      { wrapper },
    );

    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByText("Katarzyna Nowak")).toBeNull();
    expect(usageCalls()).toHaveLength(0);
  });

  it("says the request failed rather than that nobody spent anything", async () => {
    // The empty-state trap on a page about money: a 502 and a quiet month are the
    // same pixels unless the card keeps them apart.
    vi.mocked(apiClient.get).mockRejectedValue(new Error("502"));

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, { wrapper });

    expect(await screen.findByText("pages.runs.whoIsSpendingCouldNotBeRead")).toBeVisible();
    expect(screen.queryByText("pages.runs.nobodyHasRunAnything")).toBeNull();

    // Retry re-asks rather than sitting on the stale failure.
    const before = usageCalls().length;
    await userEvent.click(screen.getByRole("button", { name: "pages.runs.tryAgain" }));
    await waitFor(() => expect(usageCalls().length).toBeGreaterThan(before));
  });

  it("says nobody has run anything when the window is genuinely empty", async () => {
    serve([]);

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} />, { wrapper });

    expect(await screen.findByText("pages.runs.nobodyHasRunAnything")).toBeVisible();
    expect(screen.queryByText("pages.runs.whoIsSpendingCouldNotBeRead")).toBeNull();
  });

  it("speaks only of the window when it is a group that ran nothing", async () => {
    serve([]);

    render(<SpendByPerson period={customPeriod("2026-07-08", "2026-08-07")} groupId="group-1" />, {
      wrapper,
    });

    expect(await screen.findByText("pages.runs.nobodyInGroupUsedAnAgent")).toBeVisible();
    expect(screen.queryByText("pages.runs.nobodyHasRunAnything")).toBeNull();
  });
});

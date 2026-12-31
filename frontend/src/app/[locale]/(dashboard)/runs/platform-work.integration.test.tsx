import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useSyncExternalStore, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RunsPage from "./page";
import { apiClient } from "@/lib/api-client";
import { takeOwnTraversal } from "@/lib/history-entries";
import type { AgentRun } from "@/types/runs";
import type { Permission } from "@/types/permissions";

/**
 * Platform work on Activity: left out until somebody shows it, and never silently.
 *
 * The server below keeps rows and applies the two rules the real one has, so a request
 * that forgets to say what the page shows draws the wrong rows here too. What is held
 * is that the list, the count on its tab, the line above it, the exported file and the
 * address all describe the same choice.
 */

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn(), raw: vi.fn() } };
});
vi.mock("@/lib/file-access", async (original) => ({
  ...(await original<typeof import("@/lib/file-access")>()),
  saveBlob: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  // Reads the address itself, so that a write to it and a step Back are both seen.
  useSearchParams: () =>
    new URLSearchParams(
      useSyncExternalStore(
        (changed) => {
          window.addEventListener("popstate", changed);
          return () => window.removeEventListener("popstate", changed);
        },
        () => window.location.search,
      ),
    ),
  usePathname: () => "/runs",
}));

/** A run known by what it was asked, which is the text its row shows. */
function run(id: string, overrides: Partial<AgentRun> = {}): AgentRun {
  return {
    id,
    preview: id,
    agent_id: "agent-1",
    agent_version_id: null,
    user_id: null,
    surface: "web",
    surface_name: "web",
    status: "completed",
    model_label: null,
    input_tokens: 0,
    output_tokens: 0,
    cost_usd: "0.100000",
    cost_is_partial: false,
    logfire_trace_id: null,
    error: null,
    started_at: "2026-08-04T09:00:00Z",
    ended_at: "2026-08-04T09:00:30Z",
    parent_run_id: null,
    subagent_task_id: null,
    modality: "text",
    voice_chain: null,
    down_rated: false,
    conversation_id: null,
    provider: null,
    ...overrides,
  };
}

const CHAT = run("Chat", { status: "failed" });
const WATCH = run("Watch", { surface: "proactive", surface_name: "watch_check" });
const EMPTY_CHECK = run("Empty check", {
  surface: "proactive",
  surface_name: "watch_check",
  found_nothing: true,
  cost_usd: "0.010000",
});
const LOOK = run("Nightly look", {
  surface: "proactive",
  surface_name: "platform_work",
  cost_usd: "0.300000",
});
const FOLLOW_UP = run("Follow-up", {
  surface: "follow_ups",
  surface_name: "follow_ups",
  cost_usd: "0.120000",
});
const PARKED = run("Memory change", {
  surface: "proactive",
  surface_name: "platform_work",
  status: "awaiting_approval",
});
const PLATFORM_WORK = new Set([EMPTY_CHECK.id, LOOK.id, FOLLOW_UP.id]);
/** What each source holds of these runs. */
const SOURCES: Record<string, Set<string>> = {
  platform_work: PLATFORM_WORK,
  conversation: new Set([CHAT.id, WATCH.id]),
  person: new Set([CHAT.id]),
};

/** Which of the platform's jobs each of its runs was. */
const KINDS: Record<string, string> = {
  [EMPTY_CHECK.id]: "watch_check",
  [LOOK.id]: "daily_briefing",
  [FOLLOW_UP.id]: "follow_ups",
};

const LEFT_OUT = "Platform work and watch checks that found nothing are left out";
const INCLUDED = "Platform work and watch checks that found nothing are included. Leave them out.";

/** How many rows the server answers with where the page names no number of its own. */
const PAGE_SIZE = 50;

/** `GET /runs` over `rows`: the filters these specs use, a page, and what was left out. */
function listed(rows: AgentRun[], asked: Record<string, string>) {
  const matching = rows.filter(
    (row) =>
      (!asked.agent_id || row.agent_id === asked.agent_id) &&
      (!asked.surface || [row.surface, row.surface_name].includes(asked.surface)) &&
      (!asked.status || asked.status.split(",").includes(row.status)) &&
      (!asked.source || SOURCES[asked.source]!.has(row.id)) &&
      (!asked.platform_work_kind || KINDS[row.id] === asked.platform_work_kind),
  );
  const leftOut =
    asked.include_background === "false" ? matching.filter((row) => PLATFORM_WORK.has(row.id)) : [];
  const kept = matching.filter((row) => !leftOut.includes(row));
  const from = Number(asked.skip ?? 0);
  return {
    items: kept.slice(from, from + PAGE_SIZE),
    total: kept.length,
    background_left_out:
      asked.include_background === "false"
        ? {
            run_count: leftOut.length,
            cost_usd: leftOut.reduce((sum, row) => sum + Number(row.cost_usd), 0).toFixed(6),
            partial_run_count: leftOut.filter((row) => row.cost_is_partial).length,
          }
        : null,
  };
}

function serve(rows: AgentRun[], permissions: Permission[] = ["runs:view"]) {
  vi.mocked(apiClient.get).mockImplementation((path, options) => {
    const asked = (options?.params ?? {}) as Record<string, string>;
    if (path === "/runs") return Promise.resolve(listed(rows, asked));
    const one = rows.find((row) => path === `/runs/${row.id}`);
    if (one) return Promise.resolve(one);
    if (path === "/me/permissions")
      return Promise.resolve({
        organization_id: "o1",
        role: "operator",
        is_app_admin: false,
        permissions: permissions.map((permission) => ({ permission, scope: "all" })),
      });
    if (path === "/spend")
      return Promise.resolve({
        from_date: "2026-07-01T00:00:00Z",
        to_date: "2026-07-31T23:59:59Z",
        month_to_date_usd: "0.00",
        by_agent: [],
        by_provider: [],
        by_key: [],
        by_day: [],
        cache_by_agent_model: [],
      });
    return Promise.resolve({ items: [], total: 0 });
  });
  vi.mocked(apiClient.raw).mockResolvedValue(new Response("run_id\n"));
}

/** Arrive with this query string, as a pasted link or a reload would. */
function arriveAt(query: string) {
  window.history.replaceState({}, "", `/runs${query ? `?${query}` : ""}`);
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

/** The page at `query`, once its list has an answer. */
async function open(query = "") {
  arriveAt(query);
  render(<RunsPage />, { wrapper });
  await waitFor(() => expect(screen.queryByRole("status")).toBeNull());
}

const address = () => Object.fromEntries(new URL(window.location.href).searchParams);
const rowNames = () =>
  [CHAT, WATCH, EMPTY_CHECK, LOOK, FOLLOW_UP]
    .map((row) => row.id)
    .filter((name) => screen.queryAllByTitle(name).length > 0);
const badge = () => screen.getByRole("tab", { name: /^Runs/ }).textContent;
const line = () => screen.queryByText(/^Platform work and watch checks /)?.textContent ?? null;

/** Pick one of a filter's options; the filters stay open for the next one. */
async function choose(filter: string, name: string) {
  const picker = () => screen.queryByRole("combobox", { name: filter });
  if (picker() === null) await userEvent.click(screen.getByRole("button", { name: /^Filters/ }));
  await userEvent.click(picker()!);
  await userEvent.click(await screen.findByRole("option", { name }));
}
const chooseSurface = (name: string) => choose("Filter by surface", name);

/** What the list was last asked. */
const asked = () =>
  vi
    .mocked(apiClient.get)
    .mock.calls.filter(([path]) => path === "/runs")
    .at(-1)?.[1]?.params;

/** Every later answer of the list waits for the function this returns. */
function holdTheList() {
  const answer = vi.mocked(apiClient.get).getMockImplementation()!;
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  vi.mocked(apiClient.get).mockImplementation(async (path, options) => {
    if (path === "/runs") await held;
    return answer(path, options);
  });
  return release;
}

beforeEach(() => {
  // A step Back is taken by the unsaved-changes guard, which only the layout mounts.
  takeOwnTraversal();
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.raw).mockReset();
  serve([CHAT, WATCH, EMPTY_CHECK, LOOK, FOLLOW_UP]);
});

describe("platform work on Activity", () => {
  it.each([
    ["", ["Chat", "Watch"], `${LEFT_OUT}: 3 runs, $0.43. Show them.`],
    ["background=nonsense", ["Chat", "Watch"], `${LEFT_OUT}: 3 runs, $0.43. Show them.`],
    ["background=show", ["Chat", "Watch", "Empty check", "Nightly look", "Follow-up"], INCLUDED],
    // A surface that records it shows it, or the choice would open an empty list.
    ["surface=proactive", ["Watch", "Empty check", "Nightly look"], INCLUDED],
    ["surface=proactive&background=hide", ["Watch"], `${LEFT_OUT}: 2 runs, $0.31. Show them.`],
    ["surface=watch_check", ["Watch", "Empty check"], INCLUDED],
    ["surface=watch_check&background=hide", ["Watch"], `${LEFT_OUT}: 1 run, $0.01. Show them.`],
    ["surface=follow_ups", ["Follow-up"], null],
    ["surface=follow_ups&background=hide", ["Follow-up"], null],
    ["source=platform_work", ["Empty check", "Nightly look", "Follow-up"], null],
    ["source=platform_work&background=hide", ["Empty check", "Nightly look", "Follow-up"], null],
    ["source=platform_work&work=watch_check", ["Empty check"], null],
    ["work=daily_briefing", ["Nightly look"], null],
    // Where the list cannot hold any, there is nothing to say and nothing to choose.
    ["surface=web", ["Chat"], null],
    ["source=conversation", ["Chat", "Watch"], null],
    ["source=conversation&background=show", ["Chat", "Watch"], null],
    ["source=person", ["Chat"], null],
    ["status=failed", ["Chat"], null],
  ])("opens ?%s on %j and says %j", async (query, names, said) => {
    await open(query);

    await waitFor(() => expect(rowNames()).toEqual(names));
    expect(line()).toBe(said);
    // The number on the tab counts the rows under it, whatever narrowed them.
    expect(badge()).toBe(`Runs${names.length}`);
  });

  it("tells a watch's check that found nothing from one that did", async () => {
    await open("surface=watch_check");

    const marked = (await screen.findAllByRole("row")).filter((row) =>
      within(row).queryByText("Nothing new"),
    );

    expect(marked).toHaveLength(1);
    expect(within(marked[0]!).getAllByTitle("Empty check")).not.toHaveLength(0);
  });

  it("marks the cost left out as a floor when a model behind it had no price", async () => {
    serve([CHAT, LOOK, { ...FOLLOW_UP, cost_is_partial: true }]);
    await open();

    await waitFor(() => expect(line()).toBe(`${LEFT_OUT}: 2 runs, $0.42+. Show them.`));
  });

  it("says why a piece of it is listed all the same while that waits for approval", async () => {
    const WHY = "Platform work that waits for approval stays in the list.";
    const waitsInChat = { ...CHAT, status: "awaiting_approval" as const };
    serve([waitsInChat, LOOK]);
    await open();
    await waitFor(() => expect(line()).toBe(`${LEFT_OUT}: 1 run, $0.30. Show them.`));
    cleanup();

    serve([CHAT, LOOK, PARKED]);
    await open();
    await waitFor(() => expect(line()).toBe(`${LEFT_OUT}: 1 run, $0.30. Show them. ${WHY}`));
    expect(screen.getAllByTitle(PARKED.id)).not.toHaveLength(0);

    await userEvent.click(screen.getByRole("button", { name: "Show them" }));
    await waitFor(() => expect(rowNames()).toContain("Nightly look"));
    expect(line()).toBe(INCLUDED);
  });

  it("is shown and left out again in place, in the address, and without losing the focus", async () => {
    await open();

    const toggle = await screen.findByRole("button", { name: "Show them" });
    await userEvent.click(toggle);

    await waitFor(() => expect(rowNames()).toContain("Nightly look"));
    expect(address()).toEqual({ background: "show" });
    expect(badge()).toBe("Runs5");
    expect(toggle).toHaveAccessibleName("Leave them out");
    expect(toggle).toHaveAccessibleDescription(/are included\. Leave them out/);
    expect(toggle).toHaveFocus();

    await userEvent.keyboard("{Enter}");

    await waitFor(() => expect(rowNames()).not.toContain("Nightly look"));
    expect(address()).toEqual({});
    expect(badge()).toBe("Runs2");
    expect(toggle).toHaveAccessibleName("Show them");
    expect(toggle).toHaveFocus();
  });

  it("holds beyond the surface it was made on, whatever that surface shows by itself", async () => {
    await open("surface=proactive");

    await userEvent.click(await screen.findByRole("button", { name: "Leave them out" }));
    await waitFor(() => expect(rowNames()).toEqual(["Watch"]));
    expect(address()).toEqual({ surface: "proactive", background: "hide" });

    await userEvent.click(screen.getByRole("button", { name: "Show them" }));
    await waitFor(() => expect(rowNames()).toEqual(["Watch", "Empty check", "Nightly look"]));
    expect(address()).toEqual({ surface: "proactive", background: "show" });

    await chooseSurface("Any surface");
    await waitFor(() => expect(rowNames()).toHaveLength(5));
    expect(address()).toEqual({ background: "show" });
  });

  it("follows a surface chosen in the filters until somebody chooses otherwise", async () => {
    await open();

    await chooseSurface("Watch check");
    await waitFor(() => expect(rowNames()).toEqual(["Watch", "Empty check"]));
    expect(line()).toBe(INCLUDED);
    expect(address()).toEqual({ surface: "watch_check" });

    await chooseSurface("Any surface");
    await waitFor(() => expect(rowNames()).toEqual(["Chat", "Watch"]));
    expect(address()).toEqual({});
  });

  it("is listed alone when it is the source chosen", async () => {
    await open();

    await choose("Filter by source", "Platform work");

    await waitFor(() => expect(rowNames()).toEqual(["Empty check", "Nightly look", "Follow-up"]));
    expect(asked()).not.toHaveProperty("include_background");
    expect(line()).toBeNull();
    expect(address()).toEqual({ source: "platform_work" });
  });

  it("names the one kind it is narrowed to beside the filters, and takes that off there", async () => {
    await open("source=platform_work&work=follow_ups&period=7d");
    expect(rowNames()).toEqual(["Follow-up"]);

    await userEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    await waitFor(() => expect(apiClient.raw).toHaveBeenCalled());
    expect(vi.mocked(apiClient.raw).mock.calls[0]?.[1]).toMatchObject({
      params: { source: "platform_work", platform_work_kind: "follow_ups" },
    });

    await userEvent.click(screen.getByRole("button", { name: "Remove the filter Follow-ups" }));

    await waitFor(() => expect(rowNames()).toEqual(["Empty check", "Nightly look", "Follow-up"]));
    expect(address()).toEqual({ source: "platform_work", period: "7d" });
    expect(screen.getByRole("button", { name: /^Filters/ })).toHaveFocus();
    expect(screen.queryByRole("button", { name: /^Remove the filter/ })).toBeNull();
  });

  it("is left out again on a page whose link showed it", async () => {
    await open("background=show");

    await userEvent.click(await screen.findByRole("button", { name: "Leave them out" }));

    await waitFor(() => expect(rowNames()).toEqual(["Chat", "Watch"]));
    expect(address()).toEqual({});
  });

  it.each([
    ["", "Show them", INCLUDED, { background: "show" }],
    ["background=show", "Leave them out", `${LEFT_OUT}: 3 runs, $0.43. Show them.`, {}],
  ])("stays as chosen beside an open run once that run is closed, from ?%s", async (...row) => {
    const [query, press, said, kept] = row;
    await open(query);
    await userEvent.click((await screen.findAllByTitle("Chat"))[0]!);
    expect(await screen.findByRole("complementary", { name: "Run detail" })).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: press }));
    await waitFor(() => expect(line()).toBe(said));
    await userEvent.click(screen.getByRole("button", { name: "Close the run detail" }));

    await waitFor(() => expect(address()).toEqual(kept));
    expect(screen.queryByRole("complementary", { name: "Run detail" })).toBeNull();
    expect(line()).toBe(said);
  });

  it("leaves the filters chosen beside an open run once that run is closed", async () => {
    serve([CHAT, { ...WATCH, agent_id: "agent-2" }], ["runs:view", "agents:view"]);
    const answer = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation(async (path, options) =>
      path === "/agents"
        ? { items: [{ id: "agent-2", name: "Scout", slug: "scout" }], total: 1 }
        : answer(path, options),
    );
    await open();
    await userEvent.click((await screen.findAllByTitle("Chat"))[0]!);
    expect(await screen.findByRole("complementary", { name: "Run detail" })).toBeVisible();

    await choose("Filter by agent", "Scout");
    await chooseSurface("Watch check");
    await userEvent.click(screen.getByRole("button", { name: "Close the run detail" }));

    await waitFor(() => expect(address()).toEqual({ agent: "agent-2", surface: "watch_check" }));
    await waitFor(() => expect(rowNames()).toEqual(["Watch"]));
    expect(asked()).toMatchObject({ agent_id: "agent-2", surface: "watch_check" });
  });

  it("says nothing about a list it has no answer for yet", async () => {
    const release = holdTheList();
    arriveAt("");
    render(<RunsPage />, { wrapper });

    await waitFor(() => expect(asked()).toMatchObject({ include_background: "false" }));
    expect(line()).toBeNull();

    release();
    await waitFor(() => expect(line()).toBe(`${LEFT_OUT}: 3 runs, $0.43. Show them.`));
  });

  it("does without the figures until the answer to a press brings them", async () => {
    await open("surface=proactive");
    const toggle = await screen.findByRole("button", { name: "Leave them out" });
    const release = holdTheList();

    await userEvent.click(toggle);

    expect(line()).toBe(`${LEFT_OUT}. Show them.`);
    expect(toggle).toHaveFocus();

    release();
    await waitFor(() => expect(line()).toBe(`${LEFT_OUT}: 2 runs, $0.31. Show them.`));
    expect(toggle).toHaveFocus();
  });

  it("keeps the pressed button when there was nothing to leave out", async () => {
    serve([CHAT]);
    await open("background=show");

    const toggle = await screen.findByRole("button", { name: "Leave them out" });
    await userEvent.click(toggle);

    await waitFor(() => expect(asked()).toMatchObject({ include_background: "false" }));
    expect(line()).toBe(`${LEFT_OUT}. Show them.`);
    expect(toggle).toHaveFocus();
  });

  it("keeps the way back when the list it asked for cannot be read", async () => {
    await open("background=show");
    const toggle = await screen.findByRole("button", { name: "Leave them out" });
    vi.mocked(apiClient.get).mockRejectedValue(new Error("no connection"));

    await userEvent.click(toggle);

    expect(await screen.findByText("Run history could not be read")).toBeVisible();
    expect(line()).toBe(`${LEFT_OUT}. Show them.`);
    expect(toggle).toHaveFocus();
  });

  it("stays as chosen when the filters are cleared and when the period changes", async () => {
    await open("background=show&status=failed");
    await waitFor(() => expect(rowNames()).toEqual(["Chat"]));

    await userEvent.click(screen.getByRole("button", { name: /^Filters/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Filter by status" }));
    await userEvent.click(await screen.findByRole("option", { name: "Any status" }));
    await waitFor(() => expect(rowNames()).toHaveLength(5));
    expect(address()).toEqual({ background: "show" });
    await userEvent.keyboard("{Escape}");

    await userEvent.click(screen.getByRole("button", { name: "Period" }));
    await userEvent.click(await screen.findByRole("button", { name: "Last 7 days" }));
    expect(address()).toEqual({ background: "show", period: "7d" });
    expect(line()).toBe(INCLUDED);
  });

  it("starts from the first page when the choice changes what is listed", async () => {
    const many = Array.from({ length: PAGE_SIZE + 5 }, (_, index) => run(`Chat ${index}`));
    serve([...many, LOOK]);
    await open();

    await userEvent.click(await screen.findByRole("button", { name: "Next page" }));
    expect(await screen.findByText("51–55 of 55")).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Show them" }));
    expect(await screen.findByText("1–50 of 56")).toBeVisible();
  });

  it.each([
    ["with no filter", ""],
    ["behind a filter that matches it", "status=completed"],
  ])("does not call a list empty that holds only what it leaves out, %s", async (_, query) => {
    serve([LOOK, FOLLOW_UP]);
    await open(query);

    expect(await screen.findByText("Only platform work ran here")).toBeVisible();
    expect(
      screen.getByText(
        "This list leaves out what the platform does for people on its own and watch checks that found nothing. Nothing else matches.",
      ),
    ).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Show platform work" }));

    await waitFor(() => expect(rowNames()).toEqual(["Nightly look", "Follow-up"]));
    // The button that was pressed is gone, so its focus goes to the one that undoes it.
    expect(screen.getByRole("button", { name: "Leave them out" })).toHaveFocus();
  });

  it("waits for the rows that were asked for instead of offering them again", async () => {
    serve([LOOK, FOLLOW_UP]);
    await open();
    const release = holdTheList();

    await userEvent.click(await screen.findByRole("button", { name: "Show platform work" }));

    expect(line()).toBe(INCLUDED);
    expect(screen.queryByText("Only platform work ran here")).toBeNull();
    expect(screen.getByRole("status")).toBeVisible();

    release();
    await waitFor(() => expect(rowNames()).toEqual(["Nightly look", "Follow-up"]));
  });

  it("calls a list empty when nothing was left out of it", async () => {
    serve([]);
    await open();

    expect(await screen.findByText("No runs in this window")).toBeVisible();
    expect(line()).toBeNull();
  });

  it("puts in the file what is on the screen", async () => {
    const exported = () =>
      (vi.mocked(apiClient.raw).mock.calls.at(-1)?.[1] as { params: Record<string, string> })
        .params;
    await open();

    await userEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    await waitFor(() => expect(apiClient.raw).toHaveBeenCalledTimes(1));
    expect(exported().include_background).toBe("false");

    await userEvent.click(await screen.findByRole("button", { name: "Show them" }));
    await userEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    await waitFor(() => expect(apiClient.raw).toHaveBeenCalledTimes(2));
    expect(exported()).not.toHaveProperty("include_background");
  });

  it("opens one run by its link even while the list leaves it out", async () => {
    await open("run=Nightly look");

    expect(await screen.findByRole("complementary", { name: "Run detail" })).toBeVisible();
    expect(vi.mocked(apiClient.get).mock.calls.map(([path]) => path)).toContain(
      "/runs/Nightly look",
    );
  });

  it("follows a person's name in Spend, a link from this page to itself", async () => {
    arriveAt("tab=spend&by=person&period=7d");
    const view = render(<RunsPage />, { wrapper });
    expect(await screen.findByRole("tab", { name: /^Spend/, selected: true })).toBeVisible();

    arriveAt("person=u1&background=show&period=2026-07-01..2026-07-31");
    view.rerender(<RunsPage />);

    await waitFor(() =>
      expect(asked()).toMatchObject({
        user_id: "u1",
        started_from: "2026-07-01T00:00:00.000Z",
        started_to: "2026-07-31T23:59:59.999Z",
      }),
    );
    expect(asked()).not.toHaveProperty("include_background");
    expect(screen.getByRole("tab", { name: /^Runs/, selected: true })).toBeVisible();
  });

  it("takes an agent and its version from the address together", async () => {
    arriveAt("agent=a1&version=v1");
    const view = render(<RunsPage />, { wrapper });
    await waitFor(() => expect(asked()).toMatchObject({ agent_version_id: "v1" }));

    arriveAt("");
    view.rerender(<RunsPage />);
    await waitFor(() => expect(asked()).not.toHaveProperty("agent_id"));
    expect(asked()).not.toHaveProperty("agent_version_id");

    arriveAt("agent=a2&version=v2");
    view.rerender(<RunsPage />);
    await waitFor(() => expect(asked()).toMatchObject({ agent_id: "a2", agent_version_id: "v2" }));
    expect(address()).toEqual({ agent: "a2", version: "v2" });

    arriveAt("agent=a3");
    view.rerender(<RunsPage />);
    await waitFor(() => expect(asked()).toMatchObject({ agent_id: "a3" }));
    expect(asked()).not.toHaveProperty("agent_version_id");
  });

  it("asks nothing and offers nothing to a reader who may not see runs", async () => {
    serve([CHAT, LOOK], []);
    await open("background=show");

    expect(await screen.findByText("No access to run activity")).toBeVisible();
    expect(line()).toBeNull();
    expect(vi.mocked(apiClient.get).mock.calls.map(([path]) => path)).not.toContain("/runs");
  });
});

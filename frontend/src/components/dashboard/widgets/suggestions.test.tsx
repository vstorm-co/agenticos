import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SuggestionsWidget } from "./suggestions";

/**
 * The briefing on the dashboard (#2301): what cannot wait first, a few cards and
 * the rest a link away in the inbox, and why there are none when there are not.
 */

const state = vi.hoisted(() => ({
  day: null as { summary: string | null; items: { key: string }[] } | null,
  dayError: null as Error | null,
  dayLoading: false,
  refetchDay: vi.fn(),
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
  suggestions: [] as { id: string; urgent?: boolean }[],
  org: {} as { proactive_enabled?: boolean; proactive_watches_enabled?: boolean },
  shown: [] as { id: string }[],
  manages: false,
}));

vi.mock("@/hooks", () => ({
  useOrganizations: () => ({ activeOrg: state.org }),
  usePermissions: () => ({ can: () => state.manages }),
}));
vi.mock("@/hooks/use-your-day", () => ({
  useYourDay: () => ({
    entry: state.day,
    isLoading: state.dayLoading,
    error: state.dayError,
    refetch: state.refetchDay,
  }),
}));
vi.mock("@/hooks/use-suggestions", () => ({
  useSuggestions: () => ({
    suggestions: state.suggestions,
    isLoading: state.isLoading,
    error: state.error,
    refetch: state.refetch,
  }),
}));
vi.mock("@/components/inbox/suggestion-rows", () => ({
  SuggestionRows: ({ items, dense }: { items: { id: string }[]; dense?: boolean }) => {
    state.shown = items;
    return <div data-testid="rows" data-dense={String(dense)} />;
  },
}));
vi.mock("../widget-frame", () => ({
  WidgetFrame: ({ title, children }: { title: string; children: React.ReactNode }) => (
    <section aria-label={title}>{children}</section>
  ),
}));

const props = {
  title: "Briefing",
  hint: "",
  period: "30d",
} as unknown as Parameters<typeof SuggestionsWidget>[0];

beforeEach(() => {
  state.day = null;
  state.dayError = null;
  state.dayLoading = false;
  state.refetchDay.mockReset();
  state.suggestions = [];
  state.isLoading = false;
  state.error = null;
  state.refetch.mockReset();
  state.org = {};
  state.shown = [];
  state.manages = false;
});

describe("SuggestionsWidget", () => {
  it.each(["Review one decision", null])("links to a day with no proposals (%s)", (summary) => {
    state.org = { proactive_enabled: true };
    state.day = { summary, items: [{ key: "approval" }] };
    render(<SuggestionsWidget {...props} />);
    const link = screen.getByRole("link", { name: /Your day/ });
    expect(link).toHaveAttribute("href", "/inbox#your-day");
    expect(link).toHaveTextContent(summary ?? "Show all (1)");
    expect(screen.queryByText("Nothing proposed yet")).not.toBeInTheDocument();
  });

  it("waits for the day before reporting that the briefing is empty", () => {
    state.dayLoading = true;
    render(<SuggestionsWidget {...props} />);
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
    expect(screen.queryByText("Nothing proposed yet")).not.toBeInTheDocument();
  });

  it("keeps urgent suggestions available while retrying the day", () => {
    state.suggestions = [{ id: "urgent", urgent: true }];
    state.dayError = new Error("offline");
    render(<SuggestionsWidget {...props} />);
    expect(state.shown.map((item) => item.id)).toEqual(["urgent"]);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.refetchDay).toHaveBeenCalledOnce();
    expect(state.refetch).not.toHaveBeenCalled();
  });

  it("waits for the briefing instead of reporting no proposals", () => {
    state.isLoading = true;
    render(<SuggestionsWidget {...props} />);
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
    expect(screen.queryByText("Nothing proposed yet")).not.toBeInTheDocument();
  });

  it("keeps a failed briefing distinct from an empty one and can retry", () => {
    state.error = new Error("offline");
    render(<SuggestionsWidget {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.refetch).toHaveBeenCalledOnce();
    expect(screen.queryByText("Nothing proposed yet")).not.toBeInTheDocument();
  });

  it("shows the inbox's own rows, tightened", () => {
    state.suggestions = [{ id: "s1" }];
    render(<SuggestionsWidget {...props} />);

    expect(screen.getByTestId("rows")).toHaveAttribute("data-dense", "true");
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("leads with what cannot wait and leaves the rest to the inbox", () => {
    state.suggestions = [
      { id: "a" },
      { id: "b" },
      { id: "c" },
      { id: "d" },
      { id: "e", urgent: true },
      { id: "f" },
    ];
    render(<SuggestionsWidget {...props} />);

    expect(state.shown.map((item) => item.id)).toEqual(["e", "a", "b", "c"]);
    expect(screen.getByRole("link", { name: "2 more in your inbox" })).toHaveAttribute(
      "href",
      "/inbox",
    );
  });

  it("says the organization has it off, when it does", () => {
    render(<SuggestionsWidget {...props} />);
    expect(screen.getByText("Your organization has proactivity off.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Turn on in settings" })).toBeNull();
  });

  it("offers to turn it on to whoever can", () => {
    state.manages = true;
    state.org = { id: "o1" } as typeof state.org;
    render(<SuggestionsWidget {...props} />);
    expect(screen.getByRole("link", { name: "Turn on in settings" })).toHaveAttribute(
      "href",
      "/orgs/o1/members?tab=proactivity",
    );
  });

  it.each([{ proactive_enabled: true }, { proactive_watches_enabled: true }])(
    "says what will arrive, where either kind is on (%o)",
    (org) => {
      state.org = org;
      render(<SuggestionsWidget {...props} />);
      expect(
        screen.getByText("Findings from your watches and the nightly suggestions appear here."),
      ).toBeInTheDocument();
    },
  );
});

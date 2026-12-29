import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SuggestionsWidget } from "./suggestions";

/**
 * The briefing on the dashboard (#2301): what cannot wait first, a few cards and
 * the rest a link away in the inbox, and why there are none when there are not.
 */

const state = vi.hoisted(() => ({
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
vi.mock("@/hooks/use-suggestions", () => ({
  useSuggestions: () => ({
    suggestions: state.suggestions,
    isLoading: state.isLoading,
    error: state.error,
    refetch: state.refetch,
  }),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => state.manages }),
}));
vi.mock("../waiting-rows", () => ({
  WaitingRows: ({ inbox, limit }: { inbox: { suggestions: { id: string }[] }; limit: number }) => {
    state.shown = inbox.suggestions;
    return <div data-testid="rows" data-limit={limit} />;
  },
}));

const props = {
  title: "Briefing",
  period: "30d",
} as unknown as Parameters<typeof SuggestionsWidget>[0];

beforeEach(() => {
  state.suggestions = [];
  state.isLoading = false;
  state.error = null;
  state.refetch.mockReset();
  state.org = {};
  state.shown = [];
  state.manages = false;
});

describe("SuggestionsWidget", () => {
  it("waits for the briefing instead of reporting no proposals", () => {
    state.isLoading = true;
    render(<SuggestionsWidget {...props} />);
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
    expect(screen.queryByText("No suggestions right now")).not.toBeInTheDocument();
  });

  it("keeps a failed briefing distinct from an empty one and can retry", () => {
    state.error = new Error("offline");
    render(<SuggestionsWidget {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(state.refetch).toHaveBeenCalledOnce();
    expect(screen.queryByText("No suggestions right now")).not.toBeInTheDocument();
  });

  it("shows a few rows and says how many there are when it holds back some", () => {
    state.suggestions = [{ id: "a" }, { id: "b" }];
    const { rerender } = render(<SuggestionsWidget {...props} seeAll="/inbox" />);
    expect(screen.getByTestId("rows")).toHaveAttribute("data-limit", "4");
    expect(screen.queryByText("2")).toBeNull();

    state.suggestions = ["a", "b", "c", "d", "e", "f"].map((id) => ({ id }));
    rerender(<SuggestionsWidget {...props} seeAll="/inbox" />);
    expect(state.shown).toHaveLength(6);
    expect(screen.getByText("6")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Inbox" })).toHaveAttribute("href", "/inbox");
  });

  it("offers nothing to a reader who cannot turn it on", () => {
    render(<SuggestionsWidget {...props} />);
    expect(screen.getByText("No suggestions right now")).toBeInTheDocument();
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
    "offers no settings where either kind is on (%o)",
    (org) => {
      state.org = org;
      render(<SuggestionsWidget {...props} />);
      expect(screen.getByText("No suggestions right now")).toBeInTheDocument();
    },
  );
});

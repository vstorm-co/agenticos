import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { UpcomingMeeting, UpcomingMeetings } from "@/lib/meetings-api";
import { UpcomingMeetingsWidget } from "./upcoming-meetings";

const state = vi.hoisted(() => ({
  loading: false,
  error: null as Error | null,
  upcoming: undefined as UpcomingMeetings | undefined,
  retry: vi.fn(),
}));

vi.mock("@/hooks/use-meetings", () => ({
  useUpcomingMeetings: () => ({
    isLoading: state.loading,
    error: state.error,
    upcoming: state.upcoming,
    refetch: state.retry,
  }),
}));

const props = {
  title: "Upcoming meetings",
  hint: "",
  period: { preset: "30d" as const, from: "2026-12-01", to: "2026-12-31" },
};

function call(key: string, changes: Partial<UpcomingMeeting> = {}): UpcomingMeeting {
  return {
    event_key: key,
    series_key: null,
    title: `Call ${key}`,
    platform: "google_meet",
    url: "https://meet.google.com/abc-defg-hij",
    starts_at: "2026-12-14T09:00:00Z",
    ends_at: "2026-12-14T09:30:00Z",
    attendees: [],
    one_on_one: false,
    declined: false,
    cancelled: false,
    rule_sends_bot: false,
    join: null,
    ...changes,
  };
}

function upcoming(
  items: UpcomingMeeting[],
  calendars = 1,
  errors: string[] = [],
): UpcomingMeetings {
  return { items, calendars, errors, incomplete: 0, settings: null };
}

beforeEach(() => {
  state.loading = false;
  state.error = null;
  state.upcoming = undefined;
  state.retry.mockReset();
});

it("shows a skeleton while the calendars are read", () => {
  state.loading = true;
  render(<UpcomingMeetingsWidget {...props} />);
  expect(screen.getByRole("status")).toBeInTheDocument();
});

it("offers a retry when the read failed", () => {
  state.error = new Error("down");
  render(<UpcomingMeetingsWidget {...props} />);
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.retry).toHaveBeenCalled();
});

it("asks for a calendar when none is connected", () => {
  state.upcoming = upcoming([], 0);
  render(<UpcomingMeetingsWidget {...props} />);
  expect(screen.getByText("No calendar connected")).toBeVisible();
});

it("says so when the week holds no calls", () => {
  state.upcoming = upcoming([]);
  render(<UpcomingMeetingsWidget {...props} />);
  expect(screen.getByText("No calls this week")).toBeVisible();
});

it("says the calendars could not be read rather than that they are empty", () => {
  state.upcoming = upcoming([], 1, ["Work: reconnect it to read its calendar"]);
  render(<UpcomingMeetingsWidget {...props} />);
  expect(screen.queryByText("No calls this week")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.retry).toHaveBeenCalled();
});

it("warns that calls may be missing when only some calendars were read", () => {
  state.upcoming = upcoming([call("a")], 2, ["Work: reconnect it to read its calendar"]);
  render(<UpcomingMeetingsWidget {...props} />);
  expect(screen.getByText("Call a")).toBeVisible();
  expect(screen.getByText(/Some of your calendars could not be read/)).toBeVisible();
});

it("names a partial read in the empty state too", () => {
  state.upcoming = upcoming([], 2, ["Work: reconnect it to read its calendar"]);
  render(<UpcomingMeetingsWidget {...props} />);
  expect(screen.getByText(/Some of your calendars could not be read/)).toBeVisible();
});

it("lists the next four calls and which of them get a bot", () => {
  state.upcoming = upcoming([
    call("a", { rule_sends_bot: true }),
    call("b", { rule_sends_bot: true, declined: true }),
    call("c", {
      title: null,
      join: {
        id: "j",
        event_key: "c",
        status: "scheduled",
        source: "manual",
        meeting_id: null,
        error: null,
      },
    }),
    call("d", {
      join: {
        id: "k",
        event_key: "d",
        status: "skipped",
        source: "manual",
        meeting_id: null,
        error: null,
      },
    }),
    call("e"),
  ]);
  render(<UpcomingMeetingsWidget {...props} />);

  expect(screen.getByText("Call a")).toBeVisible();
  expect(screen.getByText("Google Meet call")).toBeVisible();
  expect(screen.queryByText("Call e")).not.toBeInTheDocument();
  expect(screen.getAllByText("Bot joins")).toHaveLength(2);
  expect(screen.getAllByText("No bot")).toHaveLength(2);
});

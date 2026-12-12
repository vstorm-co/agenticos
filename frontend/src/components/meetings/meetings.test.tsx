import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  MeetingDetail,
  MeetingItem,
  Summary,
  TranscriptVersion,
  UpcomingMeeting,
} from "@/lib/meetings-api";
import { MeetingList } from "./meeting-list";
import { MeetingPage } from "./meeting-page";
import { SendBotDialog } from "./send-bot-dialog";
import { UpcomingCall } from "./upcoming-call";

const push = vi.fn();
const mutation = () => ({ mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false });
const state = vi.hoisted(() => ({
  meetings: [] as MeetingItem[],
  versions: [] as TranscriptVersion[],
  total: 0,
  loadMore: vi.fn(),
  detail: undefined as MeetingDetail | undefined,
  summary: undefined as Summary | undefined,
  live: false,
  actions: {} as Record<string, ReturnType<typeof mutation>>,
  sendBot: undefined as unknown as ReturnType<typeof mutation>,
  upcoming: {} as Record<string, ReturnType<typeof mutation>>,
  settings: null as null | { auto_join: string; agent_id: string | null; series_keys: string[] },
  save: undefined as unknown as ReturnType<typeof mutation>,
}));

vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push }) }));
vi.mock("@/hooks", () => ({ useAgents: () => ({ agents: [{ id: "a1", name: "Sales" }] }) }));
vi.mock("@/hooks/use-meetings", () => ({
  useMeetings: () => ({
    meetings: state.meetings,
    total: state.total,
    hasMore: state.meetings.length < state.total,
    loadMore: state.loadMore,
    isLoadingMore: false,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
  useMeeting: () => ({
    meeting: { data: state.detail, error: null, refetch: vi.fn() },
    transcript: {
      data: {
        version: 1,
        revision: 0,
        lines: [
          {
            seq: 1,
            source: "captions",
            speaker: "Ana",
            name: "Ana",
            text: "Ship on Friday",
            spoken_at: "2026-12-12T10:00:00Z",
          },
        ],
      },
    },
    chat: {
      data: [
        {
          seq: 1,
          sender: "Bo",
          text: "@Sales what is the deadline?",
          said_at: "2026-12-12T10:01:00Z",
          answer_status: "answered",
          reply: "Friday.",
          reply_sent: false,
          run_id: null,
        },
      ],
    },
    participants: {
      data: [
        { id: "p1", name: "Ana", email: "ana@example.com", user_id: "u1", source: "calendar" },
      ],
    },
    summary: { data: state.summary },
    live: state.live,
  }),
  useMeetingActions: () => state.actions,
  useTranscriptVersions: (_meeting: MeetingDetail, shown: number | null) => ({
    versions: state.versions,
    transcript: {
      data:
        shown === null
          ? undefined
          : {
              version: shown,
              revision: 0,
              lines: [
                {
                  seq: 1,
                  source: "stt",
                  speaker: "",
                  name: "",
                  text: "Ship on Friday, and the budget",
                  spoken_at: "2026-12-12T10:00:00Z",
                },
              ],
            },
    },
  }),
  useSendBot: () => state.sendBot,
  useUpcomingMeetings: () => state.upcoming,
  useCalendarSettings: () => ({ settings: state.settings, save: state.save }),
}));

const item: MeetingItem = {
  id: "m1",
  title: "Weekly sync",
  platform: "google_meet",
  status: "ended",
  project_id: null,
  series_id: null,
  transcript_lines: 12,
  created_at: "2026-12-12T09:00:00Z",
  joined_at: "2026-12-12T09:01:00Z",
  ended_at: "2026-12-12T09:30:00Z",
  owned: true,
};

const version = (number: number, origin: TranscriptVersion["origin"]): TranscriptVersion => ({
  number,
  origin,
  status: "ready",
  lines: 1,
  based_on: null,
  created_at: "2026-12-12T11:00:00Z",
});

const detail: MeetingDetail = {
  ...item,
  url: "https://meet.google.com/abc-defg-hij",
  guest_name: "Sales",
  captions_on: true,
  chat_notice_sent: true,
  records_audio: false,
  answers_chat: true,
  shows_avatar: true,
  final_status: null,
  current_version: 1,
  leave_reason: null,
  error: null,
  last_caption_at: null,
  stop_requested_at: null,
  revision: 0,
  current_summary: 1,
  audio_deleted_at: null,
  transcript_erased_at: null,
  summary_erased_at: null,
  records_erased_at: null,
  processing: false,
};

const summary: Summary = {
  number: 1,
  status: "ready",
  body: "The team agreed the release date.",
  decisions: ["Release on Friday"],
  tasks: [
    {
      id: "c1",
      title: "Write the release notes",
      details: "",
      assignee_name: "Ana",
      due_at: null,
      clear: true,
      state: "proposed",
      task_id: null,
    },
    {
      id: "c2",
      title: "Book the room",
      details: "",
      assignee_name: null,
      due_at: null,
      clear: false,
      state: "added",
      task_id: "t1",
    },
  ],
  error: null,
  created_at: "2026-12-12T09:31:00Z",
};

function call(changes: Partial<UpcomingMeeting> = {}): UpcomingMeeting {
  return {
    event_key: "e1",
    series_key: "s1",
    title: "Planning",
    platform: "teams",
    url: "https://teams.microsoft.com/l/meetup-join/x",
    starts_at: "2026-12-14T09:00:00Z",
    ends_at: "2026-12-14T09:30:00Z",
    attendees: ["ana@example.com", "bo@example.com"],
    one_on_one: true,
    declined: false,
    rule_sends_bot: false,
    join: null,
    ...changes,
  };
}

beforeEach(() => {
  push.mockReset();
  state.meetings = [];
  state.total = 0;
  state.loadMore = vi.fn();
  state.detail = detail;
  state.summary = summary;
  state.live = false;
  state.actions = {
    leave: mutation(),
    add: mutation(),
    dismiss: mutation(),
    remove: mutation(),
    erase: mutation(),
    ask: mutation(),
    choose: mutation(),
  };
  state.versions = [];
  state.sendBot = mutation();
  state.upcoming = { send: mutation(), skip: mutation() };
  state.settings = { auto_join: "off", agent_id: null, series_keys: [] };
  state.save = mutation();
});

describe("the meeting list", () => {
  it("links each meeting to its page", () => {
    state.meetings = [item];
    render(<MeetingList />);
    expect(screen.getByRole("link", { name: /Weekly sync/ })).toHaveAttribute(
      "href",
      "/meetings/m1",
    );
    expect(screen.getByText("12 lines")).toBeVisible();
  });

  it("counts every meeting and loads the older ones on request", () => {
    state.meetings = [item];
    state.total = 51;
    render(<MeetingList />);

    expect(screen.getByText("51 meetings")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(state.loadMore).toHaveBeenCalled();
  });

  it("says how to start when there are none", () => {
    render(<MeetingList />);
    expect(screen.getByText("No meetings yet")).toBeVisible();
  });
});

describe("sending a bot", () => {
  it("sends the link once and opens the meeting it made", async () => {
    state.sendBot.mutateAsync.mockResolvedValue({ id: "m9" });
    const onClose = vi.fn();
    render(<SendBotDialog onClose={onClose} />);

    fireEvent.change(screen.getByLabelText(/Call link/), {
      target: { value: " https://meet.google.com/abc-defg-hij " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send bot" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/meetings/m9"));
    expect(state.sendBot.mutateAsync).toHaveBeenCalledWith({
      url: "https://meet.google.com/abc-defg-hij",
      agent_id: null,
      request_key: expect.any(String),
    });
    expect(onClose).toHaveBeenCalled();
  });
});

describe("a call on the calendar", () => {
  it("sends a bot to a call nothing is due for", () => {
    render(<UpcomingCall call={call()} />);
    fireEvent.click(screen.getByRole("button", { name: "Send bot" }));
    expect(state.upcoming.send!.mutateAsync).toHaveBeenCalledWith("e1");
  });

  it("skips a call the rule sends a bot to", () => {
    render(<UpcomingCall call={call({ rule_sends_bot: true })} />);
    expect(screen.getByText("Bot scheduled")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(state.upcoming.skip!.mutateAsync).toHaveBeenCalledWith("e1");
  });

  it("opens the meeting a sent bot made", () => {
    render(
      <UpcomingCall
        call={call({
          join: {
            id: "j1",
            event_key: "e1",
            status: "sent",
            source: "rule",
            meeting_id: "m1",
            error: null,
          },
        })}
      />,
    );
    expect(screen.getByRole("link", { name: "Open meeting" })).toHaveAttribute(
      "href",
      "/meetings/m1",
    );
  });

  it("follows a series when the rule sends bots to picked series", () => {
    state.settings = { auto_join: "selected", agent_id: null, series_keys: [] };
    render(<UpcomingCall call={call()} />);
    fireEvent.click(screen.getByRole("button", { name: "Follow series" }));
    expect(state.save.mutateAsync).toHaveBeenCalledWith({
      auto_join: "selected",
      agent_id: null,
      series_keys: ["s1"],
    });
  });
});

describe("the meeting page", () => {
  it("offers no versions when the call left one", () => {
    state.versions = [version(1, "live")];
    render(<MeetingPage id="m1" />);
    expect(screen.queryByLabelText("Transcript version")).not.toBeInTheDocument();
  });

  it("shows another version, and lets the owner make it the one read", async () => {
    state.versions = [version(1, "live"), version(2, "final")];
    state.actions.choose!.mutateAsync.mockResolvedValue({});
    render(<MeetingPage id="m1" />);

    const picker = screen.getByLabelText("Transcript version");
    expect(picker).toHaveValue("1");
    fireEvent.change(picker, { target: { value: "2" } });

    expect(screen.getByText("Ship on Friday, and the budget")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Read this version" }));
    await waitFor(() => expect(state.actions.choose!.mutateAsync).toHaveBeenCalledWith(2));
  });

  it("shows the summary, chat, transcript and people", () => {
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("The team agreed the release date.")).toBeVisible();
    expect(screen.getByText("Release on Friday")).toBeVisible();
    expect(screen.getByText("Friday.")).toBeVisible();
    expect(screen.getByText("The reply could not be posted in the call.")).toBeVisible();
    expect(screen.getByText("Ship on Friday")).toBeVisible();
    expect(screen.getByText("ana@example.com")).toBeVisible();
    expect(screen.getByText("Added")).toBeVisible();
  });

  it("says the summary is being written while the call's processing goes on", () => {
    state.summary = undefined;
    state.detail = { ...detail, current_summary: null, processing: true };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Writing the summary…")).toBeVisible();
  });

  it("says there is no summary once nothing is being written", () => {
    state.summary = undefined;
    state.detail = { ...detail, current_summary: null };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("No summary for this meeting.")).toBeVisible();
  });

  it("adds the clear action items to the task board", async () => {
    state.actions.add!.mutateAsync.mockResolvedValue([]);
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Add clear tasks" }));
    await waitFor(() => expect(state.actions.add!.mutateAsync).toHaveBeenCalledWith(["c1"]));
  });

  it("dismisses an action item", () => {
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(state.actions.dismiss!.mutate).toHaveBeenCalledWith("c1");
  });

  it("offers Leave while the bot is in the call", () => {
    state.detail = { ...detail, status: "in_call" };
    state.live = true;
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Leave call" }));
    expect(state.actions.leave!.mutateAsync).toHaveBeenCalled();
  });

  it("opens a chat about the meeting with the agent whose bot was there", async () => {
    state.actions.ask!.mutateAsync.mockResolvedValue({ conversation_id: "c9", agent_id: "a1" });
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Ask an agent" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/chat?id=c9&answerer=a1"));
  });

  it("leaves the agent to the chat when no bot's agent is known", async () => {
    state.actions.ask!.mutateAsync.mockResolvedValue({ conversation_id: "c9", agent_id: null });
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Ask an agent" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/chat?id=c9"));
  });

  it("deletes only the parts chosen, and keeps the meeting", async () => {
    state.actions.erase!.mutateAsync.mockResolvedValue(detail);
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    const submit = await screen.findByRole("button", { name: "Delete selected" });
    expect(submit).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: /Transcript and chat/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Summaries and action items/ }));
    fireEvent.click(submit);
    await waitFor(() =>
      expect(state.actions.erase!.mutateAsync).toHaveBeenCalledWith({
        audio: false,
        transcript: true,
        summary: true,
        records: false,
      }),
    );
    expect(push).not.toHaveBeenCalled();
  });

  it("deletes the whole meeting when everything is chosen, then returns to the list", async () => {
    state.actions.remove!.mutateAsync.mockResolvedValue(undefined);
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(await screen.findByRole("checkbox", { name: /Everything/ }));
    expect(screen.getByRole("checkbox", { name: /Recording/ })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Delete meeting" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/meetings"));
    expect(state.actions.erase!.mutateAsync).not.toHaveBeenCalled();
  });

  it("shows what was deleted, and offers it no more", async () => {
    state.detail = { ...detail, audio_deleted_at: "2026-12-12T11:00:00Z" };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Deleted")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    const recording = await screen.findByRole("checkbox", { name: /Recording/ });
    expect(recording).toBeDisabled();
    expect(screen.getByText("Already deleted")).toBeVisible();
  });

  it("says why nothing was deleted when the server refuses", async () => {
    state.actions.erase!.mutateAsync.mockRejectedValue(new Error("nope"));
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(await screen.findByRole("checkbox", { name: /Recording/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Recording/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Participants and attachments/ }));
    fireEvent.click(screen.getByRole("button", { name: "Delete selected" }));
    await waitFor(() =>
      expect(state.actions.erase!.mutateAsync).toHaveBeenCalledWith({
        audio: false,
        transcript: false,
        summary: false,
        records: true,
      }),
    );
    expect(screen.getByRole("dialog")).toBeVisible();
  });
});

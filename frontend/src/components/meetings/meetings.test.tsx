import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api-error";
import type {
  Correction,
  MeetingDetail,
  MeetingItem,
  Summary,
  SummaryVersion,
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
  follow: undefined as unknown as ReturnType<typeof mutation>,
  summaries: [] as SummaryVersion[],
  other: undefined as Summary | undefined,
  history: [] as Correction[],
  params: new URLSearchParams(),
  owner: {} as Record<string, unknown>,
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => state.params,
  usePathname: () => "/meetings",
}));

vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push }) }));
vi.mock("@/hooks/use-projects", () => ({
  useProjects: () => ({ projects: [{ id: "pr1", name: "Launch" }] }),
}));
vi.mock("@/hooks", () => ({
  useAgents: () => ({ agents: [{ id: "a1", name: "Sales", current_version_id: "v1" }] }),
}));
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
        {
          id: "p1",
          name: "Ana",
          speaker: "Ana",
          email: "ana@example.com",
          user_id: "u1",
          source: "calendar",
        },
        { id: "p2", name: "Cy", speaker: null, email: null, user_id: null, source: "calendar" },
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
  useSummaryVersions: (_meeting: MeetingDetail, shown: number | null) => ({
    summaries: state.summaries,
    summary: { data: shown === null ? undefined : state.other },
  }),
  useMeetingHistory: () => ({ data: state.history, error: null, refetch: vi.fn() }),
  useMeetingOwner: () => state.owner,
  useSendBot: () => state.sendBot,
  useUpcomingMeetings: () => state.upcoming,
  useCalendarSettings: () => ({
    settings: state.settings,
    save: state.save,
    follow: state.follow,
  }),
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
  final_error: null,
  audio_segments: 0,
  audio_gap_ms: 0,
  audio_deleted_at: null,
  transcript_erased_at: null,
  summary_erased_at: null,
  records_erased_at: null,
  processing: false,
  kept: { audio: true, transcript: true, summary: true, records: true },
};

const summary: Summary = {
  number: 1,
  origin: "assistant",
  status: "ready",
  preset: null,
  transcript_version: 1,
  based_on: null,
  held: null,
  body: "The team agreed the release date.",
  decisions: ["Release on Friday"],
  proposed_project_id: "pr1",
  tasks: [
    {
      id: "c1",
      title: "Write the release notes",
      details: "",
      assignee_name: "Ana",
      due_on: "2026-12-20",
      line_seq: 1,
      clear: true,
      state: "proposed",
      task_id: null,
      task_table_id: null,
    },
    {
      id: "c2",
      title: "Book the room",
      details: "",
      assignee_name: null,
      due_on: null,
      line_seq: null,
      clear: false,
      state: "added",
      task_id: "t1",
      task_table_id: "tb1",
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
    cancelled: false,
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
    transcribe: mutation(),
    chooseSummary: mutation(),
    resummarize: mutation(),
    editSummary: mutation(),
    correct: mutation(),
    nameSpeaker: mutation(),
    editTask: mutation(),
  };
  state.owner = {
    shares: { data: [] },
    proposal: {
      data: [{ user_id: "u2", email: "bo@example.com", full_name: "Bo", names: ["Bo"] }],
    },
    attachments: { data: [] },
    assistant: {
      data: {
        own: {
          preset: null,
          instructions: null,
          auto_add_tasks: null,
          post_to_conversation: null,
          notify: null,
          remember_decisions: null,
        },
        effective: {
          preset: "general",
          instructions: [],
          auto_add_tasks: true,
          post_to_conversation: true,
          notify: true,
          remember_decisions: false,
          sources: { auto_add_tasks: "series" },
        },
      },
    },
    change: mutation(),
    share: mutation(),
    unshare: mutation(),
    note: mutation(),
    detach: mutation(),
    configure: mutation(),
  };
  state.summaries = [summary];
  state.other = undefined;
  state.history = [];
  state.params = new URLSearchParams();
  state.versions = [];
  state.sendBot = mutation();
  state.upcoming = { send: mutation(), skip: mutation() };
  state.settings = { auto_join: "off", agent_id: null, series_keys: [] };
  state.save = mutation();
  state.follow = mutation();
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

  it("says what the bot will do in the call before it is sent", () => {
    render(<SendBotDialog onClose={vi.fn()} />);
    expect(screen.getByText(/A visible guest in the call, under the agent's name/)).toBeVisible();
  });

  it("keeps its key for the same link and takes a new one for another", async () => {
    state.sendBot.mutateAsync.mockRejectedValue(new Error("lost"));
    render(<SendBotDialog onClose={vi.fn()} />);
    const link = screen.getByLabelText(/Call link/);
    const keys = () => state.sendBot.mutateAsync.mock.calls.map(([body]) => body.request_key);

    fireEvent.change(link, { target: { value: "https://meet.google.com/abc-defg-hij" } });
    fireEvent.click(screen.getByRole("button", { name: "Send bot" }));
    await waitFor(() => expect(keys()).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: "Send bot" }));
    await waitFor(() => expect(keys()).toHaveLength(2));
    fireEvent.change(link, { target: { value: "https://meet.google.com/xyz-wxyz-xyz" } });
    fireEvent.click(screen.getByRole("button", { name: "Send bot" }));
    await waitFor(() => expect(keys()).toHaveLength(3));

    const [first, again, other] = keys();
    expect(again).toBe(first);
    expect(other).not.toBe(first);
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
    expect(state.follow.mutateAsync).toHaveBeenCalledWith({ seriesKey: "s1", follow: true });
  });

  it("offers no bot for a call its organizer cancelled", () => {
    render(<UpcomingCall call={call({ cancelled: true, rule_sends_bot: true })} />);
    expect(screen.getByText("Cancelled by the organizer")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Send bot" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Skip" })).not.toBeInTheDocument();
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
    // Heard, Ana is no longer only invited; Cy never was heard.
    expect(screen.getAllByText("Invited")).toHaveLength(1);
    expect(screen.getByText("Invited").closest("li")).toHaveTextContent("Cy");
    expect(screen.getByRole("link", { name: "Open on the board" })).toHaveAttribute(
      "href",
      "/tables/tb1",
    );
    // The promised day, whatever the reader's time zone.
    expect(screen.getByText(/Ana · due Dec 20, 2026/)).toBeVisible();
  });

  it("says when a task an item became was removed from the board", () => {
    state.summary = {
      ...summary,
      tasks: summary.tasks.map((task) => ({ ...task, task_id: null })),
    };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Removed from the board")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Open on the board" })).not.toBeInTheDocument();
  });

  it("says the summary is being written while the call's processing goes on", () => {
    state.summary = undefined;
    state.summaries = [];
    state.detail = { ...detail, current_summary: null, processing: true };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Writing the summary…")).toBeVisible();
  });

  it("says there is no summary once nothing is being written", () => {
    state.summary = undefined;
    state.summaries = [];
    state.detail = { ...detail, current_summary: null };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("No summary for this meeting.")).toBeVisible();
  });

  it("says why a summary did nothing on its own", () => {
    state.summary = { ...summary, held: "changed" };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText(/The meeting changed while this summary was written/)).toBeVisible();
  });

  it("lets the owner transcribe a recording again after the pass failed", async () => {
    state.detail = {
      ...detail,
      records_audio: true,
      final_status: "failed",
      final_error: "The provider did not answer.",
      audio_segments: 3,
    };
    state.actions.transcribe!.mutateAsync.mockResolvedValue(detail);
    render(<MeetingPage id="m1" />);
    expect(
      screen.getByText("The recording could not be transcribed: The provider did not answer."),
    ).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Transcribe again" }));
    await waitFor(() => expect(state.actions.transcribe!.mutateAsync).toHaveBeenCalled());
  });

  it("offers no new transcription once the recording is gone", () => {
    state.detail = {
      ...detail,
      records_audio: true,
      final_status: "unavailable",
      audio_segments: 3,
      audio_deleted_at: "2026-12-12T12:00:00Z",
    };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText(/The recording was not transcribed after the call/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Transcribe again" })).not.toBeInTheDocument();
  });

  it("shows the newest summary that failed, and asks for it again the same way", async () => {
    const failed: SummaryVersion = {
      ...summary,
      number: 2,
      status: "failed",
      preset: "sales",
      error: "The model did not answer.",
    };
    state.summaries = [summary, failed];
    state.actions.resummarize!.mutateAsync.mockResolvedValue(failed);
    render(<MeetingPage id="m1" />);

    expect(
      screen.getByText("The latest summary could not be written: The model did not answer."),
    ).toBeVisible();
    expect(screen.getByText("The team agreed the release date.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() =>
      expect(state.actions.resummarize!.mutateAsync).toHaveBeenCalledWith("sales"),
    );
  });

  it("shows why the first summary failed instead of saying there is none", () => {
    state.summary = undefined;
    state.detail = { ...detail, current_summary: null };
    state.summaries = [{ ...summary, status: "failed", error: "No model is configured." }];
    render(<MeetingPage id="m1" />);
    expect(
      screen.getByText("The latest summary could not be written: No model is configured."),
    ).toBeVisible();
    expect(screen.queryByText("No summary for this meeting.")).not.toBeInTheDocument();
  });

  it("compares another summary with the one read and lets the owner choose it", async () => {
    const second = { ...summary, number: 2, body: "A shorter account.", tasks: [] };
    state.summaries = [summary, second];
    state.other = second;
    state.actions.chooseSummary!.mutateAsync.mockResolvedValue(detail);
    render(<MeetingPage id="m1" />);

    expect(
      screen.getByText("Summary #2 is ready. It is not read until you choose it."),
    ).toBeVisible();
    fireEvent.change(screen.getByLabelText("Summary version"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Compare" }));
    expect(screen.getByText("The team agreed the release date.")).toBeVisible();
    expect(screen.getByText("A shorter account.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Read this summary" }));
    await waitFor(() => expect(state.actions.chooseSummary!.mutateAsync).toHaveBeenCalledWith(2));
  });

  it("asks for another summary in the way picked", async () => {
    state.actions.resummarize!.mutateAsync.mockResolvedValue(summary);
    render(<MeetingPage id="m1" />);
    fireEvent.change(screen.getByLabelText("How to summarize"), { target: { value: "project" } });
    fireEvent.click(screen.getByRole("button", { name: "Summarize again" }));
    await waitFor(() =>
      expect(state.actions.resummarize!.mutateAsync).toHaveBeenCalledWith("project"),
    );
  });

  it("keeps the owner's edit of the summary when the meeting changed meanwhile", async () => {
    state.actions.editSummary!.mutateAsync.mockRejectedValue(new ApiError(409, "Moved on"));
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Summary"), { target: { value: "Agreed Friday." } });
    fireEvent.change(screen.getByLabelText("Decisions, one a line"), {
      target: { value: "Release on Friday\n\n Freeze on Thursday " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(state.actions.editSummary!.mutateAsync).toHaveBeenCalledWith({
        body: "Agreed Friday.",
        decisions: ["Release on Friday", "Freeze on Thursday"],
      }),
    );
    expect(screen.getByLabelText("Summary")).toHaveValue("Agreed Friday.");
  });

  it("lets the owner correct a line and say who a speaker is", async () => {
    state.actions.correct!.mutateAsync.mockResolvedValue({});
    state.actions.nameSpeaker!.mutateAsync.mockResolvedValue({});
    render(<MeetingPage id="m1" />);

    fireEvent.click(screen.getByRole("button", { name: "Correct this line" }));
    fireEvent.change(screen.getByLabelText("Text"), { target: { value: "Ship on Monday" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(state.actions.correct!.mutateAsync).toHaveBeenCalledWith({
        seq: 1,
        change: { text: "Ship on Monday" },
      }),
    );

    fireEvent.click(await screen.findByRole("button", { name: "Who is this?" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Ana Ruiz" } });
    fireEvent.change(screen.getByLabelText(/E-mail/), { target: { value: "ana@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(state.actions.nameSpeaker!.mutateAsync).toHaveBeenCalledWith({
        speaker: "Ana",
        name: "Ana Ruiz",
        email: "ana@example.com",
      }),
    );
  });

  it("offers no correction while the transcript is still being written", () => {
    state.detail = { ...detail, processing: true };
    render(<MeetingPage id="m1" />);
    expect(screen.queryByRole("button", { name: "Correct this line" })).not.toBeInTheDocument();
  });

  it("opens on the line an action item was said in, and links back to it", () => {
    state.params = new URLSearchParams({ version: "1", line: "1" });
    render(<MeetingPage id="m1" />);
    const line = screen.getByText("Ship on Friday").closest("li");
    expect(line).toHaveAttribute("aria-current", "true");
    expect(screen.getByRole("link", { name: "Show in transcript" })).toHaveAttribute(
      "href",
      "/meetings/m1?line=1&version=1",
    );
  });

  it("says how long the recording a transcript was written from missed", () => {
    state.detail = { ...detail, audio_gap_ms: 130_000 };
    state.versions = [version(1, "live"), version(2, "final")];
    render(<MeetingPage id="m1" />);
    const gap = "For about 2 minutes of the call nothing was recorded";
    expect(screen.queryByText(new RegExp(gap))).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Transcript version"), { target: { value: "2" } });

    expect(screen.getByText(new RegExp(gap))).toBeVisible();
  });

  it("says when the line a link points at is gone", () => {
    state.params = new URLSearchParams({ line: "7" });
    render(<MeetingPage id="m1" />);
    expect(
      screen.getByText("The line this link points at is no longer in the transcript."),
    ).toBeVisible();
  });

  it("lists the corrections made to the meeting", () => {
    state.history = [
      {
        revision: 2,
        kind: "line",
        target: "1",
        before: { text: "Ship on Friday" },
        after: { text: "Ship on Monday" },
        user_id: "u1",
        created_at: "2026-12-12T12:00:00Z",
      },
    ];
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Line corrected")).toBeVisible();
    expect(screen.getByText("Ship on Friday → Ship on Monday")).toBeVisible();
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
    state.detail = {
      ...detail,
      audio_deleted_at: "2026-12-12T11:00:00Z",
      kept: { ...detail.kept, audio: false },
    };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Deleted")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    const recording = await screen.findByRole("checkbox", { name: /Recording/ });
    expect(recording).toBeDisabled();
    expect(screen.getByText("Already deleted")).toBeVisible();
  });

  it("offers a part made again after it was deleted for deleting again", async () => {
    state.detail = { ...detail, summary_erased_at: "2026-12-12T11:00:00Z" };
    render(<MeetingPage id="m1" />);
    expect(screen.queryByText("Deleted")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    const summaries = await screen.findByRole("checkbox", { name: /Summaries and action items/ });
    expect(summaries).toBeEnabled();
    expect(screen.queryByText("Already deleted")).not.toBeInTheDocument();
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

describe("what only the owner decides", () => {
  const owner = () => state.owner as Record<string, ReturnType<typeof mutation>>;

  it("accepts the project the assistant suggests", async () => {
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("The assistant suggests Launch")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Accept" }));
    await waitFor(() =>
      expect(owner().change!.mutateAsync).toHaveBeenCalledWith({
        project_id: "pr1",
        remember_project_for_series: false,
      }),
    );
  });

  it("takes a meeting out of its series and remembers a project for the series", async () => {
    state.detail = { ...detail, series_id: "s1" };
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("switch", { name: "Also for this series' later meetings" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Project" }), {
      target: { value: "pr1" },
    });
    await waitFor(() =>
      expect(owner().change!.mutateAsync).toHaveBeenCalledWith({
        project_id: "pr1",
        remember_project_for_series: true,
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Take out of series" }));
    await waitFor(() =>
      expect(owner().change!.mutateAsync).toHaveBeenCalledWith({ leave_series: true }),
    );
  });

  it("shares with someone recognized in the call and adds a note", async () => {
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Share" }));
    await waitFor(() => expect(owner().share!.mutateAsync).toHaveBeenCalledWith("u2"));

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Agenda" } });
    fireEvent.change(screen.getByLabelText("Note"), { target: { value: "1. Budget" } });
    fireEvent.click(screen.getByRole("button", { name: "Add note" }));
    await waitFor(() =>
      expect(owner().note!.mutateAsync).toHaveBeenCalledWith({
        title: "Agenda",
        text: "1. Budget",
      }),
    );
  });

  it("says where each assistant setting comes from and saves the meeting's own", async () => {
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Now: On, from the series")).toBeVisible();
    fireEvent.change(screen.getByLabelText("Notify me"), { target: { value: "off" } });
    fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() =>
      expect(owner().configure!.mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({ notify: false, auto_add_tasks: null }),
      ),
    );
  });

  it("corrects an action item before it is added", async () => {
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Edit item" }));
    fireEvent.change(screen.getByLabelText("Action item"), { target: { value: "Write notes" } });
    fireEvent.change(screen.getByLabelText("Who takes it on"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(state.actions.editTask!.mutateAsync).toHaveBeenCalledWith({
        candidateId: "c1",
        change: { title: "Write notes", assignee_name: "", due_on: "2026-12-20" },
      }),
    );
  });

  it("is not shown to someone who only reads the meeting", () => {
    state.detail = { ...detail, owned: false };
    render(<MeetingPage id="m1" />);
    expect(screen.queryByText("Notes for the assistant")).not.toBeInTheDocument();
  });
});

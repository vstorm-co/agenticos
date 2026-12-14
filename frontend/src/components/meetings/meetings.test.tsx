import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api-error";
import type {
  Correction,
  FileRemoval,
  MeetingAssistant,
  MeetingDetail,
  MeetingItem,
  MeetingReadiness,
  SinceLast,
  Summary,
  SummaryComparison,
  SummaryVersion,
  TranscriptVersion,
  UpcomingMeeting,
} from "@/lib/meetings-api";
import { useOrgStore } from "@/stores/org-store";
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
  refetch: vi.fn(),
  listError: null as Error | null,
  listLoading: false,
  meetingError: null as Error | null,
  historyError: null as Error | null,
  historyData: true,
  chat: undefined as unknown[] | null | undefined,
  participants: undefined as unknown[] | null | undefined,
  lines: undefined as unknown[] | undefined,
  noTranscript: false,
  readiness: undefined as MeetingReadiness | undefined,
  readinessError: null as Error | null,
  membersError: null as Error | null,
  fetchMembers: vi.fn(),
  canConfigure: true,
  readinessAsked: null as [string | null, string | null] | null,
  followed: undefined as FileRemoval | undefined,
  retryRemoval: undefined as unknown as ReturnType<typeof mutation>,
  comparison: undefined as SummaryComparison | undefined,
  comparisonError: null as Error | null,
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
  useMembers: () => ({
    members: [
      { user_id: "u3", email: "cy@example.com" },
      { user_id: "u4", email: "di@example.com", full_name: "Di" },
    ],
    error: state.membersError,
    fetchMembers: state.fetchMembers,
  }),
  usePermissions: () => ({ can: () => state.canConfigure }),
  useAgents: () => ({
    agents: [
      {
        id: "a0",
        slug: "agenticos",
        name: "AgenticOS",
        is_starter: true,
        current_version_id: "v0",
      },
      { id: "a1", slug: "sales", name: "Sales", current_version_id: "v1" },
    ],
  }),
}));
vi.mock("@/hooks/use-meetings", () => ({
  useMeetings: () => ({
    meetings: state.meetings,
    total: state.total,
    hasMore: state.meetings.length < state.total,
    loadMore: state.loadMore,
    isLoadingMore: false,
    isLoading: state.listLoading,
    error: state.listError,
    refetch: state.refetch,
  }),
  useMeeting: () => ({
    meeting: { data: state.detail, error: state.meetingError, refetch: state.refetch },
    transcript: {
      data: state.noTranscript
        ? undefined
        : {
            version: 1,
            revision: 0,
            lines: state.lines ?? [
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
      data:
        state.chat === null
          ? undefined
          : (state.chat ?? [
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
            ]),
    },
    participants: {
      data:
        state.participants === null
          ? undefined
          : (state.participants ?? [
              {
                id: "p1",
                name: "Ana",
                speaker: "Ana",
                email: "ana@example.com",
                user_id: "u1",
                source: "calendar",
              },
              {
                id: "p2",
                name: "Cy",
                speaker: null,
                email: null,
                user_id: null,
                source: "calendar",
              },
            ]),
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
  useSummaryComparison: () => ({ data: state.comparison, error: state.comparisonError }),
  useMeetingHistory: () => ({
    data: state.historyData ? state.history : undefined,
    error: state.historyError,
    refetch: state.refetch,
  }),
  useMeetingOwner: () => state.owner,
  useSendBot: () => state.sendBot,
  useFileRemoval: () => ({ data: state.followed }),
  useRetryFileRemoval: () => state.retryRemoval,
  useMeetingReadiness: (agentId: string | null, platform: string | null) => {
    state.readinessAsked = [agentId, platform];
    return {
      data: state.readiness,
      isError: Boolean(state.readinessError),
      error: state.readinessError,
      refetch: state.refetch,
    };
  },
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
  joined_as_account: false,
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
  file_removal: null,
};

const removal: FileRemoval = {
  id: "r1",
  meeting_id: "m1",
  whole: true,
  meeting_created_at: "2026-12-12T09:00:00Z",
  status: "removing",
  error: null,
  created_at: "2026-12-12T10:00:00Z",
  finished_at: null,
};

const summary: Summary = {
  number: 1,
  origin: "assistant",
  status: "ready",
  transcript_version: 1,
  based_on: null,
  held: null,
  deliveries: [],
  body: "The team agreed the release date.",
  decisions: ["Release on Friday"],
  decision_lines: [1],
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
  since_last: null,
};

/** Opens one of the meeting page's tabs, as a click on it does. */
function chooseMenu(name: string) {
  const more = screen.getAllByRole("button", { name: "More actions" });
  fireEvent.pointerDown(more[more.length - 1]!, { button: 0, ctrlKey: false });
  fireEvent.click(screen.getByRole("menuitem", { name }));
}

function openTab(name: RegExp) {
  fireEvent.mouseDown(screen.getByRole("tab", { name }), { button: 0 });
}

/** Opens the meeting page on one of its tabs, as `?tab=` names it. */
function onTab(tab: string) {
  state.params = new URLSearchParams({ tab });
}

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
  useOrgStore.setState({ activeOrgId: null });
  state.comparison = undefined;
  state.comparisonError = null;
  state.refetch = vi.fn();
  state.listError = null;
  state.listLoading = false;
  state.meetingError = null;
  state.historyError = null;
  state.historyData = true;
  state.chat = undefined;
  state.participants = undefined;
  state.lines = undefined;
  state.noTranscript = false;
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
    redeliver: mutation(),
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
        own: { instructions: null },
        effective: { instructions: ["Mention the budget"] },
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
  state.readiness = {
    ready: true,
    checks: [{ key: "join", status: "ok", code: "guest", limit: null }],
  };
  state.readinessAsked = null;
  state.readinessError = null;
  state.membersError = null;
  state.fetchMembers.mockClear();
  state.canConfigure = true;
  state.followed = undefined;
  state.retryRemoval = mutation();
  state.upcoming = { send: mutation(), skip: mutation() };
  state.settings = { auto_join: "off", agent_id: null, series_keys: [] };
  state.save = mutation();
  state.follow = mutation();
});

describe("the meeting list", () => {
  it("lists each meeting as a row of the console's tables, opening its page", () => {
    state.meetings = [item, { ...item, id: "m2", platform: "teams", owned: false }];
    render(<MeetingList />);
    expect(screen.getAllByRole("link", { name: "Open Weekly sync" })[0]).toHaveAttribute(
      "href",
      "/meetings/m1",
    );
    const [meet, teams] = screen.getAllByRole("row").slice(1);
    expect(meet).toHaveTextContent("Google Meet");
    expect(meet).toHaveTextContent("12");
    expect(meet).toHaveTextContent("29 min");
    expect(teams).toHaveTextContent("Microsoft Teams · Shared with you");
    fireEvent.click(within(meet!).getByText("Weekly sync"));
    expect(push).toHaveBeenCalledWith("/meetings/m1");
  });

  it("lets the link handle navigation without triggering the row a second time", () => {
    state.meetings = [{ ...item, joined_at: null, ended_at: null, status: "joining" }];
    render(<MeetingList />);
    const link = screen.getByRole("link", { name: "Open Weekly sync" });
    expect(link).toHaveAttribute("href", "/meetings/m1");
    link.addEventListener("click", (event) => event.preventDefault(), { once: true });
    fireEvent.click(link);
    expect(push).not.toHaveBeenCalled();
    expect(screen.getByText("—")).toBeVisible();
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
    fireEvent.change(screen.getByLabelText("Project"), { target: { value: "pr1" } });
    fireEvent.change(screen.getByLabelText("Instructions for the assistant"), {
      target: { value: " Mention the budget " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send bot" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/meetings/m9"));
    expect(state.sendBot.mutateAsync).toHaveBeenCalledWith({
      url: "https://meet.google.com/abc-defg-hij",
      agent_id: null,
      project_id: "pr1",
      join_as: "guest",
      instructions: "Mention the budget",
      request_key: expect.any(String),
    });
    expect(onClose).toHaveBeenCalled();
  });

  it("says what the bot will do in the call before it is sent", () => {
    render(<SendBotDialog onClose={vi.fn()} />);
    expect(screen.getByText(/The bot is visible to everyone/)).toBeVisible();
  });

  it("defaults to the organization on Meet and gives a guest a separate request", async () => {
    state.readiness = {
      ready: true,
      checks: [{ key: "join", code: "organization", status: "ok", limit: null }],
    };
    state.sendBot.mutateAsync.mockRejectedValue(new Error("lost"));
    render(<SendBotDialog onClose={vi.fn()} />);
    const link = screen.getByLabelText(/Call link/);
    fireEvent.change(link, { target: { value: "https://meet.google.com/abc-defg-hij" } });
    expect(screen.getByLabelText("Join as")).toHaveValue("organization");
    const submit = screen.getByRole("button", { name: "Send bot" });
    fireEvent.click(submit);
    fireEvent.change(screen.getByLabelText("Join as"), { target: { value: "guest" } });
    expect(screen.getByText(/ask to join as a guest/)).toBeVisible();
    fireEvent.click(submit);
    const [first, second] = state.sendBot.mutateAsync.mock.calls;
    expect(first?.[0].join_as).toBe("organization");
    expect(second?.[0].join_as).toBe("guest");
    expect(second?.[0].request_key).not.toEqual(first?.[0].request_key);
    fireEvent.change(link, { target: { value: "https://teams.microsoft.com/meet/123" } });
    expect(screen.queryByLabelText("Join as")).not.toBeInTheDocument();
  });

  it("waits for the Meet identity before sending", () => {
    state.readiness = undefined;
    render(<SendBotDialog onClose={vi.fn()} />);
    fireEvent.change(screen.getByLabelText(/Call link/), {
      target: { value: "https://meet.google.com/abc-defg-hij" },
    });
    expect(screen.getByRole("button", { name: "Send bot" })).toBeDisabled();
  });

  it("retries a failed identity check without submitting a guest bot", () => {
    state.readinessError = new Error("offline");
    render(<SendBotDialog onClose={vi.fn()} />);
    fireEvent.change(screen.getByLabelText(/Call link/), {
      target: { value: "https://meet.google.com/abc-defg-hij" },
    });
    const retry = within(screen.getByRole("alert")).getByRole("button", { name: "Retry" });
    fireEvent.click(retry);
    expect(state.refetch).toHaveBeenCalledOnce();
    expect(screen.getByRole("button", { name: "Send bot" })).toBeDisabled();
    fireEvent.submit(screen.getByLabelText(/Call link/).closest("form")!);
    expect(state.sendBot.mutateAsync).not.toHaveBeenCalled();
  });

  it("explains missing speech to text without offering settings a reader cannot edit", () => {
    state.canConfigure = false;
    useOrgStore.setState({ activeOrgId: "o1" });
    state.readiness = {
      ready: true,
      checks: [{ key: "speech_to_text", status: "warning", code: "none", limit: null }],
    };
    render(<SendBotDialog onClose={vi.fn()} />);
    const warnings = within(screen.getByRole("list", { name: "Before you send" }));
    expect(warnings.getByText(/No speech to text is set up/)).toBeVisible();
    expect(warnings.queryByRole("link")).toBeNull();
  });

  it("says before sending what would stop the bot and what it would miss", () => {
    useOrgStore.setState({ activeOrgId: "o1" });
    state.readiness = {
      ready: false,
      checks: [
        { key: "sandbox", status: "ok", code: "ready", limit: null },
        { key: "workers", status: "warning", code: "none", limit: null },
        { key: "capacity", status: "blocked", code: "organization_full", limit: 3 },
        { key: "speech_to_text", status: "warning", code: "none", limit: null },
        { key: "join", status: "ok", code: "teams_guest", limit: null },
      ],
    };
    render(<SendBotDialog onClose={vi.fn()} />);
    fireEvent.change(screen.getByLabelText(/Call link/), {
      target: { value: "https://teams.microsoft.com/l/meetup-join/abc" },
    });

    expect(state.readinessAsked).toEqual([null, "teams"]);
    expect(screen.getByText(/No worker is running meeting bots now/)).toBeVisible();
    expect(screen.getByText(/already has 3 bots in calls/)).toBeVisible();
    expect(screen.getByText(/No speech to text is set up/)).toBeVisible();
    // Speech to text is set up for the organization, or for the bot's agent alone.
    expect(screen.getByRole("link", { name: "Organization's speech to text" })).toHaveAttribute(
      "href",
      "/orgs/o1/members?tab=voice",
    );
    expect(screen.getByRole("link", { name: "The agent's speech to text" })).toHaveAttribute(
      "href",
      "/agents/a0#agent-voice-dictation",
    );
    // What stands as it should, how the bot joins included, is left out.
    expect(screen.queryByText(/allow anonymous join/)).not.toBeInTheDocument();
    const listed = screen.getByRole("list", { name: "Before you send" });
    expect(within(listed).getAllByRole("listitem")).toHaveLength(3);
    expect(screen.getByRole("button", { name: "Send bot" })).toBeDisabled();
  });

  it("lets a bot go when nothing would stop it", () => {
    state.readiness = {
      ready: true,
      checks: [{ key: "join", status: "ok", code: "guest", limit: null }],
    };
    render(<SendBotDialog onClose={vi.fn()} />);
    fireEvent.change(screen.getByLabelText(/Call link/), {
      target: { value: "https://meet.google.com/abc-defg-hij" },
    });

    expect(state.readinessAsked).toEqual([null, "google_meet"]);
    expect(screen.queryByRole("list", { name: "Before you send" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send bot" })).toBeEnabled();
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
    onTab("transcript");
    state.versions = [version(1, "live")];
    render(<MeetingPage id="m1" />);
    expect(screen.queryByLabelText("Transcript version")).not.toBeInTheDocument();
  });

  it("shows another version, and lets the owner make it the one read", async () => {
    onTab("transcript");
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
    expect(screen.getByRole("tab", { name: "Summary", selected: true })).toBeVisible();
    expect(screen.getByText("The team agreed the release date.")).toBeVisible();
    expect(screen.getByText("Release on Friday")).toBeVisible();
    // A decision links to the line it was heard in, named by when it was said.
    expect(
      screen.getAllByRole("link", { name: /^Heard at .+: open the transcript$/ })[0],
    ).toHaveAttribute("href", "/meetings/m1?line=1&version=1");
    expect(screen.getByRole("link", { name: "Open on the board" })).toHaveAttribute(
      "href",
      "/tables/tb1",
    );
    // The promised day, whatever the reader's time zone.
    expect(screen.getByText(/Ana · due Dec 20, 2026/)).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "2 people" }));
    expect(screen.getByText("ana@example.com")).toBeVisible();
    // Heard, Ana is no longer only invited; Cy never was heard.
    expect(screen.getAllByText("Invited")).toHaveLength(1);
    expect(screen.getByText("Invited").closest("li")).toHaveTextContent("Cy");

    openTab(/^Chat/);
    expect(screen.getByText("Friday.")).toBeVisible();
    expect(screen.getByText("The reply could not be posted in the call.")).toBeVisible();
    openTab(/^Transcript/);
    expect(screen.getByText("Ship on Friday")).toBeVisible();
  });

  it("opens on the transcript while the bot is in the call", () => {
    state.detail = { ...detail, status: "in_call", ended_at: null };
    state.live = true;
    render(<MeetingPage id="m1" />);
    expect(screen.getByRole("tab", { name: /^Transcript/, selected: true })).toBeVisible();
    expect(screen.getByText("Ship on Friday")).toBeVisible();
    expect(screen.getByText(/ · since /)).toBeVisible();
  });

  it("follows up in the summary what the series' previous meeting left", () => {
    const board = {
      assignee_name: "Ana",
      due_at: null,
      heard_due_on: null,
      task_table_id: "t1",
      changed: [],
    };
    const since: SinceLast = {
      meeting: {
        meeting_id: "m0",
        title: "Last week's sync",
        platform: "google_meet",
        created_at: "2026-12-05T09:00:00Z",
      },
      open: [
        { ...board, candidate_id: "c1", title: "Pricing copy", status: "planned" },
        {
          ...board,
          candidate_id: "c2",
          title: "Send the final brief",
          status: "planned",
          heard_due_on: "2026-12-20",
          changed: ["title", "due"],
        },
      ],
      closed: [{ ...board, candidate_id: "c3", title: "Book a room", status: "done" }],
      suggested: [
        { ...board, candidate_id: "c4", title: "Invite legal", status: null, task_table_id: null },
      ],
    };
    state.summary = { ...summary, since_last: since };
    render(<MeetingPage id="m1" />);

    expect(screen.getByText("Since the last meeting")).toBeVisible();
    expect(screen.getByRole("link", { name: "Dec 5, 2026" })).toHaveAttribute(
      "href",
      "/meetings/m0",
    );
    const row = (title: string) => screen.getByText(title).closest("li") as HTMLElement;
    expect(row("Pricing copy")).toHaveTextContent("Still open");
    expect(row("Send the final brief")).toHaveTextContent("Changed");
    expect(row("Send the final brief")).toHaveTextContent(
      "due Dec 20, 2026 · title changed · due date changed",
    );
    expect(row("Book a room")).toHaveTextContent("Done");
    expect(row("Invite legal")).toHaveTextContent("Not added");
    expect(screen.getByRole("link", { name: "Pricing copy" })).toHaveAttribute(
      "href",
      "/tables/t1",
    );
    expect(screen.queryByRole("link", { name: "Invite legal" })).not.toBeInTheDocument();
  });

  it("follows nothing up when the previous meeting left nothing", () => {
    const since: SinceLast = {
      meeting: { meeting_id: "m0", title: null, platform: "teams", created_at: summary.created_at },
      open: [],
      closed: [],
      suggested: [],
    };
    state.summary = { ...summary, since_last: since };
    render(<MeetingPage id="m1" />);
    expect(screen.queryByText("Since the last meeting")).not.toBeInTheDocument();
  });

  it("shows confirmed deliveries and decisions without a transcript link", () => {
    state.summary = {
      ...summary,
      decision_lines: [],
      deliveries: [
        { effect: "notification", status: "delivered", detail: null, at: summary.created_at },
      ],
    };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("You were notified")).toBeVisible();
    const decision = screen.getByText("Release on Friday").closest("li")!;
    expect(within(decision).queryByRole("link")).toBeNull();
  });

  it("lists where the first summary went and tries a failed place again", async () => {
    const at = "2026-12-12T11:00:00Z";
    state.summary = {
      ...summary,
      deliveries: [
        { effect: "notification", status: "failed", detail: "Notifications are down", at },
        { effect: "memory", status: "skipped", detail: "no_memory", at },
      ],
    };
    state.actions.redeliver!.mutateAsync.mockResolvedValue(summary);
    render(<MeetingPage id="m1" />);

    expect(screen.getByRole("region", { name: "Delivered on its own" })).toBeVisible();
    expect(screen.getByText(/Failed: Notifications are down/)).toBeVisible();
    expect(screen.getByText(/Not kept: no agent to remember them/)).toBeVisible();
    const retries = screen.getAllByRole("button", { name: "Try again" });
    expect(retries).toHaveLength(1);
    fireEvent.click(retries[0]!);
    await waitFor(() =>
      expect(state.actions.redeliver!.mutateAsync).toHaveBeenCalledWith({
        number: 1,
        effect: "notification",
      }),
    );
  });

  it("shows a reader where the summary went without a way to try it again", () => {
    state.detail = { ...detail, owned: false, url: null };
    state.summary = {
      ...summary,
      deliveries: [
        { effect: "memory", status: "failed", detail: "Memory is full", at: summary.created_at },
      ],
    };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText(/Failed: Memory is full/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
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

  it("shows the newest summary that failed, and asks for it again", async () => {
    const failed: SummaryVersion = {
      ...summary,
      number: 2,
      status: "failed",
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
    await waitFor(() => expect(state.actions.resummarize!.mutateAsync).toHaveBeenCalledWith());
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
    expect(screen.getByText("Comparing…")).toBeVisible();
    expect(screen.getByText("The team agreed the release date.")).toBeVisible();
    expect(screen.getByText("A shorter account.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Read this summary" }));
    await waitFor(() => expect(state.actions.chooseSummary!.mutateAsync).toHaveBeenCalledWith(2));
  });

  it("shows what reading another summary would change, each with the line it was said in", () => {
    const second = { ...summary, number: 2, body: "A shorter account.", tasks: [] };
    state.summaries = [summary, second];
    state.other = second;
    const side = {
      origin: "assistant",
      based_on: null,
      created_at: "2026-12-12T11:00:00Z",
    } as const;
    state.comparison = {
      read: { ...side, number: 1, transcript_version: 1 },
      other: { ...side, number: 2, transcript_version: 2 },
      transcript: {
        before_version: 1,
        before_origin: "live",
        after_version: 2,
        after_origin: "edit",
        lines: [
          {
            before_seq: 4,
            before_speaker: "Ana",
            before_text: "Ship Friday",
            after_seq: 4,
            after_speaker: "Ana",
            after_text: "Ship Monday",
          },
        ],
        more: 3,
      },
      decisions: [
        { text: "Freeze on Thursday", change: "removed", line: 4, version: 1 },
        { text: "Freeze on Wednesday", change: "added", line: 4, version: 2 },
      ],
      kept_decisions: 1,
      tasks: [
        {
          change: "changed",
          before: {
            title: "Send the brief",
            assignee_name: "Ana",
            due_on: "2026-12-20",
            line: 2,
            version: 1,
          },
          after: {
            title: "Send the brief today",
            assignee_name: null,
            due_on: null,
            line: 3,
            version: 2,
          },
          changed: ["title", "assignee", "due"],
          on_board: {
            title: "Send the brief to legal",
            status: "planned",
            due_at: null,
            task_table_id: "t1",
          },
        },
        {
          change: "added",
          before: null,
          after: {
            title: "Write the FAQ",
            assignee_name: null,
            due_on: null,
            line: null,
            version: 2,
          },
          changed: [],
          on_board: null,
        },
      ],
      same_tasks: 2,
    };
    render(<MeetingPage id="m1" />);
    fireEvent.change(screen.getByLabelText("Summary version"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Compare" }));

    expect(screen.getByText("Transcript: Live captions → Corrected copy")).toBeVisible();
    expect(screen.getByText("Ana: Ship Friday")).toHaveClass("line-through");
    expect(screen.getByText("Ana: Ship Monday")).toBeVisible();
    expect(screen.getByText("3 more changed lines")).toBeVisible();
    expect(screen.getByText("Freeze on Thursday").closest("li")).toHaveTextContent("Removed");
    expect(screen.getByText("Freeze on Wednesday").closest("li")).toHaveTextContent("Added");
    expect(screen.getByText("1 decision in both")).toBeVisible();
    expect(screen.getByText("Send the brief → Send the brief today")).toBeVisible();
    expect(screen.getByText("Ana → Nobody")).toBeVisible();
    expect(screen.getByText("Dec 20, 2026 → No due date")).toBeVisible();
    expect(
      screen.getByText("On the board as “Send the brief to legal”, which stays as it is."),
    ).toBeVisible();
    expect(screen.getByText("Write the FAQ")).toBeVisible();
    expect(screen.getByText("2 action items heard alike in both.")).toBeVisible();
    const lines = screen.getAllByRole("link", { name: "Line 4" });
    expect(lines.map((link) => link.getAttribute("href"))).toEqual([
      "/meetings/m1?line=4&version=1",
      "/meetings/m1?line=4&version=2",
      "/meetings/m1?line=4&version=1",
      "/meetings/m1?line=4&version=2",
    ]);
    expect(screen.getByRole("link", { name: "Line 3" })).toHaveAttribute(
      "href",
      "/meetings/m1?line=3&version=2",
    );
  });

  it("says when nothing differs, and when the comparison failed", () => {
    const second = { ...summary, number: 2 };
    state.summaries = [summary, second];
    state.other = second;
    const side = {
      origin: "edit",
      based_on: 1,
      created_at: "2026-12-12T11:00:00Z",
      transcript_version: 1,
    } as const;
    state.comparison = {
      read: { ...side, number: 1 },
      other: { ...side, number: 2 },
      transcript: {
        before_version: 1,
        before_origin: "live",
        after_version: 2,
        after_origin: "final",
        lines: [],
        more: 0,
      },
      decisions: [],
      kept_decisions: 0,
      tasks: [],
      same_tasks: 0,
    };
    const { unmount } = render(<MeetingPage id="m1" />);
    fireEvent.change(screen.getByLabelText("Summary version"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Compare" }));
    expect(screen.getByText("The two transcripts say the same.")).toBeVisible();
    expect(screen.getByText("Both have the same decisions.")).toBeVisible();
    expect(screen.getByText("No action items in either.")).toBeVisible();
    unmount();

    state.comparisonError = new Error("boom");
    render(<MeetingPage id="m1" />);
    fireEvent.change(screen.getByLabelText("Summary version"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Compare" }));
    expect(screen.getByText("Could not compare the summaries.")).toBeVisible();
  });

  it("asks for another summary", async () => {
    state.actions.resummarize!.mutateAsync.mockResolvedValue(summary);
    render(<MeetingPage id="m1" />);
    expect(screen.queryByLabelText("How to summarize")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Summarize again" }));
    await waitFor(() => expect(state.actions.resummarize!.mutateAsync).toHaveBeenCalledWith());
  });

  it("keeps the owner's edit of the summary when the meeting changed meanwhile", async () => {
    state.actions.editSummary!.mutateAsync.mockRejectedValue(new ApiError(409, "Moved on"));
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Summary" }), {
      target: { value: "Agreed Friday." },
    });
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
    expect(screen.getByRole("textbox", { name: "Summary" })).toHaveValue("Agreed Friday.");
  });

  it("lets the owner correct a line and say who a speaker is", async () => {
    onTab("transcript");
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
    onTab("transcript");
    state.detail = { ...detail, processing: true };
    render(<MeetingPage id="m1" />);
    expect(screen.queryByRole("button", { name: "Correct this line" })).not.toBeInTheDocument();
  });

  it("opens on the line an action item was said in, and links back to it", () => {
    state.params = new URLSearchParams({ version: "1", line: "1" });
    const { unmount } = render(<MeetingPage id="m1" />);
    expect(screen.getByRole("tab", { name: /^Transcript/, selected: true })).toBeVisible();
    const line = screen.getByText("Ship on Friday").closest("li");
    expect(line).toHaveAttribute("aria-current", "true");
    unmount();

    state.params = new URLSearchParams({ tab: "summary", version: "1", line: "1" });
    render(<MeetingPage id="m1" />);
    const task = screen.getByText("Write the release notes").closest("li") as HTMLElement;
    expect(within(task).getByRole("link", { name: /^Heard at / })).toHaveAttribute(
      "href",
      "/meetings/m1?line=1&version=1",
    );
  });

  it("says how long the recording a transcript was written from missed", () => {
    onTab("transcript");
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
    onTab("history");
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
    fireEvent.click(screen.getByRole("button", { name: "Add the clear one" }));
    await waitFor(() => expect(state.actions.add!.mutateAsync).toHaveBeenCalledWith(["c1"]));
  });

  it("dismisses an action item", () => {
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(state.actions.dismiss!.mutate).toHaveBeenCalledWith("c1");
  });

  it("reopens a failed guest send for review without sending anything", () => {
    onTab("transcript");
    state.detail = {
      ...detail,
      status: "failed",
      joined_at: null,
      transcript_lines: 0,
      current_summary: null,
      leave_reason: "denied",
      error: "Denied",
      project_id: "pr1",
    };
    state.readiness = {
      ready: true,
      checks: [{ key: "join", status: "ok", code: "organization", limit: null }],
    };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("The bot could not join")).toBeVisible();
    expect(screen.getByRole("link", { name: "Open call" })).toHaveAttribute("href", detail.url);
    fireEvent.click(screen.getByRole("button", { name: "Send another bot" }));
    expect(screen.getByLabelText(/Call link/)).toHaveValue(detail.url);
    expect(screen.getByLabelText("Project")).toHaveValue("pr1");
    expect(screen.getByLabelText("Join as")).toHaveValue("organization");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText(/Call link/)).toBeNull();
    expect(state.sendBot.mutateAsync).not.toHaveBeenCalled();
  });

  it("keeps the existing project on a retry even when it is missing from the list", () => {
    render(
      <SendBotDialog onClose={vi.fn()} initial={{ url: detail.url, project_id: "unlisted" }} />,
    );
    expect(screen.getByLabelText("Project")).toHaveValue("unlisted");
    expect(screen.getByRole("option", { name: "Its current project" })).toBeInTheDocument();
  });

  it("explains an unanswered request without offering a reader a resend", () => {
    state.detail = {
      ...detail,
      owned: false,
      status: "failed",
      joined_at: null,
      transcript_lines: 0,
      current_summary: null,
      leave_reason: "lobby_timeout",
      error: "Timeout",
    };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText(/Nobody answered/)).toBeVisible();
    expect(screen.queryByRole("link", { name: "Open call" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Send another bot" })).toBeNull();
  });

  it("offers Leave while the bot is in the call", () => {
    state.detail = { ...detail, status: "in_call" };
    state.live = true;
    render(<MeetingPage id="m1" />);
    chooseMenu("Leave call");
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
    chooseMenu("Delete");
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

  it("says before deleting what stays where the meeting was copied or linked", async () => {
    render(<MeetingPage id="m1" />);
    chooseMenu("Delete");

    expect(await screen.findByText(/Tasks already added to a task board/)).toBeVisible();
    expect(screen.getByText(/A chat opened with Ask an agent/)).toBeVisible();
    expect(screen.getByText(/Backups of this deployment keep copies/)).toBeVisible();
  });

  it("deletes the whole meeting, follows its files until they are gone, then returns", async () => {
    state.actions.remove!.mutateAsync.mockResolvedValue(removal);
    render(<MeetingPage id="m1" />);
    chooseMenu("Delete");
    fireEvent.click(await screen.findByRole("checkbox", { name: /Everything/ }));
    expect(screen.getByRole("checkbox", { name: /Recording/ })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Delete meeting" }));

    expect(await screen.findByText(/still being removed from file storage/)).toBeVisible();
    expect(push).not.toHaveBeenCalled();
    expect(state.actions.erase!.mutateAsync).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Back to meetings" }));
    expect(push).toHaveBeenCalledWith("/meetings");
  });

  it("shows the files' removal as storage reports it", async () => {
    state.actions.remove!.mutateAsync.mockResolvedValue(removal);
    state.followed = { ...removal, status: "done", finished_at: "2026-12-12T10:01:00Z" };
    render(<MeetingPage id="m1" />);
    chooseMenu("Delete");
    fireEvent.click(await screen.findByRole("checkbox", { name: /Everything/ }));
    fireEvent.click(screen.getByRole("button", { name: "Delete meeting" }));

    expect(await screen.findByText(/its recorded audio is gone from file storage/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("tells the owner an erased recording's files failed to go and tries again", async () => {
    state.detail = {
      ...detail,
      file_removal: { ...removal, whole: false, status: "failed", error: "lost" },
    };
    render(<MeetingPage id="m1" />);

    expect(screen.getByText(/its files are still in file storage/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(state.retryRemoval.mutateAsync).toHaveBeenCalledWith("r1"));
  });

  it("says why trying a removal again was refused", async () => {
    const error = vi.spyOn(toast, "error");
    state.retryRemoval.mutateAsync.mockRejectedValue(new Error("busy"));
    state.detail = { ...detail, file_removal: { ...removal, status: "failed" } };
    render(<MeetingPage id="m1" />);

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(error).toHaveBeenCalled());
    error.mockRestore();
  });

  it("shows what was deleted, and offers it no more", async () => {
    onTab("history");
    state.detail = {
      ...detail,
      audio_deleted_at: "2026-12-12T11:00:00Z",
      kept: { ...detail.kept, audio: false },
    };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Deleted")).toBeVisible();
    chooseMenu("Delete");
    const recording = await screen.findByRole("checkbox", { name: /Recording/ });
    expect(recording).toBeDisabled();
    expect(screen.getByText("Already deleted")).toBeVisible();
  });

  it("offers a part made again after it was deleted for deleting again", async () => {
    state.detail = { ...detail, summary_erased_at: "2026-12-12T11:00:00Z" };
    render(<MeetingPage id="m1" />);
    expect(screen.queryByText("Deleted")).not.toBeInTheDocument();
    chooseMenu("Delete");
    const summaries = await screen.findByRole("checkbox", { name: /Summaries and action items/ });
    expect(summaries).toBeEnabled();
    expect(screen.queryByText("Already deleted")).not.toBeInTheDocument();
  });

  it("says why nothing was deleted when the server refuses", async () => {
    state.actions.erase!.mutateAsync.mockRejectedValue(new Error("nope"));
    render(<MeetingPage id="m1" />);
    chooseMenu("Delete");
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

describe("the edges of the meetings pages", () => {
  const history = (before: Correction["before"], after: Correction["after"]): Correction => ({
    revision: 3,
    kind: "title",
    target: null,
    before,
    after,
    user_id: "u1",
    created_at: "2026-12-12T12:00:00Z",
  });

  it("offers to read the list again when it failed, and counts nothing meanwhile", () => {
    state.listError = new Error("down");
    render(<MeetingList />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.refetch).toHaveBeenCalled();
    expect(screen.queryByText(/meetings?$/)).not.toBeInTheDocument();
  });

  it("waits while the list is read", () => {
    state.listLoading = true;
    render(<MeetingList />);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("names an untitled meeting by its platform and dates one the bot never joined", () => {
    state.meetings = [{ ...item, title: null, joined_at: null }];
    state.total = 1;
    render(<MeetingList />);
    expect(screen.getByRole("link", { name: /Google Meet call/ })).toBeVisible();
  });

  it("offers to read a meeting again when it failed, and waits while it is read", () => {
    state.meetingError = new Error("down");
    const { unmount } = render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.refetch).toHaveBeenCalled();
    unmount();

    state.meetingError = null;
    state.detail = undefined;
    render(<MeetingPage id="m1" />);
    expect(screen.queryByText("Weekly sync")).not.toBeInTheDocument();
  });

  it("shows no chat and nobody while neither is read", () => {
    state.chat = null;
    state.participants = null;
    onTab("chat");
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Nothing was written in the call's chat.")).toBeVisible();
    expect(screen.queryByRole("button", { name: /people|person/ })).not.toBeInTheDocument();
  });

  it("names an unknown writer and says when the agent is still answering", () => {
    onTab("chat");
    const message = {
      said_at: "2026-12-12T10:01:00Z",
      reply: null,
      reply_sent: null,
      run_id: null,
    };
    state.chat = [
      { ...message, seq: 1, sender: null, text: "First?", answer_status: "queued" },
      { ...message, seq: 2, sender: "Bo", text: "Second?", answer_status: "running" },
      { ...message, seq: 3, sender: "Cy", text: "Third?", answer_status: "failed" },
    ];
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Someone")).toBeVisible();
    expect(screen.getAllByText("The agent is answering…")).toHaveLength(2);
  });

  it("says why leaving or asking an agent did not happen", async () => {
    state.detail = { ...detail, status: "in_call" };
    state.live = true;
    state.actions.leave!.mutateAsync.mockRejectedValue(new ApiError(409, "Gone"));
    state.actions.ask!.mutateAsync.mockRejectedValue(new ApiError(404, "No agent"));
    render(<MeetingPage id="m1" />);
    chooseMenu("Leave call");
    fireEvent.click(screen.getByRole("button", { name: "Ask an agent" }));
    await waitFor(() => expect(state.actions.ask!.mutateAsync).toHaveBeenCalled());
    expect(push).not.toHaveBeenCalled();
  });

  it("shows the identity used to join and the removed summary in history", () => {
    onTab("history");
    state.detail = {
      ...detail,
      joined_as_account: true,
      records_audio: true,
      current_summary: null,
      summary_erased_at: "2026-12-12T12:00:00Z",
      kept: { ...detail.kept, summary: false },
    };
    render(<MeetingPage id="m1" />);
    const facts = within(screen.getByText("Captions").closest("dl")!);
    expect(facts.getByText("Organization account")).toBeVisible();
    expect(facts.getByText("Summaries and action items")).toBeVisible();
  });

  it("states the bot's settings that are off, its error and what was deleted", () => {
    onTab("history");
    state.detail = {
      ...detail,
      captions_on: false,
      answers_chat: false,
      error: "The host never let the bot in.",
      transcript_erased_at: "2026-12-12T12:00:00Z",
      summary_erased_at: "2026-12-12T12:00:00Z",
      records_erased_at: "2026-12-12T12:00:00Z",
      kept: { audio: true, transcript: false, summary: true, records: false },
    };
    render(<MeetingPage id="m1" />);
    const facts = screen.getByText("Captions").closest("dl") as HTMLElement;
    expect(within(facts).getAllByText("Off")).toHaveLength(3);
    expect(screen.getByText("The host never let the bot in.")).toBeVisible();
    expect(screen.getByText("Transcript and chat and Participants and attachments")).toBeVisible();
  });

  it("offers to read the changes again when they failed, and waits while they are read", () => {
    onTab("history");
    state.historyError = new Error("down");
    state.historyData = false;
    const { unmount } = render(<MeetingPage id="m1" />);
    expect(screen.getByText("Changes")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.refetch).toHaveBeenCalled();
    unmount();

    state.historyError = null;
    state.historyData = false;
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Changes")).toBeVisible();
  });

  it("shows a change by what it set, by what it cleared, and long values cut", () => {
    onTab("history");
    state.history = [
      history(null, { title: "Launch" }),
      { ...history({ title: "Old" }, null), revision: 4 },
      { ...history(null, null), revision: 5, kind: "series" },
      { ...history({ decisions: ["A", "B"] }, { body: "x".repeat(200) }), revision: 6 },
    ];
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Launch", { selector: "p" })).toBeVisible();
    expect(screen.getByText("Old → —")).toBeVisible();
    expect(screen.getByText("Taken out of its series")).toBeVisible();
    expect(screen.getByText(`A · B → ${"x".repeat(160)}…`)).toBeVisible();
  });

  it("says which parts are gone for good and which were never kept, and closes", async () => {
    state.detail = {
      ...detail,
      transcript_erased_at: "2026-12-12T12:00:00Z",
      summary_erased_at: "2026-12-12T12:00:00Z",
      kept: { audio: true, transcript: false, summary: false, records: false },
    };
    render(<MeetingPage id="m1" />);
    chooseMenu("Delete");
    await screen.findByRole("button", { name: "Delete selected" });
    expect(screen.getAllByText("Already deleted")).toHaveLength(2);
    expect(screen.getByText("Nothing kept")).toBeVisible();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("closes the dialog that sends a bot", async () => {
    const onClose = vi.fn();
    render(<SendBotDialog onClose={onClose} />);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("marks a declined call, its bot's error, a followed series, and a refused send", async () => {
    state.settings = { auto_join: "selected", agent_id: null, series_keys: ["s1"] };
    state.upcoming.send!.mutateAsync.mockRejectedValue(new ApiError(409, "Too many"));
    render(
      <UpcomingCall
        call={call({
          declined: true,
          join: {
            id: "j1",
            event_key: "e1",
            status: "failed",
            source: "manual",
            meeting_id: null,
            error: "The sandbox is down.",
          },
        })}
      />,
    );
    expect(screen.getByText("The sandbox is down.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Stop following" }));
    expect(state.follow.mutateAsync).toHaveBeenCalledWith({ seriesKey: "s1", follow: false });
    fireEvent.click(screen.getByRole("button", { name: "Send bot" }));
    await waitFor(() => expect(state.upcoming.send!.mutateAsync).toHaveBeenCalledWith("e1"));
  });

  it("says a call the person declined gets no bot from the rule", () => {
    render(<UpcomingCall call={call({ declined: true, rule_sends_bot: true })} />);
    expect(screen.getByText("Declined")).toBeVisible();
  });

  it("keeps the summary shown when choosing another failed", async () => {
    const second = { ...summary, number: 2, origin: "edit" as const };
    state.summaries = [summary, second];
    state.other = { ...summary, number: 2 };
    state.actions.chooseSummary!.mutateAsync.mockRejectedValue(new ApiError(409, "Moved on"));
    render(<MeetingPage id="m1" />);
    fireEvent.change(screen.getByRole("combobox", { name: "Summary version" }), {
      target: { value: "2" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Read this summary" }));
    await waitFor(() => expect(state.actions.chooseSummary!.mutateAsync).toHaveBeenCalledWith(2));
    expect(screen.getByRole("button", { name: "Read this summary" })).toBeVisible();
  });

  it("picks the newest summary when none is read yet, and opens a ready one", () => {
    const second = { ...summary, number: 2 };
    state.detail = { ...detail, current_summary: null };
    state.summary = undefined;
    state.summaries = [summary, second];
    state.other = second;
    render(<MeetingPage id="m1" />);
    expect(screen.getByRole("combobox", { name: "Summary version" })).toHaveValue("2");
    fireEvent.click(screen.getByRole("button", { name: "Look at it" }));
    expect(screen.getByRole("button", { name: "Read this summary" })).toBeVisible();
  });

  it("says another summary is being written, or failed without a reason", () => {
    state.summaries = [summary, { ...summary, number: 2, status: "running" }];
    const { unmount } = render(<MeetingPage id="m1" />);
    expect(screen.getByText("Another summary is being written.")).toBeVisible();
    unmount();

    state.summaries = [summary, { ...summary, number: 2, status: "failed", error: null }];
    render(<MeetingPage id="m1" />);
    expect(
      screen.getByText(
        "The latest summary could not be written: The summary could not be written.",
      ),
    ).toBeVisible();
  });

  it("shows another summary that failed or is still being written", () => {
    state.summaries = [summary, { ...summary, number: 2 }];
    state.other = { ...summary, number: 2, status: "failed", error: null };
    const { unmount } = render(<MeetingPage id="m1" />);
    fireEvent.change(screen.getByRole("combobox", { name: "Summary version" }), {
      target: { value: "2" },
    });
    expect(screen.getByText("The summary could not be written.")).toBeVisible();
    unmount();

    state.other = { ...summary, number: 2, status: "queued" };
    render(<MeetingPage id="m1" />);
    fireEvent.change(screen.getByRole("combobox", { name: "Summary version" }), {
      target: { value: "2" },
    });
    expect(screen.getByText("Writing the summary…")).toBeVisible();
  });

  it("says a summary waits for the end of the call", () => {
    state.summary = undefined;
    state.summaries = [];
    state.live = true;
    state.detail = { ...detail, status: "in_call", current_summary: null };
    onTab("summary");
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("The summary is written when the call ends.")).toBeVisible();
  });

  it("saves the owner's edit of the summary and closes the editor", async () => {
    state.actions.editSummary!.mutateAsync.mockResolvedValue({});
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(screen.queryByLabelText("Decisions, one a line")).not.toBeInTheDocument(),
    );
  });

  it("keeps the editor open when saving the summary failed for another reason", async () => {
    state.actions.editSummary!.mutateAsync.mockRejectedValue(new ApiError(500, "Broken"));
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(state.actions.editSummary!.mutateAsync).toHaveBeenCalled());
    expect(screen.getByLabelText("Decisions, one a line")).toBeVisible();
  });

  it("adds one action item", () => {
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Add task" }));
    expect(state.actions.add!.mutateAsync).toHaveBeenCalledWith(["c1"]);
  });

  it("links an item to its line in the version read when the summary names none", () => {
    state.summary = { ...summary, transcript_version: null };
    render(<MeetingPage id="m1" />);
    const task = screen.getByText("Write the release notes").closest("li") as HTMLElement;
    expect(within(task).getByRole("link", { name: /^Heard at / })).toHaveAttribute(
      "href",
      "/meetings/m1?line=1",
    );
  });

  it("names a link by its line when the transcript read does not hold it", () => {
    state.summary = { ...summary, transcript_version: 2 };
    render(<MeetingPage id="m1" />);
    expect(screen.getAllByRole("link", { name: "Show in transcript" })[0]).toHaveAttribute(
      "href",
      "/meetings/m1?line=1&version=2",
    );
  });

  it("says nothing of a transcription not tried, and why one failed without a reason", () => {
    state.detail = { ...detail, records_audio: true, final_status: null };
    const { unmount } = render(<MeetingPage id="m1" />);
    expect(screen.queryByText(/could not be transcribed/)).not.toBeInTheDocument();
    unmount();

    state.detail = { ...detail, records_audio: true, final_status: "failed", final_error: null };
    render(<MeetingPage id="m1" />);
    expect(
      screen.getByText("The recording could not be transcribed: no reason was given."),
    ).toBeVisible();
  });

  it("marks a dismissed action item", () => {
    state.summary = {
      ...summary,
      tasks: [{ ...summary.tasks[0]!, state: "dismissed" }],
    };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Dismissed")).toBeVisible();
  });

  it("gives an item with no owner or day one, and keeps the editor open when refused", async () => {
    state.summary = {
      ...summary,
      tasks: [{ ...summary.tasks[0]!, assignee_name: null, due_on: null }],
    };
    state.actions.editTask!.mutateAsync.mockRejectedValue(new ApiError(409, "Added"));
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Edit item" }));
    expect(screen.getByLabelText("Who takes it on")).toHaveValue("");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(state.actions.editTask!.mutateAsync).toHaveBeenCalledWith({
        candidateId: "c1",
        change: { title: "Write the release notes", assignee_name: "", due_on: null },
      }),
    );
    fireEvent.change(screen.getByLabelText("Due day"), { target: { value: "2026-12-24" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(state.actions.editTask!.mutateAsync).toHaveBeenCalledWith({
        candidateId: "c1",
        change: { title: "Write the release notes", assignee_name: "", due_on: "2026-12-24" },
      }),
    );
    expect(screen.getByLabelText("Due day")).toBeVisible();
  });

  it("says nothing was transcribed while no transcript is read", () => {
    onTab("transcript");
    state.noTranscript = true;
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Nothing has been transcribed yet.")).toBeVisible();
  });

  it("keeps another version shown when choosing it failed", async () => {
    onTab("transcript");
    state.versions = [version(1, "live"), version(2, "final")];
    state.actions.choose!.mutateAsync.mockRejectedValue(new Error("down"));
    render(<MeetingPage id="m1" />);
    fireEvent.change(screen.getByRole("combobox", { name: "Transcript version" }), {
      target: { value: "2" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Read this version" }));
    await waitFor(() => expect(state.actions.choose!.mutateAsync).toHaveBeenCalledWith(2));
    expect(screen.getByRole("button", { name: "Read this version" })).toBeVisible();
  });

  it("corrects only the speaker, closes an unchanged line, and keeps a refused one", async () => {
    onTab("transcript");
    state.actions.correct!.mutateAsync.mockRejectedValueOnce(new ApiError(409, "Moved on"));
    render(<MeetingPage id="m1" />);

    fireEvent.click(screen.getByRole("button", { name: "Correct this line" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(state.actions.correct!.mutateAsync).not.toHaveBeenCalled();

    fireEvent.click(await screen.findByRole("button", { name: "Correct this line" }));
    fireEvent.change(screen.getByLabelText("Speaker"), { target: { value: "Ana R." } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(state.actions.correct!.mutateAsync).toHaveBeenCalledWith({
        seq: 1,
        change: { speaker: "Ana R." },
      }),
    );
    expect(screen.getByLabelText("Speaker")).toBeVisible();
  });

  it("names a speaker without an e-mail, and keeps the form when refused", async () => {
    onTab("transcript");
    state.actions.nameSpeaker!.mutateAsync.mockRejectedValue(new Error("down"));
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Who is this?" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Ana Ruiz" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(state.actions.nameSpeaker!.mutateAsync).toHaveBeenCalledWith({
        speaker: "Ana",
        name: "Ana Ruiz",
        email: null,
      }),
    );
    expect(screen.getByLabelText("Name")).toBeVisible();
  });
});

describe("what only the owner decides", () => {
  const owner = () => state.owner as Record<string, ReturnType<typeof mutation>>;

  it("accepts the project the assistant suggests", async () => {
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: /^Project/ }));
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
    fireEvent.click(screen.getByRole("button", { name: /^Project/ }));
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
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: /^Series/ }));
    fireEvent.click(screen.getByRole("button", { name: "Take out of series" }));
    await waitFor(() =>
      expect(owner().change!.mutateAsync).toHaveBeenCalledWith({ leave_series: true }),
    );
  });

  it("names the series and the project to someone who only reads the meeting", () => {
    state.detail = { ...detail, owned: false, series_id: "s1", project_id: "pr1" };
    render(<MeetingPage id="m1" />);
    expect(screen.getByText("Launch")).toBeVisible();
    expect(screen.getByText("Recurring")).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Project/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Share" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: /^Files/ })).not.toBeInTheDocument();
  });

  it("shares with someone recognized in the call and adds a note", async () => {
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Share" }));
    const recognized = screen.getByText("Recognized in the call").parentElement!;
    fireEvent.click(within(recognized).getByRole("button", { name: "Share" }));
    await waitFor(() => expect(owner().share!.mutateAsync).toHaveBeenCalledWith("u2"));
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });

    openTab(/^Files/);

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

  it("waits for saved instructions before offering to edit them", () => {
    state.owner.assistant = { data: undefined };
    render(<MeetingPage id="m1" />);
    expect(screen.queryByRole("button", { name: "Add instructions" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Instructions for the assistant" })).toBeNull();
  });

  it("shows the project's and series' instructions and saves the meeting's own", async () => {
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Add instructions" }));
    const box = within(screen.getByRole("dialog", { name: "Instructions for the assistant" }));
    expect(box.getByText("Also following 1 instruction from the project or series")).toBeVisible();
    for (const control of ["Preset", "Notify me", "Post the summary in the chat"]) {
      expect(screen.queryByLabelText(control)).not.toBeInTheDocument();
    }
    expect(box.getByText("Mention the budget")).toBeVisible();
    fireEvent.change(screen.getByLabelText("Instructions for this meeting"), {
      target: { value: "  Name owners  " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save instructions" }));
    await waitFor(() =>
      expect(owner().configure!.mutateAsync).toHaveBeenCalledWith({ instructions: "Name owners" }),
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
    expect(screen.queryByRole("button", { name: "Add instructions" })).not.toBeInTheDocument();
  });

  it("discards unsaved instructions when the owner presses Escape", async () => {
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Add instructions" }));
    fireEvent.change(screen.getByLabelText("Instructions for this meeting"), {
      target: { value: "Draft" },
    });
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Add instructions" }));
    expect(screen.getByLabelText("Instructions for this meeting")).toHaveValue("");
    expect(owner().configure!.mutateAsync).not.toHaveBeenCalled();
  });

  it("keeps the instructions as they were when editing is cancelled or saving refused", async () => {
    owner().configure!.mutateAsync.mockRejectedValueOnce(new ApiError(409, "Moved on"));
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Add instructions" }));
    fireEvent.change(screen.getByLabelText("Instructions for this meeting"), {
      target: { value: "Name owners" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save instructions" }));
    await waitFor(() => expect(owner().configure!.mutateAsync).toHaveBeenCalled());
    expect(screen.getByLabelText("Instructions for this meeting")).toHaveValue("Name owners");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("Instructions for this meeting")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add instructions" }));
    expect(screen.getByLabelText("Instructions for this meeting")).toHaveValue("");
  });
  it("says why the meeting was not moved, and takes it out of every project", async () => {
    owner().change!.mutateAsync.mockRejectedValue(new ApiError(403, "No access"));
    state.detail = { ...detail, project_id: "pr1" };
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: /^Project/ }));
    fireEvent.change(screen.getByRole("combobox", { name: "Project" }), {
      target: { value: "" },
    });
    await waitFor(() =>
      expect(owner().change!.mutateAsync).toHaveBeenCalledWith({
        project_id: null,
        remember_project_for_series: false,
      }),
    );
  });

  it("keeps a project the owner cannot list as the current one", () => {
    state.detail = { ...detail, project_id: "gone" };
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: /^Project/ }));
    expect(screen.getByRole("option", { name: "Its current project" })).toBeInTheDocument();
  });

  it("shares read access with another member through the chat picker and keeps the link internal", async () => {
    useOrgStore.setState({ activeOrgId: "o1" });
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Share" }));
    const box = within(screen.getByRole("dialog"));
    expect(box.getByDisplayValue(/\/meetings\/m1\?org=o1/)).toBeVisible();
    expect(box.queryByText("Anyone with the link")).not.toBeInTheDocument();
    fireEvent.click(box.getByRole("button", { name: "Choose someone" }));
    fireEvent.click(screen.getByRole("option", { name: /cy@example.com/ }));
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    fireEvent.click(box.getAllByRole("button", { name: "Share" })[0]!);
    await waitFor(() => expect(owner().share!.mutateAsync).toHaveBeenCalledWith("u3"));
  });

  it("retries reading the members inside the sharing dialog", () => {
    state.membersError = new Error("offline");
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Share" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Retry" }));
    expect(state.fetchMembers).toHaveBeenCalledOnce();
  });

  it("retries reading shares before offering recognized participants", () => {
    state.owner.shares = { error: new Error("offline"), refetch: state.refetch };
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Share" }));
    const box = within(screen.getByRole("dialog"));
    expect(box.queryByText("Recognized in the call")).not.toBeInTheDocument();
    fireEvent.click(within(box.getByRole("alert")).getByRole("button", { name: "Retry" }));
    expect(state.refetch).toHaveBeenCalledOnce();
  });

  it("lists who it is shared with, and stops sharing with one", () => {
    state.owner = {
      ...state.owner,
      shares: {
        data: [
          { user_id: "u3", email: "cy@example.com", full_name: null },
          { user_id: "u4", email: "di@example.com", full_name: "Di" },
        ],
      },
      proposal: { data: [{ user_id: "u5", email: "ed@example.com", full_name: null, names: [] }] },
    };
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Share" }));
    expect(screen.getAllByText("Di")[0]).toBeVisible();
    expect(screen.getByText("ed@example.com")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Stop sharing with cy@example.com" }));
    expect(owner().unshare!.mutateAsync).toHaveBeenCalledWith("u3");
  });

  it("waits for its shares, proposal and notes, and removes a note", () => {
    state.owner = {
      ...state.owner,
      shares: { data: undefined, isLoading: true },
      proposal: { data: undefined },
      attachments: { data: undefined },
    };
    state.params = new URLSearchParams({ tab: "files" });
    const { unmount } = render(<MeetingPage id="m1" />);
    expect(screen.getByText("No notes yet.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Share" }));
    expect(within(screen.getByRole("dialog")).getByRole("status")).toBeVisible();
    unmount();

    state.owner = {
      ...state.owner,
      attachments: { data: [{ id: "at1", kind: "note", title: "Agenda", created_at: "x" }] },
    };
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Remove Agenda" }));
    expect(owner().detach!.mutateAsync).toHaveBeenCalledWith("at1");
  });

  it("clears the meeting's own instructions, and lists none it gives itself as inherited", () => {
    const assistant: { data: MeetingAssistant } = {
      data: { own: { instructions: "Short." }, effective: { instructions: ["Short."] } },
    };
    state.owner = {
      ...state.owner,
      assistant,
    };
    render(<MeetingPage id="m1" />);
    fireEvent.click(screen.getByRole("button", { name: "Instructions for the assistant" }));
    expect(screen.queryByText("Already given for the project or series:")).not.toBeInTheDocument();
    const instructions = screen.getByLabelText("Instructions for this meeting");
    expect(instructions).toHaveValue("Short.");
    fireEvent.change(instructions, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save instructions" }));
    expect(owner().configure!.mutateAsync).toHaveBeenCalledWith({ instructions: null });
  });
});

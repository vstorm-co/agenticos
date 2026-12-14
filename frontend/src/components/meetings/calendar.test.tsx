import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api-error";
import type {
  CalendarSettings,
  FileRemoval,
  UpcomingMeeting,
  UpcomingMeetings,
} from "@/lib/meetings-api";
import { CalendarRule } from "./calendar-rule";
import { MeetingsPage } from "./meetings-page";
import { UpcomingCalls } from "./upcoming-calls";

const push = vi.fn();
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
const mutation = () => ({ mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false });
const state = vi.hoisted(() => ({
  tab: null as string | null,
  admin: true,
  account: { account_id: null as string | null, can_connect: true },
  accountError: null as Error | null,
  fetchingAccount: false,
  refetchAccount: vi.fn(),
  connect: vi.fn(),
  disconnect: vi.fn(),
  setTab: vi.fn(),
  removals: undefined as FileRemoval[] | undefined,
  upcoming: undefined as UpcomingMeetings | undefined,
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
  settings: null as CalendarSettings | null,
  save: undefined as unknown as { mutateAsync: ReturnType<typeof vi.fn>; isPending: boolean },
}));

vi.mock("sonner", () => ({ toast }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => "/meetings",
}));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push }) }));
vi.mock("@/hooks/use-projects", () => ({ useProjects: () => ({ projects: [] }) }));
const accounts = vi.hoisted(() => ({ connect: vi.fn(), bridge: false }));
vi.mock("@/hooks/use-connected-accounts", () => ({
  useConnectedAccounts: () => ({ connect: accounts.connect, isConnecting: false }),
}));
// Google signs in through the deployment's own app, Microsoft has none set up.
vi.mock("@/hooks/use-integration-setup", () => ({
  useIntegrationSetup: (provider: string) => ({
    data: {
      bridge_status: accounts.bridge ? "ready" : "disabled",
      oauth_client_status: provider === "google" ? "ready" : "missing",
    },
  }),
}));
vi.mock("@/components/vault/connected-account-setup", () => ({
  ConnectedAccountSetup: ({
    target,
    onClose,
  }: {
    target: { provider: string; products: string[] };
    onClose: () => void;
  }) => (
    <button onClick={onClose}>{`setup ${target.provider} ${target.products.join(",")}`}</button>
  ),
}));
vi.mock("@/hooks/use-url-state", () => ({ useUrlState: () => [state.tab, state.setTab] }));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: () => state.admin }),
  useAgents: () => ({
    agents: [
      // The starter is the AgenticOS agent a bot is sent as when none is picked.
      {
        id: "a0",
        slug: "agenticos",
        name: "AgenticOS agent",
        is_starter: true,
        current_version_id: "v0",
      },
      { id: "a1", slug: "sales", name: "Sales", current_version_id: "v1" },
      { id: "a2", slug: "draft", name: "Draft", current_version_id: null },
    ],
  }),
}));
vi.mock("@/hooks/use-meetings", () => ({
  useMeetings: () => ({
    meetings: [],
    total: 0,
    hasMore: false,
    loadMore: vi.fn(),
    isLoadingMore: false,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
  useMeetingAccount: () => ({
    status: {
      data: state.account,
      error: state.accountError,
      isFetching: state.fetchingAccount,
      refetch: state.refetchAccount,
    },
    connect: { mutateAsync: state.connect },
    disconnect: { mutateAsync: state.disconnect },
  }),
  useSendBot: () => mutation(),
  useMeetingReadiness: () => ({ data: undefined }),
  useFileRemovals: () => ({ data: state.removals }),
  useRetryFileRemoval: () => mutation(),
  useUpcomingMeetings: () => ({
    upcoming: state.upcoming,
    isLoading: state.isLoading,
    error: state.error,
    refetch: state.refetch,
    send: mutation(),
    skip: mutation(),
  }),
  useCalendarSettings: () => ({ settings: state.settings, save: state.save, follow: mutation() }),
}));

const rule: CalendarSettings = {
  auto_join: "all",
  agent_id: null,
  series_keys: [],
  synced_at: null,
  sync_error: null,
};

const call: UpcomingMeeting = {
  event_key: "a:e1",
  series_key: null,
  title: "Launch review",
  platform: "google_meet",
  url: "https://meet.google.com/abc-defg-hij",
  starts_at: "2026-12-14T10:00:00Z",
  ends_at: "2026-12-14T11:00:00Z",
  attendees: ["ana@example.com"],
  one_on_one: false,
  declined: false,
  cancelled: false,
  rule_sends_bot: true,
  join: null,
};

const calendar = (changes: Partial<UpcomingMeetings> = {}): UpcomingMeetings => ({
  items: [call],
  calendars: 2,
  errors: [],
  incomplete: 0,
  settings: rule,
  ...changes,
});

beforeEach(() => {
  state.admin = true;
  state.account = { account_id: null, can_connect: true };
  state.accountError = null;
  state.fetchingAccount = false;
  accounts.bridge = false;
  vi.clearAllMocks();
  state.removals = undefined;
  state.tab = null;
  state.upcoming = calendar();
  state.isLoading = false;
  state.error = null;
  state.settings = rule;
  state.save = { mutateAsync: vi.fn().mockResolvedValue(rule), isPending: false };
});

describe("the calendar rule", () => {
  it("saves another rule, keeping the agent", async () => {
    state.settings = { ...rule, agent_id: "a1" };
    render(<CalendarRule />);

    await userEvent.click(screen.getByRole("combobox", { name: "Send a bot on its own to" }));
    await userEvent.click(screen.getByRole("option", { name: "The series I pick" }));

    expect(state.save.mutateAsync).toHaveBeenCalledWith({ auto_join: "selected", agent_id: "a1" });
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Calendar rule saved"));
  });

  it("saves the agent, offering only published ones and the default", async () => {
    render(<CalendarRule />);

    await userEvent.click(screen.getByRole("combobox", { name: "From the agent" }));
    expect(screen.queryByRole("option", { name: "Draft" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("option", { name: "Sales" }));
    expect(state.save.mutateAsync).toHaveBeenCalledWith({ auto_join: "all", agent_id: "a1" });
  });

  it("offers no draft even when the rule names one, and goes back to the default", async () => {
    state.settings = { ...rule, agent_id: "a2" };
    render(<CalendarRule />);

    await userEvent.click(screen.getByRole("combobox", { name: "From the agent" }));
    expect(screen.queryByRole("option", { name: "Draft" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("option", { name: "AgenticOS agent" }));
    expect(state.save.mutateAsync).toHaveBeenCalledWith({ auto_join: "all", agent_id: null });
  });

  it("says why the rule was not saved", async () => {
    state.save.mutateAsync.mockRejectedValue(new ApiError(400, "No such agent"));
    render(<CalendarRule />);

    await userEvent.click(screen.getByRole("combobox", { name: "Send a bot on its own to" }));
    await userEvent.click(screen.getByRole("option", { name: "No calls" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("waits for the rule before it can be changed", () => {
    state.settings = null;
    render(<CalendarRule />);

    expect(screen.getByRole("combobox", { name: "Send a bot on its own to" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "From the agent" })).toBeDisabled();
  });
});

describe("the calendar tab", () => {
  it("lists the week's calls under the rule", () => {
    render(<UpcomingCalls />);

    expect(screen.getByText("1 call this week")).toBeVisible();
    expect(screen.getByText("Launch review")).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Send a bot on its own to" })).toBeVisible();
  });

  it("says when there is no call this week", () => {
    state.upcoming = calendar({ items: [] });
    render(<UpcomingCalls />);

    expect(screen.getByText("No calls this week")).toBeVisible();
  });

  it("names the calendars it could not read and reads again", () => {
    state.upcoming = calendar({ errors: ["Outlook: token expired"] });
    render(<UpcomingCalls />);

    expect(screen.getByText("Some calendars could not be read")).toBeVisible();
    expect(screen.getByText("Outlook: token expired")).toBeVisible();
    expect(screen.getByText("Launch review")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.refetch).toHaveBeenCalled();
  });

  it("lists no call when no calendar could be read", () => {
    state.upcoming = calendar({ calendars: 1, errors: ["Google: refused"] });
    render(<UpcomingCalls />);

    expect(screen.getByText("None of your calendars could be read")).toBeVisible();
    expect(screen.queryByText("Launch review")).not.toBeInTheDocument();
    expect(screen.queryByText("No calls this week")).not.toBeInTheDocument();
  });

  it("says when a calendar holds more calls than one read takes", () => {
    state.upcoming = calendar({ incomplete: 2 });
    render(<UpcomingCalls />);

    expect(screen.getByText(/2 calendars hold more calls than one read takes/)).toBeVisible();
  });

  it("connects a calendar from the page itself when none is connected", () => {
    state.upcoming = calendar({ calendars: 0, items: [] });
    render(<UpcomingCalls />);

    fireEvent.click(screen.getByRole("button", { name: "Connect an account" }));
    const dialog = within(screen.getByRole("dialog", { name: "Connect a calendar" }));
    const row = (name: string) => within(dialog.getByText(name).closest("li") as HTMLElement);
    fireEvent.click(row("Google Calendar").getByRole("button", { name: "Connect" }));
    expect(accounts.connect).toHaveBeenCalledWith("/", {
      provider: "google",
      products: ["google_calendar"],
      write: false,
    });
    expect(push).not.toHaveBeenCalled();

    // With no sign-in app for the provider, its setup opens instead.
    fireEvent.click(row("Outlook Calendar").getByRole("button", { name: "Connect" }));
    fireEvent.click(screen.getByRole("button", { name: "setup microsoft outlook_calendar" }));
    expect(screen.queryByText("setup microsoft outlook_calendar")).not.toBeInTheDocument();
    expect(accounts.connect).toHaveBeenCalledTimes(1);
  });

  it("uses the bridge for calendar read access when available", () => {
    accounts.bridge = true;
    state.upcoming = calendar({ calendars: 0, items: [] });
    render(<UpcomingCalls />);
    fireEvent.click(screen.getByRole("button", { name: "Connect an account" }));
    const row = screen.getByText("Google Calendar").closest("li")!;
    fireEvent.click(within(row).getByRole("button", { name: "Connect" }));
    expect(accounts.connect).toHaveBeenCalledWith("/", {
      credentials_source: "agenticos",
      provider: "google",
      products: ["google_calendar"],
      write: false,
    });
  });

  it("waits while the calendar is read", () => {
    state.upcoming = undefined;
    state.isLoading = true;
    render(<UpcomingCalls />);

    expect(screen.queryByText("Coming up")).toBeInTheDocument();
    expect(screen.queryByText("Launch review")).not.toBeInTheDocument();
  });

  it("offers to read the calendar again when it failed", () => {
    state.error = new Error("down");
    render(<UpcomingCalls />);

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.refetch).toHaveBeenCalled();
  });
});

describe("the Meetings page", () => {
  it("only lets an administrator open the organization account settings", () => {
    state.admin = false;
    render(<MeetingsPage />);
    expect(screen.queryByRole("button", { name: "Google Meet account" })).not.toBeInTheDocument();
  });
  it("opens the administrator's dedicated browser", async () => {
    state.connect.mockResolvedValue({ run_id: "sign-in-meet-42", call_id: "sign-in" });
    render(<MeetingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Google Meet account" }));
    fireEvent.click(screen.getByRole("button", { name: "Connect account" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/browse/sign-in-meet-42/sign-in"));
  });
  it("requires a second click before disconnecting the account shown", async () => {
    state.account.account_id = "a1";
    render(<MeetingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Google Meet account" }));
    fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    expect(state.disconnect).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Disconnect account" }));
    await waitFor(() => expect(state.disconnect).toHaveBeenCalledWith("a1"));
  });
  it("waits for the account and retries a failed status check", () => {
    state.fetchingAccount = true;
    const { rerender } = render(<MeetingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Google Meet account" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("status")).toBeVisible();
    expect(dialog.queryByRole("button", { name: "Connect account" })).toBeNull();

    state.fetchingAccount = false;
    state.accountError = new Error("offline");
    rerender(<MeetingsPage />);
    expect(dialog.getByRole("alert")).toBeVisible();
    fireEvent.click(dialog.getByRole("button", { name: "Retry" }));
    expect(state.refetchAccount).toHaveBeenCalledOnce();
  });

  it("refreshes account settings if opening the sign-in browser fails", async () => {
    state.connect.mockRejectedValueOnce(new ApiError(409, "Account changed"));
    render(<MeetingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Google Meet account" }));
    fireEvent.click(screen.getByRole("button", { name: "Connect account" }));
    await waitFor(() => expect(state.refetchAccount).toHaveBeenCalledOnce());
    expect(toast.error).toHaveBeenCalledOnce();
    expect(push).not.toHaveBeenCalled();
  });

  it("requires confirmation again when the account could not be disconnected", async () => {
    state.account.account_id = "a1";
    state.disconnect.mockRejectedValueOnce(new ApiError(409, "Account changed"));
    render(<MeetingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Google Meet account" }));
    fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    fireEvent.click(screen.getByRole("button", { name: "Disconnect account" }));
    await waitFor(() => expect(state.refetchAccount).toHaveBeenCalledOnce());
    expect(toast.error).toHaveBeenCalledOnce();
    expect(screen.getByRole("button", { name: "Disconnect" })).toBeVisible();
    expect(state.disconnect).toHaveBeenCalledOnce();
  });

  it("explains a missing administrator browser", () => {
    state.account.can_connect = false;
    render(<MeetingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Google Meet account" }));
    expect(screen.getByText(/sign-in browser must be configured/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Connect account" })).not.toBeInTheDocument();
  });

  it("opens on the meetings and switches to the calendar", async () => {
    render(<MeetingsPage />);

    expect(screen.getByRole("tab", { name: "Meetings" })).toHaveAttribute("data-state", "active");
    await userEvent.click(screen.getByRole("tab", { name: "Calendar" }));
    expect(state.setTab).toHaveBeenCalledWith("calendar");
  });

  it("opens on the calendar from the link and goes back to the meetings", async () => {
    state.tab = "calendar";
    render(<MeetingsPage />);

    expect(screen.getByText("Launch review")).toBeVisible();
    await userEvent.click(screen.getByRole("tab", { name: "Meetings" }));
    expect(state.setTab).toHaveBeenCalledWith(null);
  });

  it("says above the meetings which deleted ones still have files in storage", () => {
    state.removals = [
      {
        id: "r1",
        meeting_id: "m1",
        whole: true,
        meeting_created_at: "2026-12-12T09:00:00Z",
        status: "failed",
        error: "The removal stopped before it finished",
        created_at: "2026-12-12T10:00:00Z",
        finished_at: null,
      },
    ];
    render(<MeetingsPage />);

    expect(screen.getByText(/its recorded audio is still in file storage/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });

  it("opens the dialog that sends a bot, and closes it", async () => {
    render(<MeetingsPage />);

    fireEvent.click(screen.getByRole("button", { name: "Send bot" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

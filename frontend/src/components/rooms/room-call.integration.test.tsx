import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CallClock } from "./call-parts";
import { RoomCallBar } from "./room-call-bar";
import { RoomCallButton } from "./room-call-button";
import { RoomCallCard } from "./room-call-card";
import { RoomCallPanel } from "./room-call-panel";
import { apiClient, ApiError } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { useRoomCallStore } from "@/stores/room-call-store";
import { ADA, activity, GRACE } from "@/test-utils/room-activity";
import { room } from "@/test-utils/rooms";
import type { RoomActivity } from "@/types/room-activity";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), put: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/components/public-config/public-config-provider", () => ({
  usePublicConfig: () => ({ wsUrl: "ws://api" }),
}));

let now: RoomActivity;
const join = vi.fn();
const leave = vi.fn();
const toggleMute = vi.fn();
const LIVE = { id: "c-1", started_at: "2026-12-14T09:00:00Z", people: [GRACE], notes: "" };

const show = (ui: React.ReactNode) =>
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      {ui}
    </QueryClientProvider>,
  );

beforeEach(() => {
  vi.resetAllMocks();
  now = activity();
  vi.mocked(apiClient.get).mockImplementation(async () => now);
  useOrgStore.setState({ activeOrgId: "o-1" });
  useAuthStore.setState({ accessToken: "t" });
  useRoomCallStore.setState({
    room: null,
    joined: false,
    muted: false,
    peers: [],
    mine: null,
    docked: null,
    problem: null,
    news: 0,
    notes: { latest: null, saving: Promise.resolve() },
    join,
    leave,
    toggleMute,
  });
});

describe("a room's call (#3902)", () => {
  it("starts from the header, in the reader's organization", async () => {
    show(<RoomCallButton room={room()} />);
    await userEvent.click(screen.getByRole("button", { name: "Start a voice call" }));
    expect(join).toHaveBeenCalledWith(
      { id: "r-launch", name: "Launch" },
      "ws://api/api/v1/ws/agent?organization_id=o-1",
      "t",
    );
  });

  it("is joined where people already talk, and not offered to somebody in it", async () => {
    now = activity({ call: LIVE });
    useOrgStore.setState({ activeOrgId: null });
    show(
      <>
        <RoomCallButton room={room()} />
        <RoomCallPanel room={room()} />
      </>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Join" }));
    expect(join).toHaveBeenCalledWith(expect.anything(), "ws://api/api/v1/ws/agent", "t");
    expect(screen.getByText("1 person talking")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Start a voice call" })).toBeNull();
    act(() => useRoomCallStore.setState({ room: { id: "r-launch", name: "Launch" } }));
    expect(screen.queryByRole("button", { name: "Join" })).toBeNull();
    expect(screen.getByRole("button", { name: "Leave" })).toBeVisible();
  });

  it("shows in the room who talks and for how long, and then does not float over it", async () => {
    vi.setSystemTime(new Date("2026-12-14T10:02:03Z"));
    now = activity({ call: { ...LIVE, people: [ADA, GRACE] } });
    useAuthStore.setState({ user: { id: ADA.user_id } as never });
    useRoomCallStore.setState({ room: { id: "r-launch", name: "Launch" }, muted: true });
    const { rerender } = show(
      <>
        <RoomCallBar />
        <RoomCallPanel room={room()} />
      </>,
    );
    expect(await screen.findByRole("timer")).toHaveTextContent("1:02:03");
    expect(screen.getAllByRole("region", { name: "Voice call in Launch" })).toHaveLength(1);
    expect(screen.getByRole("status")).toHaveTextContent("Connecting…");
    act(() => useRoomCallStore.setState({ joined: true, callId: "c-1" }));
    expect(screen.getByRole("status")).toHaveTextContent("Waiting for others");
    act(() =>
      useRoomCallStore.setState({
        peers: [{ peer: "tab-g", person: GRACE, stream: null, failed: false }],
      }),
    );
    expect(screen.getByRole("status")).toHaveTextContent("2 people talking");
    expect(screen.getAllByRole("listitem").map((row) => row.textContent)).toEqual([
      expect.stringContaining("Ada"),
      expect.stringContaining("Grace"),
    ]);
    // Leaving the room's page brings the call back over whatever page comes next.
    rerender(
      <QueryClientProvider client={new QueryClient()}>
        <RoomCallBar />
      </QueryClientProvider>,
    );
    expect(await screen.findByRole("region", { name: "Voice call in Launch" })).toBeVisible();
    vi.useRealTimers();
  });

  it("offers nobody to join a call in an archived room, and shows nothing without one", async () => {
    now = activity({ call: LIVE });
    const { unmount } = show(<RoomCallPanel room={room({ is_archived: true })} />);
    expect(await screen.findByRole("region", { name: "Voice call in Launch" })).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
    unmount();
    now = activity();
    const { container } = show(<RoomCallPanel room={room()} />);
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
    expect(container).toBeEmptyDOMElement();
  });

  it("counts how long a call has gone on", () => {
    vi.useFakeTimers({ now: Date.parse(LIVE.started_at) + 59_000 });
    try {
      show(<CallClock startedAt={LIVE.started_at} />);
      expect(screen.getByRole("timer")).toHaveTextContent("0:59");
      act(() => vi.advanceTimersByTime(1000));
      expect(screen.getByRole("timer")).toHaveTextContent("1:00");
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps in the conversation that a call goes on, and then who took part", async () => {
    const held = {
      id: "c-1",
      message_id: "m-1",
      started_at: LIVE.started_at,
      minutes: null,
      people: [ADA, GRACE],
      notes: "",
    };
    now = activity({ call: LIVE, calls: [held] });
    const { unmount } = show(<RoomCallCard roomId="r-launch" held={held} />);
    expect(await screen.findByRole("region", { name: "Voice call in progress" })).toBeVisible();
    expect(screen.getByRole("timer")).toBeVisible();
    unmount();
    now = activity();
    show(
      <RoomCallCard roomId="r-launch" held={{ ...held, minutes: 12, notes: "Ship on Friday" }} />,
    );
    expect(screen.getByRole("region", { name: "Voice call ended" })).toBeVisible();
    expect(screen.getByText("12 minutes · Ada, Grace")).toBeVisible();
    expect(screen.getByText("Notes, kept as a decision")).toBeVisible();
    expect(screen.getByText("Ship on Friday")).toBeVisible();
  });

  it("stays over every page with who is in it, and ends with the tab", async () => {
    useRoomCallStore.setState({ room: { id: "r-launch", name: "Launch" } });
    show(<RoomCallBar />);
    expect(screen.getByRole("status")).toHaveTextContent("Connecting…");
    act(() => useRoomCallStore.setState({ joined: true, callId: "c-1" }));
    expect(screen.getByRole("status")).toHaveTextContent("Waiting for others");
    const stream = {} as MediaStream;
    act(() =>
      useRoomCallStore.setState({
        muted: true,
        peers: [{ peer: "tab-g", person: GRACE, stream, failed: true }],
      }),
    );
    expect(screen.getByRole("status")).toHaveTextContent("Grace");
    expect(screen.getByRole("alert")).toHaveTextContent("No sound with Grace");
    expect(document.querySelector("audio")!.srcObject).toBe(stream);
    await userEvent.click(screen.getByRole("button", { name: "Unmute" }));
    expect(toggleMute).toHaveBeenCalled();
    window.dispatchEvent(new Event("pagehide"));
    expect(leave).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Leave" }));
    await waitFor(() => expect(leave).toHaveBeenCalledTimes(2));
  });

  it("saves the notes as the reader leaves them, and tells the call to wait for them", async () => {
    now = activity({ call: { ...LIVE, notes: "Ship" } });
    useRoomCallStore.setState({
      room: { id: "r-launch", name: "Launch" },
      joined: true,
      callId: "c-1",
    });
    show(<RoomCallBar />);
    await userEvent.click(screen.getByRole("button", { name: "Notes" }));
    const notes = screen.getByRole("textbox", { name: "Notes" });
    await waitFor(() => expect(notes).toHaveValue("Ship"));
    fireEvent.blur(notes);
    expect(apiClient.put).not.toHaveBeenCalled();
    await userEvent.type(notes, " Friday");
    vi.mocked(apiClient.put).mockRejectedValueOnce(new ApiError(404, "No call"));
    fireEvent.blur(notes);
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(notes).toHaveValue("Ship Friday");
    let written!: () => void;
    vi.mocked(apiClient.put).mockReturnValueOnce(new Promise<void>((done) => (written = done)));
    await userEvent.click(notes);
    await userEvent.click(screen.getByRole("button", { name: "Leave" }));
    expect(apiClient.put).toHaveBeenLastCalledWith("/rooms/r-launch/call/notes", {
      notes: "Ship Friday",
      written_over: "Ship",
      call_id: "c-1",
    });
    // It stops at once; the store holds the goodbye until what it was handed is done.
    expect(leave).toHaveBeenCalledTimes(1);
    const after = vi.fn();
    void leave.mock.calls[0]![0].then(after);
    await new Promise((settled) => setTimeout(settled, 0));
    expect(after).not.toHaveBeenCalled();
    written();
    await waitFor(() => expect(after).toHaveBeenCalled());
  });

  it("keeps what is written while an earlier note is being saved, and saves it after", async () => {
    now = activity({ call: LIVE });
    useRoomCallStore.setState({
      room: { id: "r-launch", name: "Launch" },
      joined: true,
      callId: "c-1",
    });
    show(<RoomCallBar />);
    await userEvent.click(screen.getByRole("button", { name: "Notes" }));
    const notes = screen.getByRole("textbox", { name: "Notes" });
    let written!: () => void;
    vi.mocked(apiClient.put).mockReturnValueOnce(new Promise<void>((done) => (written = done)));
    await userEvent.type(notes, "Ship");
    fireEvent.blur(notes);
    await waitFor(() => expect(apiClient.put).toHaveBeenCalledTimes(1));
    await userEvent.type(notes, " Friday");
    fireEvent.blur(notes);
    await new Promise((settled) => setTimeout(settled, 0));
    expect(apiClient.put).toHaveBeenCalledTimes(1);
    now = activity({ call: { ...LIVE, notes: "Ship" } });
    let last!: () => void;
    vi.mocked(apiClient.put).mockReturnValueOnce(new Promise<void>((done) => (last = done)));
    written();
    await waitFor(() =>
      expect(apiClient.put).toHaveBeenLastCalledWith("/rooms/r-launch/call/notes", {
        notes: "Ship Friday",
        // Over what this edit saved before it, so nothing of Grace's is lost.
        written_over: "Ship",
        call_id: "c-1",
      }),
    );
    await new Promise((settled) => setTimeout(settled, 0));
    expect(notes).toHaveValue("Ship Friday");
    now = activity({ call: { ...LIVE, notes: "Ship Friday." } });
    last();
    // Saved and untouched since: what the room keeps is shown again.
    await waitFor(() => expect(notes).toHaveValue("Ship Friday."));
  });

  it("saves the first text again when it is put back before the change was kept", async () => {
    now = activity({ call: { ...LIVE, notes: "Ship" } });
    useRoomCallStore.setState({
      room: { id: "r-launch", name: "Launch" },
      joined: true,
      callId: "c-1",
    });
    const { unmount } = show(<RoomCallBar />);
    await userEvent.click(screen.getByRole("button", { name: "Notes" }));
    const notes = screen.getByRole("textbox", { name: "Notes" });
    await waitFor(() => expect(notes).toHaveValue("Ship"));
    let written!: () => void;
    vi.mocked(apiClient.put).mockReturnValueOnce(new Promise<void>((done) => (written = done)));
    fireEvent.change(notes, { target: { value: "Stop" } });
    fireEvent.blur(notes);
    await waitFor(() => expect(apiClient.put).toHaveBeenCalledTimes(1));
    fireEvent.change(notes, { target: { value: "Ship" } });
    fireEvent.blur(notes);
    // A page without the bar hangs up, once what is being saved is kept.
    unmount();
    const after = vi.fn();
    void leave.mock.calls[0]![0].then(after);
    written();
    await waitFor(() => expect(after).toHaveBeenCalled());
    expect(apiClient.put).toHaveBeenLastCalledWith(
      "/rooms/r-launch/call/notes",
      expect.objectContaining({ notes: "Ship", written_over: "Stop" }),
    );
  });

  it("says why a call ended by itself, once", () => {
    show(<RoomCallBar />);
    act(() => useRoomCallStore.setState({ problem: "dropped" }));
    expect(toast.error).toHaveBeenLastCalledWith(expect.stringContaining("connection was lost"));
    act(() => useRoomCallStore.setState({ problem: { refused: "This call is full" } }));
    expect(toast.error).toHaveBeenLastCalledWith("This call is full");
    expect(useRoomCallStore.getState().problem).toBeNull();
  });
});

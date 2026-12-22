import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { RoomCallBar } from "./room-call-bar";
import { RoomCallButton } from "./room-call-button";
import { apiClient, ApiError } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { useRoomCallStore } from "@/stores/room-call-store";
import { activity, GRACE } from "@/test-utils/room-activity";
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
const LIVE = { id: "c-1", started_at: "", people: [GRACE], notes: "" };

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
    problem: null,
    news: 0,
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
    show(<RoomCallButton room={room()} />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Join the call with 1 person" }),
    );
    expect(join).toHaveBeenCalledWith(expect.anything(), "ws://api/api/v1/ws/agent", "t");
    act(() => useRoomCallStore.setState({ room: { id: "r-launch", name: "Launch" } }));
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("stays over every page with who is in it, and ends with the tab", async () => {
    useRoomCallStore.setState({ room: { id: "r-launch", name: "Launch" } });
    show(<RoomCallBar />);
    expect(screen.getByRole("status")).toHaveTextContent("Connecting…");
    act(() => useRoomCallStore.setState({ joined: true }));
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

  it("saves the notes as the reader leaves them, and before they leave the call", async () => {
    now = activity({ call: { ...LIVE, notes: "Ship" } });
    useRoomCallStore.setState({ room: { id: "r-launch", name: "Launch" }, joined: true });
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
    });
    expect(leave).not.toHaveBeenCalled();
    written();
    await waitFor(() => expect(leave).toHaveBeenCalled());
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

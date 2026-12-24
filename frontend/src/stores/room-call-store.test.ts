import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useRoomCallStore } from "./room-call-store";

const GRACE = { user_id: "u-grace", name: "Grace", has_avatar: false, avatar_color: null };
const ROOM = { id: "r-1", name: "Launch" };

class FakePeer {
  static made: FakePeer[] = [];
  onicecandidate: ((event: { candidate: unknown }) => void) | null = null;
  ontrack: ((event: { streams: unknown[] }) => void) | null = null;
  onconnectionstatechange: (() => void) | null = null;
  connectionState = "new";
  localDescription: { type: string } | null = null;
  remoteDescription: { type: string } | null = null;
  addTrack = vi.fn();
  addIceCandidate = vi.fn(async () => undefined);
  close = vi.fn();
  constructor(readonly config: unknown) {
    FakePeer.made.push(this);
  }
  setLocalDescription = async () => {
    this.localDescription = { type: this.remoteDescription ? "answer" : "offer" };
  };
  setRemoteDescription = async (description: { type: string }) => {
    this.remoteDescription = description;
  };
}

class FakeSocket {
  static last: FakeSocket;
  static OPEN = 1;
  readyState = 1;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  sent: { type: string; [key: string]: unknown }[] = [];
  close = vi.fn();
  constructor(
    readonly url: string,
    readonly protocols?: string[],
  ) {
    FakeSocket.last = this;
  }
  send(raw: string) {
    this.sent.push(JSON.parse(raw));
  }
}

const track = { stop: vi.fn(), enabled: true };
const stream = { getTracks: () => [track], getAudioTracks: () => [track] };
const getUserMedia = vi.fn();
const store = () => useRoomCallStore.getState();

async function hear(type: string, data?: object) {
  FakeSocket.last.onmessage!({ data: JSON.stringify({ type, data }) });
  await vi.waitFor(() => undefined);
  await new Promise((settled) => setTimeout(settled, 0));
}

async function join(token: string | null = "t") {
  await store().join(ROOM, "ws://api/ws", token);
  FakeSocket.last.onopen!();
}

beforeEach(() => {
  FakePeer.made = [];
  track.enabled = true;
  track.stop.mockClear();
  getUserMedia.mockReset().mockResolvedValue(stream);
  vi.stubGlobal("RTCPeerConnection", FakePeer);
  vi.stubGlobal("WebSocket", FakeSocket);
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia } });
});

afterEach(() => {
  store().leave();
  useRoomCallStore.setState({ problem: null });
  vi.unstubAllGlobals();
});

describe("a call in a room (#3902)", () => {
  it("offers itself to everybody already there, over a socket of its own", async () => {
    await join();
    expect(FakeSocket.last.protocols).toEqual(["access_token.t", "chat"]);
    expect(FakeSocket.last.sent).toEqual([{ type: "call_join", conversation_id: "r-1" }]);
    await hear("call_joined", {
      call_id: "c-1",
      peers: [{ peer: "tab-g", person: GRACE }],
      ice_servers: [{ urls: ["stun:x"] }],
    });
    expect(store()).toMatchObject({ joined: true, callId: "c-1", room: ROOM });
    expect(FakePeer.made[0]!.config).toEqual({ iceServers: [{ urls: ["stun:x"] }] });
    expect(FakeSocket.last.sent.at(-1)).toEqual({
      type: "call_signal",
      to: "tab-g",
      signal: { description: { type: "offer" } },
    });

    const [peer] = FakePeer.made;
    peer!.onicecandidate!({ candidate: null });
    peer!.onicecandidate!({ candidate: { toJSON: () => ({ candidate: "c" }) } });
    expect(FakeSocket.last.sent.at(-1)).toMatchObject({
      signal: { candidate: { candidate: "c" } },
    });
    await hear("call_signal", { from: "tab-g", signal: { candidate: { candidate: "early" } } });
    expect(peer!.addIceCandidate).not.toHaveBeenCalled();
    await hear("call_signal", { from: "tab-g", signal: { description: { type: "answer" } } });
    await hear("call_signal", { from: "tab-g", signal: { candidate: { candidate: "late" } } });
    expect(peer!.addIceCandidate.mock.calls).toEqual([
      [{ candidate: "early" }],
      [{ candidate: "late" }],
    ]);
    peer!.ontrack!({ streams: [] });
    expect(store().peers[0]!.stream).toBeNull();
    peer!.ontrack!({ streams: [stream] });
    peer!.connectionState = "failed";
    peer!.onconnectionstatechange!();
    expect(store().peers).toEqual([{ peer: "tab-g", person: GRACE, stream, failed: true }]);
  });

  it("keeps one place for a browser announced twice, beside the others", async () => {
    await join();
    await hear("call_joined", { peers: [], ice_servers: [] });
    for (const peer of ["tab-g", "tab-l", "tab-g"]) {
      await hear("call_peer", { peer, person: GRACE });
    }
    expect(store().peers.map((one) => one.peer)).toEqual(["tab-l", "tab-g"]);
  });

  it("answers a newcomer's offer and lets go of whoever leaves", async () => {
    await join(null);
    expect(FakeSocket.last.protocols).toBeUndefined();
    await hear("call_joined", { peers: [], ice_servers: [] });
    await hear("call_peer", { peer: "tab-g", person: GRACE });
    await hear("call_signal", { from: "tab-g", signal: { description: { type: "offer" } } });
    expect(FakeSocket.last.sent.at(-1)).toMatchObject({
      signal: { description: { type: "answer" } },
    });
    await hear("presence");
    await hear("room_activity", {});
    expect(store().news).toBeGreaterThan(0);
    await hear("call_peer", { peer: "tab-g", person: null });
    expect(FakePeer.made[0]!.close).toHaveBeenCalled();
    expect(store().peers).toEqual([]);
  });

  it("goes on when one signal cannot be used", async () => {
    await join();
    await hear("call_signal", { from: "tab-g" });
    await hear("call_joined", { peers: [], ice_servers: [] });
    expect(store().joined).toBe(true);
  });

  it("mutes without leaving, and lets the microphone go when it does", async () => {
    await join();
    store().toggleMute();
    expect(track.enabled).toBe(false);
    store().toggleMute();
    expect([track.enabled, store().muted]).toEqual([true, false]);
    const socket = FakeSocket.last;
    // Joining the call it is already in changes nothing.
    await store().join(ROOM, "ws://api/ws", "t");
    expect(FakeSocket.last).toBe(socket);
    store().leave();
    expect(socket.sent.at(-1)).toEqual({ type: "call_leave" });
    expect(socket.close).toHaveBeenCalled();
    expect(track.stop).toHaveBeenCalled();
    expect(store()).toMatchObject({ room: null, problem: null });
  });

  it("stays in the call it leaves for another until its notes are written", async () => {
    await join();
    const first = FakeSocket.last;
    let written = () => {};
    void store().saveNotes("Ship", () => new Promise<void>((done) => (written = done)));
    await store().join({ id: "r-2", name: "Prices" }, "ws://api/ws", "t");
    expect(first.sent.at(-1)).not.toEqual({ type: "call_leave" });
    written();
    await vi.waitFor(() => expect(first.sent.at(-1)).toEqual({ type: "call_leave" }));
    expect(store().room?.id).toBe("r-2");
  });

  it("leaves at once while its socket is still connecting", async () => {
    await store().join(ROOM, "ws://api/ws", "t");
    const socket = FakeSocket.last;
    socket.readyState = 0;
    store().leave();
    expect(socket.sent).toEqual([]);
    expect([socket.onopen, socket.close.mock.calls.length]).toEqual([null, 1]);
    expect(track.stop).toHaveBeenCalled();
    expect(store().room).toBeNull();
  });

  it("stops listening at once, and is gone for the others once its notes are kept", async () => {
    await join();
    const socket = FakeSocket.last;
    let kept!: () => void;
    store().leave(new Promise<void>((done) => (kept = done)));
    expect(track.stop).toHaveBeenCalled();
    expect(store().room).toBeNull();
    expect(socket.close).not.toHaveBeenCalled();
    // A call joined meanwhile is another one, and stays.
    await join();
    kept();
    await vi.waitFor(() => expect(socket.close).toHaveBeenCalled());
    expect(socket.sent.at(-1)).toEqual({ type: "call_leave" });
    expect(FakeSocket.last.close).not.toHaveBeenCalled();
    expect(store().room).toEqual(ROOM);
  });

  it("does not wait for notes that never arrive, nor mind ones refused", async () => {
    await join();
    const refused = FakeSocket.last;
    store().leave(Promise.reject(new Error("offline")));
    await vi.waitFor(() => expect(refused.close).toHaveBeenCalled());
    await join();
    const stuck = FakeSocket.last;
    vi.useFakeTimers();
    store().leave(new Promise(() => undefined));
    await vi.advanceTimersByTimeAsync(5000);
    expect(stuck.close).toHaveBeenCalled();
    vi.useRealTimers();
  });

  it("starts muted when muted before the microphone was granted", async () => {
    let grant!: (value: unknown) => void;
    getUserMedia.mockReturnValueOnce(new Promise((resolve) => (grant = resolve)));
    const joining = store().join(ROOM, "ws://api/ws", "t");
    store().toggleMute();
    grant(stream);
    await joining;
    expect([store().muted, track.enabled]).toEqual([true, false]);
  });

  it("says why it ended when the reader did not end it", async () => {
    await join();
    await hear("call_refused", { message: "This call is full" });
    expect(store()).toMatchObject({ room: null, problem: { refused: "This call is full" } });
    await join();
    FakeSocket.last.onclose!();
    expect(store().problem).toBe("dropped");
    getUserMedia.mockRejectedValueOnce(new Error("denied"));
    await store().join(ROOM, "ws://api/ws", "t");
    expect(store()).toMatchObject({ room: null, problem: "microphone" });
  });

  it("drops a microphone granted after the reader changed their mind", async () => {
    for (const settle of ["resolve", "reject"] as const) {
      let answer!: Record<"resolve" | "reject", (value: unknown) => void>;
      getUserMedia.mockReturnValueOnce(
        new Promise((resolve, reject) => {
          answer = { resolve, reject };
        }),
      );
      const joining = store().join(ROOM, "ws://api/ws", "t");
      store().leave();
      answer[settle](stream);
      await joining;
      expect(store()).toMatchObject({ room: null, problem: null });
    }
    expect(track.stop).toHaveBeenCalledTimes(1);
  });
});

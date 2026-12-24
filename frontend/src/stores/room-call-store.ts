"use client";

import { create } from "zustand";

import type { ChatPerson } from "@/types/conversation";

/** Another browser in the call: whose it is, and the sound it sends once connected. */
export interface CallPeer {
  peer: string;
  person: ChatPerson;
  stream: MediaStream | null;
  /** The two browsers could not reach each other, which a TURN relay would fix. */
  failed: boolean;
}

/** Why a call ended other than by the reader leaving it. */
export type CallProblem = "microphone" | "dropped" | { refused: string };

interface RoomCallStore {
  room: { id: string; name: string } | null;
  joined: boolean;
  /** The call itself, which its notes name: another may follow it in the same room. */
  callId: string | null;
  muted: boolean;
  peers: CallPeer[];
  problem: CallProblem | null;
  /** The reader's own microphone, for the ring around their face; null outside a call. */
  mine: MediaStream | null;
  /** The room whose page shows the call itself, so it does not also float there. */
  docked: string | null;
  /** The notes on their way to the server, outliving the page they were written on. */
  notes: {
    /** The latest text sent and not yet answered; null once the room itself has it. */
    latest: string | null;
    saving: Promise<unknown>;
  };
  /** One write after another, so an older text never lands over a newer one. */
  saveNotes: (text: string, write: () => Promise<unknown>) => Promise<void>;
  /** Counts the room's news heard in the call, for whoever shows its notes. */
  news: number;
  join: (room: { id: string; name: string }, url: string, token: string | null) => Promise<void>;
  /**
   * Stop talking and listening at once. The others see the reader go once `after`
   * is done: the call's last notes, which nobody can write to a call that has ended.
   */
  leave: (after?: Promise<unknown>) => void;
  toggleMute: () => void;
  dock: (roomId: string | null) => void;
}

interface Wire {
  pc: RTCPeerConnection;
  /** Candidates that arrived before the description they belong to. */
  early: RTCIceCandidateInit[];
}

type Signal = { description: RTCSessionDescriptionInit } | { candidate: RTCIceCandidateInit };

/** How long the notes being saved as the reader leaves may keep them in the call. */
const LAST_NOTES_MS = 5000;

const NOBODY = {
  room: null,
  joined: false,
  callId: null,
  muted: false,
  peers: [],
  mine: null,
  notes: { latest: null, saving: Promise.resolve() },
};

/**
 * One voice call in a room, held outside any page so it goes on while its reader
 * looks elsewhere in the console.
 *
 * The call has a socket of its own: the room's chat closes its when another chat is
 * opened. The sound goes from browser to browser; the socket only introduces them.
 */
export const useRoomCallStore = create<RoomCallStore>((set, get) => {
  let socket: WebSocket | null = null;
  let microphone: MediaStream | null = null;
  let iceServers: RTCIceServer[] = [];
  const wires = new Map<string, Wire>();
  // Raised by every join and leave, so whatever an earlier one was waiting for is dropped.
  let generation = 0;

  const say = (type: string, fields: object) => {
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type, ...fields }));
  };
  const patch = (peer: string, change: Partial<CallPeer>) =>
    set((state) => ({
      peers: state.peers.map((one) => (one.peer === peer ? { ...one, ...change } : one)),
    }));

  function hangUp(problem: CallProblem | null, after?: Promise<unknown>) {
    generation += 1;
    for (const { pc } of wires.values()) pc.close();
    wires.clear();
    microphone?.getTracks().forEach((track) => track.stop());
    microphone = null;
    const closing = socket;
    socket = null;
    if (closing) {
      closing.onopen = null;
      closing.onclose = null;
      closing.onmessage = null;
      const close = () => {
        if (closing.readyState === WebSocket.OPEN)
          closing.send(JSON.stringify({ type: "call_leave" }));
        closing.close();
      };
      if (after === undefined) close();
      else {
        const waited = new Promise((done) => setTimeout(done, LAST_NOTES_MS));
        void Promise.race([after.catch(() => undefined), waited]).then(close);
      }
    }
    set({ ...NOBODY, problem });
  }

  function drop(peer: string) {
    wires.get(peer)?.pc.close();
    wires.delete(peer);
    set((state) => ({ peers: state.peers.filter((one) => one.peer !== peer) }));
  }

  function meet(peer: string, person: ChatPerson) {
    set((state) => ({
      peers: [
        ...state.peers.filter((one) => one.peer !== peer),
        { peer, person, stream: null, failed: false },
      ],
    }));
  }

  function wire(peer: string): Wire {
    const known = wires.get(peer);
    if (known) return known;
    const pc = new RTCPeerConnection({ iceServers });
    const made: Wire = { pc, early: [] };
    wires.set(peer, made);
    for (const track of microphone!.getTracks()) pc.addTrack(track, microphone!);
    pc.onicecandidate = ({ candidate }) => {
      if (candidate) say("call_signal", { to: peer, signal: { candidate: candidate.toJSON() } });
    };
    pc.ontrack = ({ streams }) => patch(peer, { stream: streams[0] ?? null });
    pc.onconnectionstatechange = () => patch(peer, { failed: pc.connectionState === "failed" });
    return made;
  }

  async function describe(peer: string, { pc }: Wire) {
    // With no argument the browser writes the offer or the answer that is due.
    await pc.setLocalDescription();
    say("call_signal", { to: peer, signal: { description: pc.localDescription } });
  }

  async function hear(peer: string, signal: Signal) {
    const met = wire(peer);
    if ("candidate" in signal) {
      if (met.pc.remoteDescription) await met.pc.addIceCandidate(signal.candidate);
      else met.early.push(signal.candidate);
      return;
    }
    await met.pc.setRemoteDescription(signal.description);
    for (const candidate of met.early.splice(0)) await met.pc.addIceCandidate(candidate);
    if (signal.description.type === "offer") await describe(peer, met);
  }

  async function handle(type: string, data: Record<string, unknown>) {
    if (type === "call_joined") {
      iceServers = data.ice_servers as RTCIceServer[];
      set({ joined: true, callId: data.call_id as string });
      // Only the newcomer offers, so no two offers cross.
      for (const { peer, person } of data.peers as { peer: string; person: ChatPerson }[]) {
        meet(peer, person);
        await describe(peer, wire(peer));
      }
    } else if (type === "call_peer") {
      const peer = data.peer as string;
      if (data.person) meet(peer, data.person as ChatPerson);
      else drop(peer);
    } else if (type === "call_signal") {
      await hear(data.from as string, data.signal as Signal);
    } else if (type === "room_activity") {
      set((state) => ({ news: state.news + 1 }));
    } else if (type === "call_refused") {
      hangUp({ refused: data.message as string });
    }
  }

  return {
    ...NOBODY,
    problem: null,
    docked: null,
    news: 0,
    join: async (room, url, token) => {
      if (get().room?.id === room.id) return;
      hangUp(null, get().notes.saving);
      const mine = generation;
      set({ room });
      let heard: MediaStream;
      try {
        heard = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true },
        });
      } catch {
        if (mine === generation) hangUp("microphone");
        return;
      }
      if (mine !== generation) {
        heard.getTracks().forEach((track) => track.stop());
        return;
      }
      microphone = heard;
      // Muted while the browser still asked for the microphone is muted now.
      heard.getAudioTracks().forEach((track) => {
        track.enabled = !get().muted;
      });
      set({ mine: heard });
      const opened = new WebSocket(url, token ? [`access_token.${token}`, "chat"] : undefined);
      socket = opened;
      opened.onopen = () => say("call_join", { conversation_id: room.id });
      opened.onclose = () => hangUp("dropped");
      // One at a time: a candidate must not overtake the offer it belongs to.
      let turn = Promise.resolve();
      opened.onmessage = (event: MessageEvent<string>) => {
        const frame = JSON.parse(event.data) as { type: string; data?: Record<string, unknown> };
        turn = turn
          .then(() => (mine === generation ? handle(frame.type, frame.data ?? {}) : undefined))
          // A peer that left between its signal and ours; the call goes on without it.
          .catch(() => undefined);
      };
    },
    saveNotes: async (latest, write) => {
      const written = get().notes.saving.then(write);
      const saving = written.catch(() => undefined);
      set({ notes: { latest, saving } });
      try {
        await written;
      } finally {
        if (get().notes.saving === saving) set({ notes: { latest: null, saving } });
      }
    },
    dock: (docked) => set({ docked }),
    leave: (after) => hangUp(null, after),
    toggleMute: () => {
      const muted = !get().muted;
      microphone?.getAudioTracks().forEach((track) => {
        track.enabled = !muted;
      });
      set({ muted });
    },
  };
});

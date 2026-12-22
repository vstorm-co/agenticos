"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { Mic, MicOff, NotebookPen, PhoneOff } from "lucide-react";
import { toast } from "sonner";

import { PersonFace } from "@/components/chat/person-face";
import { Button, Textarea } from "@/components/ui";
import { useRoomActivity } from "@/hooks/use-room-activity";
import { getErrorMessage } from "@/lib/api-error";
import { writeCallNotes } from "@/lib/room-activity-api";
import { roomHref } from "@/lib/room-links";
import { qk } from "@/lib/query-keys";
import { useRoomCallStore } from "@/stores/room-call-store";

const NOTES_MAX = 4000;

/**
 * The call the reader is in, over whatever page they are on: who, mute, notes, leave.
 *
 * It stands above where a chat's composer is, so writing goes on during a call.
 */
export function RoomCallBar() {
  const t = useTranslations("rooms.call");
  const { room, problem } = useRoomCallStore();
  useEffect(() => {
    if (problem === null) return;
    toast.error(typeof problem === "string" ? t(problem) : problem.refused);
    useRoomCallStore.setState({ problem: null });
  }, [problem, t]);
  return room && <CallBar key={room.id} room={room} />;
}

function CallBar({ room }: { room: { id: string; name: string } }) {
  const t = useTranslations("rooms.call");
  const { joined, muted, peers, news, leave, toggleMute } = useRoomCallStore();
  const queryClient = useQueryClient();
  // The room's page may be closed: the call hears its news and reads it for its notes.
  useEffect(() => {
    void queryClient.invalidateQueries({ queryKey: qk.rooms.activityOf(room.id) });
  }, [news, room.id, queryClient]);
  const saving = useRef<Promise<void>>(Promise.resolve());
  const [noting, setNoting] = useState(false);
  const failed = peers.filter((peer) => peer.failed).map((peer) => peer.person.name);
  // Closing the tab hangs up; the others would otherwise wait for its heartbeat to end.
  useEffect(() => {
    window.addEventListener("pagehide", leave);
    return () => window.removeEventListener("pagehide", leave);
  }, [leave]);
  return (
    <section
      aria-label={t("in", { name: room.name })}
      className="bg-popover fixed inset-x-3 bottom-[calc(5.5rem+var(--safe-bottom,0px))] z-40 mx-auto max-w-md space-y-2 rounded-2xl border p-3 shadow-lg md:right-4 md:bottom-28 md:left-auto md:mx-0 md:w-96"
    >
      <div className="flex items-center gap-2">
        <div className="min-w-0 flex-1">
          <Link
            href={roomHref(room.id)}
            className="block truncate text-sm font-medium hover:underline"
          >
            {room.name}
          </Link>
          <p role="status" className="text-muted-foreground truncate text-xs">
            {!joined
              ? t("connecting")
              : peers.length === 0
                ? t("alone")
                : peers.map((peer) => peer.person.name).join(", ")}
          </p>
        </div>
        <span className="flex -space-x-1.5" aria-hidden>
          {peers.slice(0, 4).map(({ peer, person }) => (
            <PersonFace
              key={peer}
              person={person}
              className="ring-popover size-7 text-[9px] ring-2"
            />
          ))}
        </span>
      </div>
      {failed.length > 0 && (
        <p role="alert" className="text-destructive-ink text-xs">
          {t("unreachable", { names: failed.join(", ") })}
        </p>
      )}
      {noting && <CallNotes roomId={room.id} onSaving={(saved) => (saving.current = saved)} />}
      <div className="flex gap-2">
        <Button
          variant="outline"
          size="sm"
          aria-pressed={muted}
          onClick={toggleMute}
          className="touch:min-h-11 flex-1"
        >
          {muted ? <MicOff aria-hidden /> : <Mic aria-hidden />}
          {muted ? t("unmute") : t("mute")}
        </Button>
        <Button
          variant="outline"
          size="sm"
          aria-expanded={noting}
          disabled={!joined}
          onClick={() => setNoting(!noting)}
          className="touch:min-h-11 flex-1"
        >
          <NotebookPen aria-hidden />
          {t("notes")}
        </Button>
        <Button
          variant="destructive"
          size="sm"
          // The notes go before the last person does: after that the call has ended.
          onClick={() => void saving.current.then(leave)}
          className="touch:min-h-11 flex-1"
        >
          <PhoneOff aria-hidden />
          {t("leave")}
        </Button>
      </div>
      {peers.map((peer) => peer.stream && <PeerSound key={peer.peer} stream={peer.stream} />)}
    </section>
  );
}

function PeerSound({ stream }: { stream: MediaStream }) {
  const player = useRef<HTMLAudioElement>(null);
  useEffect(() => {
    player.current!.srcObject = stream;
  }, [stream]);
  // eslint-disable-next-line jsx-a11y/media-has-caption -- live speech between people, nothing to caption
  return <audio ref={player} autoPlay />;
}

/** One text the whole call writes in; it stays in the room as a decision afterwards. */
function CallNotes({
  roomId,
  onSaving,
}: {
  roomId: string;
  onSaving: (saved: Promise<void>) => void;
}) {
  const queryClient = useQueryClient();
  const t = useTranslations("rooms.call");
  const tErrors = useTranslations("errors");
  const saved = useRoomActivity(roomId).call?.notes ?? "";
  const [draft, setDraft] = useState<string | null>(null);
  async function save() {
    if (draft === null || draft === saved) return setDraft(null);
    try {
      await writeCallNotes(roomId, draft);
      await queryClient.invalidateQueries({ queryKey: qk.rooms.activityOf(roomId) });
      setDraft(null);
    } catch (failure) {
      toast.error(getErrorMessage(failure, tErrors));
    }
  }
  return (
    <div className="space-y-1">
      <Textarea
        aria-label={t("notes")}
        value={draft ?? saved}
        maxLength={NOTES_MAX}
        rows={4}
        placeholder={t("notesHint")}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={() => onSaving(save())}
        className="max-h-40 text-sm"
      />
    </div>
  );
}

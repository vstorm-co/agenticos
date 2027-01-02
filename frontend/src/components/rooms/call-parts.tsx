"use client";

import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { Mic, MicOff, NotebookPen, PhoneOff } from "lucide-react";
import { toast } from "sonner";

import { PersonFace } from "@/components/chat/person-face";
import { Button, Textarea } from "@/components/ui";
import { useRoomActivity } from "@/hooks/use-room-activity";
import { useSpeaking } from "@/hooks/use-speaking";
import { getErrorMessage } from "@/lib/api-error";
import { writeCallNotes } from "@/lib/room-activity-api";
import { qk } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { useRoomCallStore } from "@/stores/room-call-store";
import type { ChatPerson } from "@/types/conversation";

const NOTES_MAX = 4000;

/** How long a call has gone on, counting. */
export function CallClock({ startedAt }: { startedAt: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  // The server's clock may run a little ahead of this one.
  const seconds = Math.max(0, Math.floor((now - Date.parse(startedAt)) / 1000));
  const two = (value: number) => String(value).padStart(2, "0");
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  return (
    <span role="timer" className="tabular-nums">
      {hours > 0 ? `${hours}:${two(minutes)}` : minutes}:{two(seconds % 60)}
    </span>
  );
}

/** A face in the call; it wears a ring and a small wave while its person talks. */
export function CallFace({
  person,
  stream = null,
  silent = false,
  className,
}: {
  person: ChatPerson;
  stream?: MediaStream | null;
  /** Their microphone is off, whatever it still picks up. */
  silent?: boolean;
  className?: string;
}) {
  const speaking = useSpeaking(stream) && !silent;
  return (
    <span
      data-speaking={speaking || undefined}
      className={cn(
        "relative inline-flex shrink-0 rounded-full ring-2 ring-transparent transition-shadow",
        speaking && "ring-success",
      )}
    >
      <PersonFace person={person} className={className} />
      {speaking && (
        <span
          aria-hidden
          className="voice-wave bg-background text-success absolute -right-1.5 -bottom-1 rounded-full border px-1 py-0.5"
        >
          <i />
          <i />
          <i />
        </span>
      )}
      {silent && (
        <span className="bg-background text-muted-foreground absolute -right-1 -bottom-1 grid size-3 place-items-center rounded-full border">
          <MicOff className="size-2" aria-hidden />
        </span>
      )}
    </span>
  );
}

/** Mute, notes and leaving, wherever the call is drawn. */
export function CallControls({ roomId, compact = false }: { roomId: string; compact?: boolean }) {
  const t = useTranslations("rooms.call");
  const { joined, muted, leave, toggleMute } = useRoomCallStore();
  const [noting, setNoting] = useState(false);
  const button = cn("touch:min-h-11 gap-2", compact && "size-9 p-0");
  const word = compact ? "sr-only" : "max-sm:sr-only";
  return (
    <>
      <div className="flex shrink-0 items-center gap-2">
        <Button
          variant={muted ? "default" : "outline"}
          size="sm"
          aria-pressed={muted}
          title={muted ? t("unmute") : t("mute")}
          onClick={toggleMute}
          className={button}
        >
          {muted ? <MicOff aria-hidden /> : <Mic aria-hidden />}
          <span className={word}>{muted ? t("unmute") : t("mute")}</span>
        </Button>
        <Button
          variant="outline"
          size="sm"
          aria-expanded={noting}
          disabled={!joined}
          title={t("notes")}
          onClick={() => setNoting(!noting)}
          className={button}
        >
          <NotebookPen aria-hidden />
          <span className={word}>{t("notes")}</span>
        </Button>
        <Button
          variant="destructive"
          size="sm"
          title={t("leave")}
          // The notes go before the last person does: after that the call has ended.
          onClick={() => leave(useRoomCallStore.getState().notes.saving)}
          className={button}
        >
          <PhoneOff aria-hidden />
          <span className={word}>{t("leave")}</span>
        </Button>
      </div>
      {noting && <CallNotes roomId={roomId} />}
    </>
  );
}

/** One text the whole call writes in; it stays in the room as a decision afterwards. */
function CallNotes({ roomId }: { roomId: string }) {
  const queryClient = useQueryClient();
  const t = useTranslations("rooms.call");
  const tErrors = useTranslations("errors");
  const { call } = useRoomActivity(roomId);
  const { callId, notes, saveNotes } = useRoomCallStore();
  // What is on its way counts as kept: writing the old text again is a change to it.
  const saved = notes.latest ?? call?.notes ?? "";
  const [draft, setDraft] = useState<string | null>(null);
  // The text this edit began from: the server adds to what somebody else wrote since.
  const base = useRef("");
  async function save() {
    if (draft === null || draft === saved) return setDraft(null);
    try {
      await saveNotes(draft, async () => {
        await writeCallNotes(roomId, draft, base.current, callId!);
        base.current = draft;
        await queryClient.invalidateQueries({ queryKey: qk.rooms.activityOf(roomId) });
      });
      // Unless they went on writing meanwhile.
      setDraft((now) => (now === draft ? null : now));
    } catch (failure) {
      toast.error(getErrorMessage(failure, tErrors));
    }
  }
  return (
    <Textarea
      aria-label={t("notes")}
      value={draft ?? saved}
      maxLength={NOTES_MAX}
      rows={3}
      placeholder={t("notesHint")}
      onChange={(event) => {
        if (draft === null) base.current = saved;
        setDraft(event.target.value);
      }}
      onBlur={() => void save()}
      className="max-h-40 basis-full text-sm"
    />
  );
}

"use client";

import { useEffect, useRef, useState } from "react";
import { Pencil } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  NativeSelect,
  Textarea,
} from "@/components/ui";
import { useMeetingActions, useTranscriptVersions } from "@/hooks/use-meetings";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import {
  isLive,
  type MeetingDetail,
  type Transcript,
  type TranscriptLine,
} from "@/lib/meetings-api";
import { cn } from "@/lib/utils";

/** A line a link points at: its number in the transcript version it was said in. */
export interface TranscriptFocus {
  version: number | null;
  line: number;
}

/**
 * The transcript version read, a line per caption, with who said it as corrected. Where the
 * call left more than one, any of them can be looked at, and the owner picks the one read.
 * The owner corrects a line or says who a speaker is once nothing is being written into it.
 */
export function MeetingTranscript({
  meeting,
  transcript,
  focus,
}: {
  meeting: MeetingDetail;
  transcript: Transcript | undefined;
  focus?: TranscriptFocus | null;
}) {
  const t = useTranslations("meetings.transcript");
  const [shown, setShown] = useState<number | null>(focus?.version ?? null);
  const looking = shown !== null && shown !== meeting.current_version ? shown : null;
  const { versions, transcript: other } = useTranscriptVersions(meeting, looking);
  const { choose } = useMeetingActions(meeting);
  const run = useRun();
  const ready = versions.filter((version) => version.status === "ready");
  const read = looking === null ? transcript : other.data;
  const lines = read?.lines ?? [];
  // Corrections go to the version read, and only once nothing more is written into it.
  const editable =
    meeting.owned && looking === null && !isLive(meeting.status) && !meeting.processing;
  const pointed = focus && read && (focus.version ?? read.version) === read.version;
  const missing = pointed && !lines.some((line) => line.seq === focus.line);
  const number = looking ?? meeting.current_version;
  const fromRecording = versions.some((v) => v.number === number && v.origin === "final");
  const gapMinutes = Math.max(1, Math.round(meeting.audio_gap_ms / 60_000));
  const readThis = async (version: number) => {
    if (await run(() => choose.mutateAsync(version), t("chosen"))) setShown(null);
  };

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle>{t("title")}</CardTitle>
        {ready.length > 1 && (
          <div className="flex flex-wrap items-center gap-2">
            <NativeSelect
              aria-label={t("version")}
              className="w-auto"
              value={String(looking ?? meeting.current_version)}
              onChange={(event) => setShown(Number(event.target.value))}
            >
              {ready.map((version) => (
                <option key={version.number} value={version.number}>
                  {version.number === meeting.current_version
                    ? `${t(`origins.${version.origin}`, { lines: version.lines })} · ${t("read")}`
                    : t(`origins.${version.origin}`, { lines: version.lines })}
                </option>
              ))}
            </NativeSelect>
            {looking !== null && meeting.owned && (
              <Button
                size="sm"
                variant="outline"
                disabled={choose.isPending}
                onClick={() => void readThis(looking)}
              >
                {t("choose")}
              </Button>
            )}
          </div>
        )}
      </CardHeader>
      <CardContent className="space-y-3">
        {missing && <p className="bg-muted rounded-lg px-3 py-2 text-sm">{t("sourceGone")}</p>}
        {fromRecording && meeting.audio_gap_ms > 0 && (
          <p className="bg-muted rounded-lg px-3 py-2 text-sm">
            {t("recordingGap", { minutes: gapMinutes })}
          </p>
        )}
        {lines.length === 0 ? (
          <p className="text-muted-foreground text-sm">{t("empty")}</p>
        ) : (
          <ol className="space-y-3">
            {lines.map((line) => (
              <LineRow
                key={line.seq}
                meeting={meeting}
                line={line}
                editable={editable}
                focused={!!pointed && line.seq === focus.line}
              />
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

/** Run a change, say how it went, and tell the caller whether it was made. */
function useRun() {
  const t = useTranslations("meetings.transcript");
  const tErrors = useTranslations("errors");
  return async (action: () => Promise<unknown>, done: string) => {
    try {
      await action();
      toast.success(done);
      return true;
    } catch (error) {
      toast.error(
        error instanceof ApiError && error.status === 409
          ? t("conflict")
          : getErrorMessage(error, tErrors),
      );
      return false;
    }
  };
}

type Editing = "line" | "speaker" | null;

function LineRow({
  meeting,
  line,
  editable,
  focused,
}: {
  meeting: MeetingDetail;
  line: TranscriptLine;
  editable: boolean;
  focused: boolean;
}) {
  const t = useTranslations("meetings.transcript");
  const locale = useLocale();
  const time = new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit" });
  const ref = useRef<HTMLLIElement>(null);
  const [editing, setEditing] = useState<Editing>(null);
  useEffect(() => {
    if (focused) ref.current?.scrollIntoView({ block: "center" });
  }, [focused]);

  return (
    <li
      ref={ref}
      aria-current={focused ? "true" : undefined}
      className={cn(
        "grid grid-cols-[3.5rem_1fr] gap-3 rounded-lg text-sm",
        focused && "bg-muted -mx-2 px-2 py-1",
      )}
    >
      <time className="text-muted-foreground pt-0.5 text-xs tabular-nums">
        {time.format(new Date(line.spoken_at))}
      </time>
      <div className="min-w-0 space-y-1">
        {editing === "line" ? (
          <LineEditor meeting={meeting} line={line} onDone={() => setEditing(null)} />
        ) : editing === "speaker" ? (
          <SpeakerEditor meeting={meeting} line={line} onDone={() => setEditing(null)} />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <p className="font-medium">{line.name || t("unknown")}</p>
              {editable && line.speaker && (
                <Button size="sm" variant="ghost" onClick={() => setEditing("speaker")}>
                  {t("whoIs")}
                </Button>
              )}
              {editable && (
                <Button
                  size="icon-sm"
                  variant="ghost"
                  aria-label={t("correct")}
                  onClick={() => setEditing("line")}
                >
                  <Pencil className="h-3.5 w-3.5" />
                </Button>
              )}
            </div>
            <p className="whitespace-pre-wrap">{line.text}</p>
          </>
        )}
      </div>
    </li>
  );
}

/** A line's text and the speaker it names; what was typed stays when saving is refused. */
function LineEditor({
  meeting,
  line,
  onDone,
}: {
  meeting: MeetingDetail;
  line: TranscriptLine;
  onDone: () => void;
}) {
  const t = useTranslations("meetings.transcript");
  const { correct } = useMeetingActions(meeting);
  const run = useRun();
  const [text, setText] = useState(line.text);
  const [speaker, setSpeaker] = useState(line.speaker);
  const save = async () => {
    const change = {
      ...(text.trim() !== line.text ? { text: text.trim() } : {}),
      ...(speaker.trim() !== line.speaker ? { speaker: speaker.trim() } : {}),
    };
    if (Object.keys(change).length === 0) return onDone();
    if (await run(() => correct.mutateAsync({ seq: line.seq, change }), t("corrected"))) onDone();
  };
  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <Label htmlFor={`line-${line.seq}-speaker`}>{t("speaker")}</Label>
      <Input
        id={`line-${line.seq}-speaker`}
        maxLength={200}
        value={speaker}
        onChange={(event) => setSpeaker(event.target.value)}
      />
      <Label htmlFor={`line-${line.seq}-text`}>{t("text")}</Label>
      <Textarea
        id={`line-${line.seq}-text`}
        rows={3}
        maxLength={10000}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      <div className="flex justify-end gap-2">
        <Button type="button" size="sm" variant="ghost" onClick={onDone}>
          {t("cancel")}
        </Button>
        <Button type="submit" size="sm" loading={correct.isPending} disabled={!text.trim()}>
          {t("save")}
        </Button>
      </div>
    </form>
  );
}

/** Who a speaker is, for every line they said; an e-mail links them to its member. */
function SpeakerEditor({
  meeting,
  line,
  onDone,
}: {
  meeting: MeetingDetail;
  line: TranscriptLine;
  onDone: () => void;
}) {
  const t = useTranslations("meetings.transcript");
  const { nameSpeaker } = useMeetingActions(meeting);
  const run = useRun();
  const [name, setName] = useState(line.name);
  const [email, setEmail] = useState("");
  const save = async () => {
    const mapping = { speaker: line.speaker, name: name.trim(), email: email.trim() || null };
    if (await run(() => nameSpeaker.mutateAsync(mapping), t("named"))) onDone();
  };
  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <p className="text-muted-foreground text-xs">{t("whoIsHint", { speaker: line.speaker })}</p>
      <Label htmlFor={`speaker-${line.seq}-name`}>{t("name")}</Label>
      <Input
        id={`speaker-${line.seq}-name`}
        maxLength={200}
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      <Label htmlFor={`speaker-${line.seq}-email`}>{t("email")}</Label>
      <Input
        id={`speaker-${line.seq}-email`}
        type="email"
        value={email}
        onChange={(event) => setEmail(event.target.value)}
      />
      <div className="flex justify-end gap-2">
        <Button type="button" size="sm" variant="ghost" onClick={onDone}>
          {t("cancel")}
        </Button>
        <Button type="submit" size="sm" loading={nameSpeaker.isPending} disabled={!name.trim()}>
          {t("save")}
        </Button>
      </div>
    </form>
  );
}

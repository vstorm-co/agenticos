"use client";

import { useLocale, useTranslations } from "next-intl";

import { ErrorState, LoadingState } from "@/components/states";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui";
import { useMeetingHistory } from "@/hooks/use-meetings";
import type { Correction, MeetingDetail } from "@/lib/meetings-api";
import { formatDateTime } from "@/lib/utils";

/** How many characters of a value a change shows before and after. */
const SHOWN = 160;

/** What a correction changed, as the text it held before and after. */
function shown(value: Record<string, unknown> | null): string {
  if (!value) return "";
  const text = Object.values(value)
    .flatMap((part) => (Array.isArray(part) ? part : [part]))
    .filter((part) => part !== null && part !== undefined && part !== "")
    .map(String)
    .join(" · ");
  return text.length > SHOWN ? `${text.slice(0, SHOWN)}…` : text;
}

/**
 * How the bot was sent and what of the meeting was deleted, then every correction made
 * to it, newest first: what changed, from what, to what.
 */
export function MeetingHistory({ meeting }: { meeting: MeetingDetail }) {
  const t = useTranslations("meetings.history");
  const tc = useTranslations("common");
  const locale = useLocale();
  const history = useMeetingHistory(meeting);
  const changes = history.data ?? [];

  return (
    <div className="space-y-4">
      <BotFacts meeting={meeting} />
      <Card>
        <CardHeader>
          <CardTitle>{t("title")}</CardTitle>
        </CardHeader>
        <CardContent>
          {history.error ? (
            <ErrorState cta={{ label: tc("retry"), onClick: () => void history.refetch() }} />
          ) : !history.data ? (
            <LoadingState variant="skeleton-list" rows={2} />
          ) : changes.length === 0 ? (
            <p className="text-muted-foreground text-sm">{t("empty")}</p>
          ) : (
            <ol className="divide-border divide-y">
              {changes.map((change) => (
                <Change key={change.revision} change={change} locale={locale} />
              ))}
            </ol>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

/** The bot's name and what it did in the call, and the parts of the meeting deleted since. */
function BotFacts({ meeting }: { meeting: MeetingDetail }) {
  const t = useTranslations("meetings.bot");
  const send = useTranslations("meetings.send");
  const tErase = useTranslations("meetings.erase");
  const locale = useLocale();
  const facts: [string, string][] = [
    [t("name"), meeting.joined_as_account ? send("organization") : meeting.guest_name],
    [t("captions"), meeting.captions_on ? t("on") : t("off")],
    [t("recording"), meeting.records_audio ? t("on") : t("off")],
    [t("answers"), meeting.answers_chat ? t("on") : t("off")],
  ];
  // Deleted and not made again since: a summary asked for after the deletion is there.
  const deleted = [
    meeting.audio_deleted_at && !meeting.kept.audio && tErase("parts.audio.label"),
    meeting.transcript_erased_at && !meeting.kept.transcript && tErase("parts.transcript.label"),
    meeting.summary_erased_at && !meeting.kept.summary && tErase("parts.summary.label"),
    meeting.records_erased_at && !meeting.kept.records && tErase("parts.records.label"),
  ].filter((label): label is string => Boolean(label));
  if (deleted.length > 0) {
    facts.push([tErase("deletedParts"), new Intl.ListFormat(locale).format(deleted)]);
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
      </CardHeader>
      <CardContent>
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
          {facts.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-muted-foreground">{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      </CardContent>
    </Card>
  );
}

function Change({ change, locale }: { change: Correction; locale: string }) {
  const t = useTranslations("meetings.history");
  const before = shown(change.before);
  const after = shown(change.after);
  return (
    <li className="space-y-0.5 py-2 text-sm first:pt-0 last:pb-0">
      <p className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-medium">{t(`kinds.${change.kind}`)}</span>
        <time className="text-muted-foreground text-xs tabular-nums">
          {formatDateTime(change.created_at, locale)}
        </time>
      </p>
      {(before || after) && (
        <p className="text-muted-foreground text-xs break-words">
          {before ? t("change", { before, after: after || "—" }) : after}
        </p>
      )}
    </li>
  );
}

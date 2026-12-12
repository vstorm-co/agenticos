"use client";

import { useLocale, useTranslations } from "next-intl";

import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui";
import type { MeetingDetail, Participant } from "@/lib/meetings-api";

/** How the bot was sent and is doing, and the people known to have been in the call. */
export function MeetingSide({
  meeting,
  participants,
}: {
  meeting: MeetingDetail;
  participants: Participant[];
}) {
  const t = useTranslations("meetings.bot");
  const tp = useTranslations("meetings.participants");
  const tErase = useTranslations("meetings.erase");
  const locale = useLocale();
  const facts: [string, string][] = [
    [t("name"), meeting.guest_name],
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
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>{t("title")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
            {facts.map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-muted-foreground">{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          {meeting.error && <p className="text-destructive-ink text-sm">{meeting.error}</p>}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>{tp("title")}</CardTitle>
        </CardHeader>
        <CardContent>
          {participants.length === 0 ? (
            <p className="text-muted-foreground text-sm">{tp("empty")}</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {[
                ...participants.filter((person) => !onlyInvited(person)),
                ...participants.filter(onlyInvited),
              ].map((person) => (
                <li key={person.id} className="flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate">
                    {person.name}
                    {person.email && (
                      <span className="text-muted-foreground block truncate text-xs">
                        {person.email}
                      </span>
                    )}
                  </span>
                  {onlyInvited(person) && (
                    <Badge variant="outline" title={tp("invitedHint")}>
                      {tp("invited")}
                    </Badge>
                  )}
                  {person.user_id && <Badge variant="secondary">{tp("member")}</Badge>}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

/** On the calendar's invitation and never heard: not known to have come. */
function onlyInvited(person: Participant): boolean {
  return person.source === "calendar" && person.speaker === null;
}

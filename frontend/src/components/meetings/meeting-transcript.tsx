"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button, Card, CardContent, CardHeader, CardTitle, NativeSelect } from "@/components/ui";
import { useMeetingActions, useTranscriptVersions } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import type { MeetingDetail, Transcript } from "@/lib/meetings-api";

/**
 * The transcript version read, a line per caption, with who said it as corrected. Where the
 * call left more than one, any of them can be looked at, and the owner picks the one read.
 */
export function MeetingTranscript({
  meeting,
  transcript,
}: {
  meeting: MeetingDetail;
  transcript: Transcript | undefined;
}) {
  const t = useTranslations("meetings.transcript");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const time = new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit" });
  const [shown, setShown] = useState<number | null>(null);
  const looking = shown !== null && shown !== meeting.current_version ? shown : null;
  const { versions, transcript: other } = useTranscriptVersions(meeting, looking);
  const { choose } = useMeetingActions(meeting);
  const ready = versions.filter((version) => version.status === "ready");
  const lines = (looking === null ? transcript : other.data)?.lines ?? [];
  const read = async (version: number) => {
    try {
      await choose.mutateAsync(version);
      setShown(null);
      toast.success(t("chosen"));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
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
                onClick={() => void read(looking)}
              >
                {t("choose")}
              </Button>
            )}
          </div>
        )}
      </CardHeader>
      <CardContent>
        {lines.length === 0 ? (
          <p className="text-muted-foreground text-sm">{t("empty")}</p>
        ) : (
          <ol className="space-y-3">
            {lines.map((line) => (
              <li key={line.seq} className="grid grid-cols-[3.5rem_1fr] gap-3 text-sm">
                <time className="text-muted-foreground pt-0.5 text-xs tabular-nums">
                  {time.format(new Date(line.spoken_at))}
                </time>
                <div>
                  <p className="font-medium">{line.name || t("unknown")}</p>
                  <p className="whitespace-pre-wrap">{line.text}</p>
                </div>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

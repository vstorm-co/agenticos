"use client";

import { useLocale, useTranslations } from "next-intl";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui";
import type { Transcript } from "@/lib/meetings-api";

/** The transcript version read, a line per caption, with who said it as corrected. */
export function MeetingTranscript({ transcript }: { transcript: Transcript | undefined }) {
  const t = useTranslations("meetings.transcript");
  const locale = useLocale();
  const time = new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit" });
  const lines = transcript?.lines ?? [];

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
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

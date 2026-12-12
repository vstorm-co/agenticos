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

/** Every correction made to the meeting, newest first: what changed, from what, to what. */
export function MeetingHistory({ meeting }: { meeting: MeetingDetail }) {
  const t = useTranslations("meetings.history");
  const tc = useTranslations("common");
  const locale = useLocale();
  const history = useMeetingHistory(meeting);
  const changes = history.data ?? [];
  if (history.data && changes.length === 0) return null;

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
      </CardHeader>
      <CardContent>
        {history.error ? (
          <ErrorState cta={{ label: tc("retry"), onClick: () => void history.refetch() }} />
        ) : !history.data ? (
          <LoadingState variant="skeleton-list" rows={2} />
        ) : (
          <ol className="divide-border divide-y">
            {changes.map((change) => (
              <Change key={change.revision} change={change} locale={locale} />
            ))}
          </ol>
        )}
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

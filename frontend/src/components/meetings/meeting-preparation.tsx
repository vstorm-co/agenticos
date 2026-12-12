"use client";

import { useId, type ReactNode } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui";
import { useMeetingPreparation } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type { MeetingDetail, PreparedItem } from "@/lib/meetings-api";
import { cn, formatDate } from "@/lib/utils";
import { useMeetingName } from "./meeting-status";

/**
 * What the series' next meeting starts from: the decisions and open tasks of its latest
 * summarized meeting, as the task board has them now, and what people changed there.
 * The assistant is given the same; a meeting matched to the series by mistake is taken
 * out of it here, so its material leaves the preparation.
 */
export function MeetingPreparation({ meeting }: { meeting: MeetingDetail }) {
  const t = useTranslations("meetings.preparation");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const name = useMeetingName();
  const titleId = useId();
  const { preparation, detach } = useMeetingPreparation(meeting.id, meeting.series_id !== null);
  const found = preparation.data;
  if (!meeting.series_id || !found?.source) return null;
  const source = found.source;

  const leave = async () => {
    try {
      await detach.mutateAsync({ meetingId: source.meeting_id, revision: source.revision });
      toast.success(t("detached"));
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };

  return (
    <Card role="region" aria-labelledby={titleId}>
      <CardHeader>
        <CardTitle id={titleId}>{t("title")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        <div className="space-y-1">
          <p className="text-muted-foreground text-xs">
            {t("from", { date: formatDate(source.created_at, locale) })}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            {source.meeting_id === meeting.id ? (
              <span className="font-medium">{t("thisMeeting")}</span>
            ) : (
              <Link
                href={`${ROUTES.MEETINGS}/${source.meeting_id}`}
                className="font-medium underline-offset-4 hover:underline"
              >
                {name(source)}
              </Link>
            )}
            {source.by_person && <Badge variant="secondary">{t("editedSummary")}</Badge>}
          </div>
        </div>
        {found.decisions.length > 0 && (
          <Section title={t("decisions")}>
            {found.decisions.map((decision) => (
              <li key={decision}>{decision}</li>
            ))}
          </Section>
        )}
        <Section title={t("open")} empty={t("noneOpen")}>
          {found.open.map((item) => (
            <Item key={item.candidate_id} item={item} />
          ))}
        </Section>
        {found.closed.length > 0 && (
          <Section title={t("closed")}>
            {found.closed.map((item) => (
              <Item key={item.candidate_id} item={item} />
            ))}
          </Section>
        )}
        {found.suggested.length > 0 && (
          <Section title={t("suggested")}>
            {found.suggested.map((item) => (
              <Item key={item.candidate_id} item={item} />
            ))}
          </Section>
        )}
        {/* This meeting's own way out of the series is on its owner card. */}
        {source.owned && source.meeting_id !== meeting.id && (
          <div className="flex items-center gap-2 border-t pt-3">
            <p className="text-muted-foreground min-w-0 flex-1 text-xs">{t("wrongSeries")}</p>
            <Button
              size="sm"
              variant="outline"
              loading={detach.isPending}
              onClick={() => void leave()}
            >
              {t("detach")}
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function Section({
  title,
  empty,
  children,
}: {
  title: string;
  empty?: string;
  children: ReactNode[];
}) {
  return (
    <div className="space-y-1.5">
      <p className="text-muted-foreground text-xs font-medium">{title}</p>
      {children.length > 0 ? (
        <ul className="space-y-1.5">{children}</ul>
      ) : (
        <p className="text-muted-foreground text-xs">{empty}</p>
      )}
    </div>
  );
}

// The keys a change on the board is said by, listed so the message check counts them read.
type ChangeMessage = "changed.title" | "changed.assignee" | "changed.due";

/** One item: its title as the board has it, who took it on, and what people changed. */
function Item({ item }: { item: PreparedItem }) {
  const t = useTranslations("meetings.preparation");
  const locale = useLocale();
  const closed = item.status === "done" || item.status === "cancelled";
  // A promised day is read at its noon, so it is the same day in any reader's zone.
  const due = item.due_at ?? (item.heard_due_on && `${item.heard_due_on}T12:00:00`);

  return (
    <li className="space-y-1">
      <div className="flex items-start gap-2">
        <p className={cn("min-w-0 flex-1", closed && "text-muted-foreground line-through")}>
          {item.title}
        </p>
        {item.task_table_id && (
          <Link
            href={ROUTES.TABLE_DETAIL(item.task_table_id)}
            className="text-muted-foreground shrink-0 text-xs underline-offset-4 hover:underline"
          >
            {t("openTask")}
          </Link>
        )}
      </div>
      {(item.assignee_name || due || item.changed.length > 0) && (
        <div className="text-muted-foreground flex flex-wrap items-center gap-1.5 text-xs">
          {item.assignee_name && <span>{item.assignee_name}</span>}
          {due && <span>{t("due", { date: formatDate(due, locale) })}</span>}
          {item.changed.map((change) => (
            <Badge key={change} variant="outline">
              {t(`changed.${change}` as ChangeMessage)}
            </Badge>
          ))}
        </div>
      )}
      {item.changed.includes("title") && (
        <p className="text-muted-foreground text-xs">{t("heard", { title: item.heard_title })}</p>
      )}
    </li>
  );
}

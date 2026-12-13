"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { Badge } from "@/components/ui";
import { useSummaryComparison } from "@/hooks/use-meetings";
import { ROUTES } from "@/lib/constants";
import type {
  BoardChange,
  ComparedLine,
  ComparedTask,
  ComparedTaskSide,
  MeetingDetail,
} from "@/lib/meetings-api";
import { formatDay, sourceLink } from "./meeting-links";

// The keys the transcript origins are said by, listed so the message check counts them read.
type OriginMessage = "origins.live" | "origins.final" | "origins.edit";

/**
 * What reading summary `number` instead of the one read would change, before its owner
 * chooses it: the transcript lines the two were written from word differently, the
 * decisions one has and the other lacks, and the action items heard differently, each
 * with the line it was said in. A task already on the board stays as people left it.
 */
export function SummaryChanges({
  meeting,
  number,
}: {
  meeting: MeetingDetail;
  number: number;
}) {
  const t = useTranslations("meetings.summary.comparison");
  const compared = useSummaryComparison(meeting, number);
  if (compared.error) return <p className="text-destructive-ink text-sm">{t("failed")}</p>;
  if (!compared.data) return <p className="text-muted-foreground text-sm">{t("loading")}</p>;
  const { transcript, decisions, tasks } = compared.data;
  const origin = (value: string) => t(`origins.${value}` as OriginMessage);

  return (
    <div className="space-y-5">
      {transcript && (
        <Section
          title={t("transcript", {
            before: origin(transcript.before_origin),
            after: origin(transcript.after_origin),
          })}
          empty={transcript.lines.length === 0 ? t("transcriptSame") : null}
        >
          {transcript.lines.map((line) => (
            <LineChange
              key={`${line.before_seq}:${line.after_seq}`}
              line={line}
              meetingId={meeting.id}
              before={transcript.before_version}
              after={transcript.after_version}
            />
          ))}
          {transcript.more > 0 && (
            <li className="text-muted-foreground text-xs">
              {t("moreLines", { count: transcript.more })}
            </li>
          )}
        </Section>
      )}
      <Section
        title={t("decisions")}
        empty={decisions.length === 0 ? t("sameDecisions") : null}
      >
        {decisions.map((decision) => (
          <li key={`${decision.change}:${decision.text}`} className="flex items-start gap-2">
            <Badge variant={decision.change === "added" ? "success" : "destructive"}>
              {t(`change.${decision.change}`)}
            </Badge>
            <span className="min-w-0 flex-1">{decision.text}</span>
            {decision.line !== null && (
              <Source meetingId={meeting.id} version={decision.version} line={decision.line} />
            )}
          </li>
        ))}
      </Section>
      {compared.data.kept_decisions > 0 && (
        <p className="text-muted-foreground text-xs">
          {t("keptDecisions", { count: compared.data.kept_decisions })}
        </p>
      )}
      <Section
        title={t("tasks")}
        empty={tasks.length === 0 ? t("sameTasks", { count: compared.data.same_tasks }) : null}
      >
        {tasks.map((task) => (
          <TaskChange
            key={`${task.change}:${task.before?.title}:${task.after?.title}`}
            task={task}
            meetingId={meeting.id}
          />
        ))}
      </Section>
      {tasks.length > 0 && compared.data.same_tasks > 0 && (
        <p className="text-muted-foreground text-xs">
          {t("sameTasks", { count: compared.data.same_tasks })}
        </p>
      )}
      <p className="text-muted-foreground text-xs">{t("boardKept")}</p>
    </div>
  );
}

/** A titled list, or what is said in its place when nothing differs. */
function Section({
  title,
  empty,
  children,
}: {
  title: string;
  empty: string | null;
  children: ReactNode;
}) {
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-medium">{title}</h3>
      {empty === null ? (
        <ul className="space-y-2 text-sm">{children}</ul>
      ) : (
        <p className="text-muted-foreground text-sm">{empty}</p>
      )}
    </section>
  );
}

/** A link to the line something was said in, in the transcript version it is in. */
function Source({
  meetingId,
  version,
  line,
}: {
  meetingId: string;
  version: number | null;
  line: number;
}) {
  const t = useTranslations("meetings.summary.comparison");
  return (
    <Link
      href={sourceLink(meetingId, version, line)}
      scroll={false}
      className="text-muted-foreground shrink-0 text-xs underline-offset-4 hover:underline"
    >
      {t("line", { line })}
    </Link>
  );
}

/** A line as each version has it: the old wording struck through above the new one. */
function LineChange({
  line,
  meetingId,
  before,
  after,
}: {
  line: ComparedLine;
  meetingId: string;
  before: number;
  after: number;
}) {
  return (
    <li className="space-y-1 rounded-lg border px-3 py-2">
      {line.before_seq !== null && (
        <div className="flex items-start gap-2">
          <p className="text-muted-foreground min-w-0 flex-1 line-through">
            {`${line.before_speaker}: ${line.before_text}`}
          </p>
          <Source meetingId={meetingId} version={before} line={line.before_seq} />
        </div>
      )}
      {line.after_seq !== null && (
        <div className="flex items-start gap-2">
          <p className="min-w-0 flex-1">{`${line.after_speaker}: ${line.after_text}`}</p>
          <Source meetingId={meetingId} version={after} line={line.after_seq} />
        </div>
      )}
    </li>
  );
}

const TONE = { added: "success", removed: "destructive", changed: "warning" } as const;

/** An item heard differently: what changed, from what to what, and its board task. */
function TaskChange({ task, meetingId }: { task: ComparedTask; meetingId: string }) {
  const t = useTranslations("meetings.summary.comparison");
  const locale = useLocale();
  const heard = task.after ?? task.before;
  if (heard === null) return null;
  const value = (side: ComparedTaskSide | null, field: BoardChange) => {
    if (side === null) return "-";
    if (field === "title") return side.title;
    if (field === "assignee") return side.assignee_name ?? t("nobody");
    return side.due_on ? formatDay(side.due_on, locale) : t("noDue");
  };

  return (
    <li className="space-y-1.5 rounded-lg border px-3 py-2">
      <div className="flex items-start gap-2">
        <Badge variant={TONE[task.change]}>{t(`change.${task.change}`)}</Badge>
        <span className="min-w-0 flex-1 font-medium">{heard.title}</span>
        {heard.line !== null && (
          <Source meetingId={meetingId} version={heard.version} line={heard.line} />
        )}
      </div>
      {task.changed.length > 0 && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
          {task.changed.map((field) => (
            <div key={field} className="contents">
              <dt className="text-muted-foreground">{t(`field.${field}`)}</dt>
              <dd>
                {t("fromTo", {
                  before: value(task.before, field),
                  after: value(task.after, field),
                })}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {task.on_board && (
        <div className="text-muted-foreground flex flex-wrap items-center gap-2 text-xs">
          <span className="min-w-0 flex-1">{t("onBoard", { title: task.on_board.title })}</span>
          <Link
            href={ROUTES.TABLE_DETAIL(task.on_board.task_table_id)}
            className="underline-offset-4 hover:underline"
          >
            {t("openTask")}
          </Link>
        </div>
      )}
    </li>
  );
}

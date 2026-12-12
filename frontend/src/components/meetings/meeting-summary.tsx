"use client";

import { useState } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  Badge,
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
import { useMeetingActions, useSummaryVersions } from "@/hooks/use-meetings";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type {
  DeliveryEffect,
  DeliverySkip,
  MeetingDetail,
  Summary,
  SummaryDelivery,
  SummaryPreset,
  SummaryVersion,
  TaskCandidate,
  TaskCandidateEdit,
} from "@/lib/meetings-api";
import { cn, formatDate } from "@/lib/utils";

/** The summary read, its decisions, and its action items to add to a task board. */
export function MeetingSummary({
  meeting,
  summary,
  live,
}: {
  meeting: MeetingDetail;
  summary: Summary | undefined;
  live: boolean;
}) {
  const t = useTranslations("meetings.summary");
  const tErrors = useTranslations("errors");
  const [shown, setShown] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [comparing, setComparing] = useState(false);
  const looking = shown !== null && shown !== meeting.current_summary ? shown : null;
  const { summaries, summary: other } = useSummaryVersions(meeting, looking);
  const actions = useMeetingActions(meeting);
  const { add, dismiss, editTask, transcribe, chooseSummary, resummarize, redeliver } = actions;
  // The newest attempt, when it is not the one read: a failure or one still being written
  // stays visible instead of leaving the card looking as if nothing was tried.
  const latest = summaries.at(-1);
  const attempt = latest && latest.number !== meeting.current_summary ? latest : null;
  const displayed = looking === null ? summary : other.data;
  const proposed = summary?.tasks.filter((task) => task.state === "proposed") ?? [];
  const clear = proposed.filter((task) => task.clear).map((task) => task.id);
  const run = async (action: () => Promise<unknown>, done: string) => {
    try {
      await action();
      toast.success(done);
      return true;
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
      return false;
    }
  };
  const addTasks = (ids: string[]) =>
    run(() => add.mutateAsync(ids), t("tasksAdded", { count: ids.length }));
  const read = async (number: number) => {
    if (await run(() => chooseSummary.mutateAsync(number), t("chosen"))) {
      setShown(null);
      setComparing(false);
    }
  };
  const again = (preset: SummaryPreset | null) =>
    run(() => resummarize.mutateAsync(preset), t("requested"));

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-3">
        <CardTitle>{t("title")}</CardTitle>
        <div className="flex flex-wrap items-center gap-2">
          {summaries.length > 1 && (
            <NativeSelect
              aria-label={t("version")}
              className="w-auto"
              value={String(looking ?? meeting.current_summary ?? latest?.number)}
              onChange={(event) => {
                setShown(Number(event.target.value));
                setEditing(false);
              }}
            >
              {summaries.map((version) => (
                <option key={version.number} value={version.number}>
                  {versionLabel(t, version, meeting.current_summary)}
                </option>
              ))}
            </NativeSelect>
          )}
          {looking !== null && meeting.current_summary !== null && (
            <Button size="sm" variant="ghost" onClick={() => setComparing(!comparing)}>
              {comparing ? t("compareOff") : t("compare")}
            </Button>
          )}
          {looking !== null && meeting.owned && other.data?.status === "ready" && (
            <Button
              size="sm"
              variant="outline"
              disabled={chooseSummary.isPending}
              onClick={() => void read(looking)}
            >
              {t("choose")}
            </Button>
          )}
          {meeting.owned && looking === null && summary?.status === "ready" && !editing && (
            <Button size="sm" variant="ghost" onClick={() => setEditing(true)}>
              {t("edit")}
            </Button>
          )}
          {meeting.owned && !live && meeting.kept.transcript && (
            <Resummarize busy={resummarize.isPending} onAsk={(preset) => void again(preset)} />
          )}
          {meeting.owned && looking === null && clear.length > 0 && (
            <Button size="sm" onClick={() => void addTasks(clear)} disabled={add.isPending}>
              {t("addClear")}
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-5">
        <Transcription
          meeting={meeting}
          busy={transcribe.isPending}
          onRetry={() => void run(() => transcribe.mutateAsync(), t("transcription.queued"))}
        />
        {attempt && looking === null && (
          <Attempt
            attempt={attempt}
            owned={meeting.owned}
            busy={resummarize.isPending}
            onRetry={() => void again(attempt.preset)}
            onOpen={() => setShown(attempt.number)}
          />
        )}
        {editing && summary ? (
          <SummaryEditor summary={summary} meeting={meeting} onDone={() => setEditing(false)} />
        ) : comparing && looking !== null && summary && other.data ? (
          <div className="grid gap-4 md:grid-cols-2">
            <section className="space-y-2">
              <h3 className="text-muted-foreground text-xs">{t("compareRead")}</h3>
              <SummaryBody summary={summary} />
            </section>
            <section className="space-y-2">
              <h3 className="text-muted-foreground text-xs">
                {versionLabel(t, other.data, meeting.current_summary)}
              </h3>
              <SummaryBody summary={other.data} />
            </section>
          </div>
        ) : !displayed ? (
          !attempt && (
            <p className="text-muted-foreground text-sm">
              {live ? t("pendingLive") : meeting.processing ? t("writing") : t("none")}
            </p>
          )
        ) : displayed.status === "failed" ? (
          <p className="text-destructive-ink text-sm">{displayed.error ?? t("failed")}</p>
        ) : displayed.status !== "ready" ? (
          <p className="text-muted-foreground text-sm">{t("writing")}</p>
        ) : (
          <>
            <SummaryBody summary={displayed} />
            {displayed.tasks.length > 0 && (
              <section className="space-y-2">
                <h3 className="text-sm font-medium">{t("tasks")}</h3>
                <ul className="divide-border divide-y rounded-lg border">
                  {displayed.tasks.map((task) => (
                    <TaskRow
                      key={task.id}
                      task={task}
                      meetingId={meeting.id}
                      transcriptVersion={displayed.transcript_version}
                      // Only the summary read adds tasks; another one is looked at.
                      owned={meeting.owned && looking === null}
                      busy={add.isPending || dismiss.isPending || editTask.isPending}
                      onAdd={() => void addTasks([task.id])}
                      onDismiss={() => dismiss.mutate(task.id)}
                      onEdit={(change) => editTask.mutateAsync({ candidateId: task.id, change })}
                    />
                  ))}
                </ul>
              </section>
            )}
            {displayed.deliveries.length > 0 && (
              <Deliveries
                deliveries={displayed.deliveries}
                owned={meeting.owned}
                busy={redeliver.isPending}
                onRetry={(effect) =>
                  void run(
                    () => redeliver.mutateAsync({ number: displayed.number, effect }),
                    t("deliveries.retried"),
                  )
                }
              />
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

type Translate = ReturnType<typeof useTranslations<"meetings.summary">>;

/** A summary as the version list names it: its number, who made it, how, and its state. */
function versionLabel(t: Translate, version: SummaryVersion, read: number | null): string {
  const parts = [
    t(`origins.${version.origin}`, { number: version.number }),
    version.preset && t(`presets.${version.preset}`),
    version.status !== "ready" && t(`statuses.${version.status}`),
    version.number === read && t("read"),
  ];
  return parts.filter(Boolean).join(" · ");
}

/** The newest summary asked for, not read: failed, or still being written. */
function Attempt({
  attempt,
  owned,
  busy,
  onRetry,
  onOpen,
}: {
  attempt: SummaryVersion;
  owned: boolean;
  busy: boolean;
  onRetry: () => void;
  onOpen: () => void;
}) {
  const t = useTranslations("meetings.summary");
  if (attempt.status === "ready") {
    return (
      <div className="flex flex-wrap items-center gap-3 rounded-lg border px-3 py-2">
        <p className="min-w-0 flex-1 text-sm">{t("attempt.ready", { number: attempt.number })}</p>
        <Button size="sm" variant="outline" onClick={onOpen}>
          {t("attempt.open")}
        </Button>
      </div>
    );
  }
  if (attempt.status !== "failed") {
    return <p className="text-muted-foreground text-sm">{t("attempt.writing")}</p>;
  }
  return (
    <div className="border-destructive/40 flex flex-wrap items-center gap-3 rounded-lg border px-3 py-2">
      <p className="text-destructive-ink min-w-0 flex-1 text-sm">
        {t("attempt.failed", { error: attempt.error ?? t("failed") })}
      </p>
      {owned && (
        <Button size="sm" variant="outline" onClick={onRetry} disabled={busy}>
          {t("attempt.retry")}
        </Button>
      )}
    </div>
  );
}

/** Where the first summary went on its own, and a way to try a place that failed again. */
function Deliveries({
  deliveries,
  owned,
  busy,
  onRetry,
}: {
  deliveries: SummaryDelivery[];
  owned: boolean;
  busy: boolean;
  onRetry: (effect: DeliveryEffect) => void;
}) {
  const t = useTranslations("meetings.summary.deliveries");
  const outcome = (delivery: SummaryDelivery) =>
    delivery.status === "delivered"
      ? t(`delivered.${delivery.effect}`)
      : delivery.status === "failed"
        ? t("failed", { detail: delivery.detail ?? "" })
        : t(`skipped.${delivery.detail as DeliverySkip}`);
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-medium">{t("title")}</h3>
      <ul className="divide-border divide-y rounded-lg border">
        {deliveries.map((delivery) => (
          <li key={delivery.effect} className="flex flex-wrap items-center gap-3 px-3 py-2">
            <span className="w-28 shrink-0 text-sm font-medium">
              {t(`effects.${delivery.effect}`)}
            </span>
            <span
              className={cn(
                "min-w-0 flex-1 text-sm",
                delivery.status === "failed" ? "text-destructive-ink" : "text-muted-foreground",
              )}
            >
              {outcome(delivery)}
            </span>
            {owned && delivery.status === "failed" && (
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => onRetry(delivery.effect)}
              >
                {t("retry")}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Ask the assistant for another summary, the way the settings say or another way. */
function Resummarize({
  busy,
  onAsk,
}: {
  busy: boolean;
  onAsk: (preset: SummaryPreset | null) => void;
}) {
  const t = useTranslations("meetings.summary");
  const [preset, setPreset] = useState<SummaryPreset | "">("");
  return (
    <div className="flex items-center gap-1">
      <NativeSelect
        aria-label={t("preset")}
        className="w-auto"
        value={preset}
        onChange={(event) => setPreset(event.target.value as SummaryPreset | "")}
      >
        <option value="">{t("presetDefault")}</option>
        {PRESETS.map((name) => (
          <option key={name} value={name}>
            {t(`presets.${name}`)}
          </option>
        ))}
      </NativeSelect>
      <Button size="sm" variant="outline" disabled={busy} onClick={() => onAsk(preset || null)}>
        {t("again")}
      </Button>
    </div>
  );
}

const PRESETS: SummaryPreset[] = ["general", "project", "sales"];

/**
 * A promised day as the reader's locale writes it. Read as local time, without the `Z`
 * that would make it UTC midnight - the day before, west of Greenwich.
 */
function formatDay(day: string, locale: string): string {
  return formatDate(new Date(`${day}T12:00:00`), locale);
}

/** The meeting opened on the line an item was said in, in the version that line is in. */
function sourceLink(meetingId: string, version: number | null, line: number): string {
  const params = new URLSearchParams({ line: String(line) });
  if (version !== null) params.set("version", String(version));
  return `${ROUTES.MEETINGS}/${meetingId}?${params.toString()}`;
}

function SummaryBody({ summary }: { summary: Summary }) {
  const t = useTranslations("meetings.summary");
  return (
    <>
      {summary.held && (
        <p className="bg-muted rounded-lg px-3 py-2 text-sm">{t(`held.${summary.held}`)}</p>
      )}
      <p className="text-sm whitespace-pre-wrap">{summary.body}</p>
      {summary.decisions.length > 0 && (
        <section className="space-y-2">
          <h3 className="text-sm font-medium">{t("decisions")}</h3>
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {summary.decisions.map((decision) => (
              <li key={decision}>{decision}</li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

/**
 * The owner's edit of the summary read: its text and its decisions, one a line. What was
 * typed stays when saving is refused, so a change made meanwhile costs nothing to redo.
 */
function SummaryEditor({
  summary,
  meeting,
  onDone,
}: {
  summary: Summary;
  meeting: MeetingDetail;
  onDone: () => void;
}) {
  const t = useTranslations("meetings.summary");
  const tErrors = useTranslations("errors");
  const { editSummary } = useMeetingActions(meeting);
  const [body, setBody] = useState(summary.body);
  const [decisions, setDecisions] = useState(summary.decisions.join("\n"));
  const save = async () => {
    const list = decisions
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean);
    try {
      await editSummary.mutateAsync({ body: body.trim(), decisions: list });
      toast.success(t("saved"));
      onDone();
    } catch (error) {
      toast.error(
        error instanceof ApiError && error.status === 409
          ? t("conflict")
          : getErrorMessage(error, tErrors),
      );
    }
  };
  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <div className="space-y-1">
        <Label htmlFor="meeting-summary-body">{t("body")}</Label>
        <Textarea
          id="meeting-summary-body"
          rows={8}
          maxLength={20000}
          value={body}
          onChange={(event) => setBody(event.target.value)}
        />
      </div>
      <div className="space-y-1">
        <Label htmlFor="meeting-summary-decisions">{t("decisionsEdit")}</Label>
        <Textarea
          id="meeting-summary-decisions"
          rows={4}
          value={decisions}
          onChange={(event) => setDecisions(event.target.value)}
        />
      </div>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onDone}>
          {t("cancel")}
        </Button>
        <Button type="submit" loading={editSummary.isPending} disabled={!body.trim()}>
          {t("save")}
        </Button>
      </div>
    </form>
  );
}

/**
 * Where the transcription of the recording stands when it did not complete. The
 * owner can run it again while the recording is kept.
 */
function Transcription({
  meeting,
  busy,
  onRetry,
}: {
  meeting: MeetingDetail;
  busy: boolean;
  onRetry: () => void;
}) {
  const t = useTranslations("meetings.summary.transcription");
  if (!meeting.records_audio) return null;
  if (meeting.final_status !== "failed" && meeting.final_status !== "unavailable") return null;
  const retry = meeting.owned && meeting.audio_segments > 0 && !meeting.audio_deleted_at;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border px-3 py-2">
      <p className="text-muted-foreground min-w-0 flex-1 text-sm">
        {meeting.final_status === "failed"
          ? t("failed", { error: meeting.final_error ?? t("unknown") })
          : t("unavailable")}
      </p>
      {retry && (
        <Button size="sm" variant="outline" onClick={onRetry} disabled={busy}>
          {t("again")}
        </Button>
      )}
    </div>
  );
}

function TaskRow({
  task,
  meetingId,
  transcriptVersion,
  owned,
  busy,
  onAdd,
  onDismiss,
  onEdit,
}: {
  task: TaskCandidate;
  meetingId: string;
  transcriptVersion: number | null;
  owned: boolean;
  busy: boolean;
  onAdd: () => void;
  onDismiss: () => void;
  onEdit: (change: TaskCandidateEdit) => Promise<unknown>;
}) {
  const t = useTranslations("meetings.summary");
  const locale = useLocale();
  const [editing, setEditing] = useState(false);
  if (editing) {
    return <TaskEditor task={task} onSave={onEdit} onClose={() => setEditing(false)} />;
  }
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">{task.title}</p>
        <p className="text-muted-foreground text-xs">
          {[task.assignee_name, task.due_on && t("due", { date: formatDay(task.due_on, locale) })]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </div>
      {task.line_seq !== null && (
        <Button asChild size="sm" variant="ghost">
          <Link href={sourceLink(meetingId, transcriptVersion, task.line_seq)} scroll={false}>
            {t("source")}
          </Link>
        </Button>
      )}
      {task.state === "proposed" && owned ? (
        <>
          <Button size="sm" variant="ghost" onClick={() => setEditing(true)} disabled={busy}>
            {t("editTask")}
          </Button>
          <Button size="sm" variant="ghost" onClick={onDismiss} disabled={busy}>
            {t("dismiss")}
          </Button>
          <Button size="sm" variant="outline" onClick={onAdd} disabled={busy}>
            {t("addTask")}
          </Button>
        </>
      ) : task.state === "added" && task.task_id && task.task_table_id ? (
        <Button asChild size="sm" variant="outline">
          <Link href={ROUTES.TABLE_DETAIL(task.task_table_id)}>{t("openTask")}</Link>
        </Button>
      ) : (
        task.state !== "proposed" && (
          <Badge variant="secondary">
            {t(task.state === "added" ? "taskGone" : `state.${task.state}`)}
          </Badge>
        )
      )}
    </li>
  );
}

/** Correct an action item before it is added: what it is, who took it on, and by when. */
function TaskEditor({
  task,
  onSave,
  onClose,
}: {
  task: TaskCandidate;
  onSave: (change: TaskCandidateEdit) => Promise<unknown>;
  onClose: () => void;
}) {
  const t = useTranslations("meetings.summary");
  const tErrors = useTranslations("errors");
  const [title, setTitle] = useState(task.title);
  const [owner, setOwner] = useState(task.assignee_name ?? "");
  const [due, setDue] = useState(task.due_on ?? "");
  const [saving, setSaving] = useState(false);

  const save = async () => {
    setSaving(true);
    try {
      await onSave({ title: title.trim(), assignee_name: owner.trim(), due_on: due || null });
      onClose();
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    } finally {
      setSaving(false);
    }
  };

  return (
    <li className="space-y-2 px-3 py-2">
      <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_10rem_10rem]">
        <Input
          aria-label={t("taskTitle")}
          value={title}
          maxLength={160}
          onChange={(event) => setTitle(event.target.value)}
        />
        <Input
          aria-label={t("taskOwner")}
          placeholder={t("taskOwner")}
          value={owner}
          maxLength={200}
          onChange={(event) => setOwner(event.target.value)}
        />
        <Input
          aria-label={t("taskDue")}
          type="date"
          value={due}
          onChange={(event) => setDue(event.target.value)}
        />
      </div>
      <div className="flex justify-end gap-2">
        <Button size="sm" variant="ghost" onClick={onClose} disabled={saving}>
          {t("cancel")}
        </Button>
        <Button size="sm" loading={saving} disabled={!title.trim()} onClick={() => void save()}>
          {t("save")}
        </Button>
      </div>
    </li>
  );
}

"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { CalendarClock, CalendarRange, Globe, Shuffle } from "lucide-react";
import { TimeZonePicker } from "@/components/settings/time-zone-picker";
import { WorkingHoursField } from "@/components/settings/working-hours-field";
import { Button } from "@/components/ui";
import { useSaveAccountName, useSaveAgentContext } from "@/hooks/use-account-profile";
import { getErrorMessage } from "@/lib/api-error";
import { checkPersonName, PERSON_NAME_MAX } from "@/lib/onboarding/quick-start";
import { useAuthStore } from "@/stores";
import type { WorkingHours } from "@/types/auth";
import {
  AgentTurn,
  Answers,
  Choices,
  Replies,
  type ChoiceOption,
  type Sent,
} from "./start-quick-chat";
import { TypedAnswer } from "./start-quick-steps";
import styles from "./start-quick-setup.module.css";

/**
 * Who the person is, asked in both setup conversations: the name teammates
 * see, and what every agent is told at the start of a conversation - the role,
 * what they work on, and when (#2301). The answers are the profile's own
 * fields, the ones Settings > Profile edits, so nothing here is kept twice.
 */

/** The profile's bounds on the server (`UserUpdate`). */
const JOB_MAX = 120;
const ABOUT_MAX = 500;

/** Monday to Friday, nine to five: the week most people answer with. */
const USUAL_WEEK: WorkingHours = { days: [1, 2, 3, 4, 5], start: "09:00", end: "17:00" };
/** 2024-01-01 was a Monday; ISO weekday `n` is that date plus `n - 1` days. */
const MONDAY = Date.UTC(2024, 0, 1);
const DAY_MS = 86_400_000;

/** The browser's own zone, which the person rarely needs to change. */
function detectedTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
  } catch {
    return "";
  }
}

/**
 * Working hours as a person would say them: runs of days joined
 * ("Mon–Fri", "Mon–Wed, Fri") and the hours after them.
 */
export function describeHours(hours: WorkingHours, locale: string): string {
  const day = new Intl.DateTimeFormat(locale, { weekday: "short", timeZone: "UTC" });
  const name = (iso: number) => day.format(new Date(MONDAY + (iso - 1) * DAY_MS));
  const runs: number[][] = [];
  for (const iso of [...hours.days].sort((a, b) => a - b)) {
    const run = runs.at(-1);
    if (run && run.at(-1) === iso - 1) run.push(iso);
    else runs.push([iso]);
  }
  const days = runs
    .map((run) =>
      run.length > 2
        ? `${name(run[0]!)}–${name(run.at(-1)!)}`
        : run.map((iso) => name(iso)).join(", "),
    )
    .join(", ");
  return `${days} · ${hours.start}–${hours.end}`;
}

/**
 * What a finished "about you" question is shown back as, read from the
 * account: `null` when it was left empty.
 */
export function useAboutAnswer(step: "name" | "job" | "work" | "hours"): string | null {
  const t = useTranslations("start.quick.hours");
  const locale = useLocale();
  const user = useAuthStore((store) => store.user);
  if (step === "name") return user?.full_name?.trim() || null;
  if (step === "job") return user?.job_title?.trim() || null;
  if (step === "work") return user?.about?.trim() || null;
  const zone = user?.time_zone;
  const hours = user?.working_hours;
  if (!zone && !hours) return null;
  const when = hours ? describeHours(hours, locale) : t("varies");
  return zone ? `${when} · ${zone}` : when;
}

/** The name teammates and agents see, kept on the account. */
export function NameStep({ onSent, onDone }: { onSent: Sent; onDone: () => void }) {
  const t = useTranslations("start.quick.name");
  const saveName = useSaveAccountName();
  return (
    <TypedAnswer
      copy={{
        label: t("label"),
        placeholder: t("placeholder"),
        send: t("send"),
        enter: t("enter"),
        count: (count) => t("count", { count, max: PERSON_NAME_MAX }),
        refused: (reason) => t("problems.server", { reason }),
      }}
      autoComplete="name"
      max={PERSON_NAME_MAX}
      check={(text) => {
        const check = checkPersonName(text);
        return check.ok
          ? { ok: true, value: check.name }
          : {
              ok: false,
              reply: t(`problems.${check.problem}`, { count: check.length, max: PERSON_NAME_MAX }),
            };
      }}
      save={async (name) => {
        await saveName(name);
      }}
      onSent={onSent}
      onDone={onDone}
    />
  );
}

/**
 * One of the profile's free-text answers - the role or what the person works
 * on - typed into the composer. Either may be skipped: it is knowledge for the
 * agents, and an empty field costs nothing.
 */
export function ProfileTextStep({
  field,
  onSent,
  onDone,
}: {
  field: "job" | "work";
  onSent: Sent;
  onDone: () => void;
}) {
  const quick = useTranslations("start.quick");
  const save = useSaveAgentContext();
  const max = field === "job" ? JOB_MAX : ABOUT_MAX;
  return (
    <TypedAnswer
      copy={{
        label: quick(`${field}.label`),
        placeholder: quick(`${field}.placeholder`),
        send: quick(`${field}.send`),
        enter: quick(`${field}.enter`),
        count: (count) => quick(`${field}.count`, { count, max }),
        refused: (reason) => quick(`${field}.problems.server`, { reason }),
      }}
      autoComplete={field === "job" ? "organization-title" : "off"}
      max={max}
      multiline={field === "work"}
      check={(text) => {
        const value = field === "job" ? text.replace(/\s+/g, " ").trim() : text.trim();
        const length = [...value].length;
        if (length === 0) return { ok: false, reply: quick(`${field}.problems.empty`) };
        if (length > max)
          return { ok: false, reply: quick(`${field}.problems.long`, { count: length, max }) };
        return { ok: true, value };
      }}
      save={async (value) => {
        await save(field === "job" ? { job_title: value } : { about: value });
      }}
      onSent={onSent}
      onDone={onDone}
      onSkip={onDone}
    />
  );
}

type Week = "usual" | "own" | "varies";
const WEEK_ICONS = { usual: CalendarRange, own: CalendarClock, varies: Shuffle } as const;

/**
 * When the person works: the time zone, read from the browser and changeable,
 * and the week - the usual one in one tap, their own days and hours, or none
 * when it varies. Saved together, as the profile keeps them.
 */
export function HoursStep({ onDone }: { onDone: () => void }) {
  const t = useTranslations("start.quick.hours");
  const quick = useTranslations("start.quick");
  const errors = useTranslations("errors");
  const locale = useLocale();
  const saved = useAuthStore((store) => store.user);
  const save = useSaveAgentContext();
  const [zone, setZone] = useState(() => saved?.time_zone || detectedTimeZone());
  const [own, setOwn] = useState<WorkingHours | null>(null);
  const [week, setWeek] = useState<"choose" | "own">("choose");
  const [busy, setBusy] = useState<Week | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  async function keep(choice: Week, hours: WorkingHours | null) {
    if (busy !== null) return;
    setBusy(choice);
    setFailure(null);
    try {
      await save({ time_zone: zone || null, working_hours: hours });
      onDone();
    } catch (error) {
      setFailure(getErrorMessage(error, errors));
      setBusy(null);
    }
  }
  const options: ChoiceOption<Week>[] = (["usual", "own", "varies"] as const).map((id) => ({
    id,
    title: id === "usual" ? describeHours(USUAL_WEEK, locale) : t(id),
    hint: t(`${id}Hint`),
    icon: WEEK_ICONS[id],
  }));
  // The zone heads whichever card the week is answered in, so the two read
  // as one answer rather than a field floating above the choices.
  const zoneRow = (
    <div className={styles.zoneRow}>
      <Globe className="text-muted-foreground size-4 shrink-0" aria-hidden />
      <label htmlFor="start-time-zone" className={styles.zoneLabel}>
        {t("zone")}
      </label>
      <div className={styles.zonePicker}>
        <TimeZonePicker
          id="start-time-zone"
          value={zone}
          onChange={setZone}
          disabled={busy !== null}
        />
      </div>
    </div>
  );
  return (
    <>
      {failure && (
        <AgentTurn continues>
          <p>{quick("saveFailed", { reason: failure })}</p>
        </AgentTurn>
      )}
      <Answers>
        {week === "choose" ? (
          <Choices
            label={t("label")}
            header={zoneRow}
            options={options}
            busy={busy}
            onChoose={(choice) => {
              if (choice === "own") {
                // A week being edited, else the saved one, else the usual one.
                setOwn((draft) => draft ?? saved?.working_hours ?? USUAL_WEEK);
                setWeek("own");
              } else void keep(choice, choice === "usual" ? USUAL_WEEK : null);
            }}
          />
        ) : (
          <div className={`panel composer-box ${styles.hoursPanel}`}>
            {zoneRow}
            <div className={styles.hoursBody}>
              <WorkingHoursField value={own} onChange={setOwn} disabled={busy !== null} />
              <Replies>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={busy !== null}
                  onClick={() => setWeek("choose")}
                >
                  {t("back")}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  loading={busy === "own"}
                  disabled={busy !== null || own === null}
                  onClick={() => void keep("own", own)}
                >
                  {t("save")}
                </Button>
              </Replies>
            </div>
          </div>
        )}
      </Answers>
    </>
  );
}

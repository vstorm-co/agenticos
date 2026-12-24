import type { StatusState } from "@/lib/presence-api";

/** The start of a working day, on the person's own clock. */
const MORNING_HOUR = 9;

const HOUR_MS = 60 * 60 * 1000;

/** How long each status may last: the server's bound, checked before asking it. */
const LASTS_AT_MOST_MS: Record<StatusState, number> = {
  focus: 24 * HOUR_MS,
  away: 30 * 24 * HOUR_MS,
};

export type StatusPresetId = "focusHour" | "awayTomorrow";

export interface StatusPreset {
  id: StatusPresetId;
  state: StatusState;
  until: Date;
}

function atHour(day: Date, hour: number, daysLater = 0): Date {
  return new Date(day.getFullYear(), day.getMonth(), day.getDate() + daysLater, hour);
}

/**
 * The statuses set in one click from the account menu: an hour of focus, and away
 * until nine tomorrow for leaving for the day. The same two at any hour, so the
 * menu does not change under the person; anything else is "Custom…". Tomorrow is
 * the next calendar day, also just after midnight.
 */
export function statusPresets(now: Date): StatusPreset[] {
  return [
    { id: "focusHour", state: "focus", until: new Date(now.getTime() + HOUR_MS) },
    { id: "awayTomorrow", state: "away", until: atHour(now, MORNING_HOUR, 1) },
  ];
}

export type StatusProblem = "invalid" | "past" | "focusTooLong" | "awayTooLong";

/** Why a custom status's end would be refused, or null when it would not. */
export function statusProblem(
  state: StatusState,
  until: Date | undefined,
  now: Date,
): StatusProblem | null {
  if (until === undefined || !Number.isFinite(until.getTime())) return "invalid";
  if (until <= now) return "past";
  if (until.getTime() - now.getTime() > LASTS_AT_MOST_MS[state]) {
    return state === "focus" ? "focusTooLong" : "awayTooLong";
  }
  return null;
}

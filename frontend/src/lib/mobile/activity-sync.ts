import { reportShellFailure } from "@/lib/desktop/shell";
import { endActivity, showActivity, type LiveActivity } from "./live-activities";

const RETRY_MS = [1_000, 4_000];

interface Entry {
  desired?: LiveActivity;
  confirmed?: string;
  busy: boolean;
  failures: number;
  timer?: ReturnType<typeof setTimeout>;
}

/** Serialize updates per activity. Only a native acknowledgement changes the known state. */
export class ActivitySync {
  private entries = new Map<string, Entry>();
  private stopped = false;

  sync(activities: readonly LiveActivity[]) {
    this.stopped = false;
    const next = new Map(activities.map((activity) => [activity.id, activity]));
    for (const id of next.keys()) {
      if (!this.entries.has(id)) this.entries.set(id, { busy: false, failures: 0 });
    }
    for (const [id, entry] of this.entries) {
      const desired = next.get(id);
      if (JSON.stringify(desired) === JSON.stringify(entry.desired)) continue;
      clearTimeout(entry.timer);
      entry.desired = desired;
      entry.failures = 0;
      void this.apply(id, entry);
    }
  }

  foreground() {
    for (const [id, entry] of this.entries) {
      if (entry.failures > 0) {
        clearTimeout(entry.timer);
        entry.failures = 0;
        void this.apply(id, entry);
      }
    }
  }

  stop() {
    this.stopped = true;
    for (const [id, entry] of this.entries) {
      clearTimeout(entry.timer);
      entry.desired = undefined;
      void this.apply(id, entry);
    }
  }

  private async apply(id: string, entry: Entry): Promise<void> {
    if (entry.busy) return;
    const target = entry.desired;
    const value = JSON.stringify(target);
    if (entry.confirmed === value) {
      if (!target) this.entries.delete(id);
      return;
    }
    entry.busy = true;
    try {
      if (target) await showActivity(target);
      else await endActivity(id);
      entry.confirmed = value;
      entry.failures = 0;
    } catch (error) {
      reportShellFailure(
        target ? "could not show a live activity" : "could not end a live activity",
        error,
      );
      if (!this.stopped && entry.desired === target) {
        const delay = RETRY_MS[entry.failures++];
        if (delay !== undefined) {
          entry.timer = setTimeout(() => {
            if (document.visibilityState === "visible") void this.apply(id, entry);
          }, delay);
        }
      }
    } finally {
      entry.busy = false;
    }
    // A newer target may have arrived while the bridge was busy, including sign-out.
    if (entry.desired !== target) void this.apply(id, entry);
    else if (!target && !entry.confirmed) this.entries.delete(id);
  }
}

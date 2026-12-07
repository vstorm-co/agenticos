import type { Notification } from "@/lib/notifications-api";

/** One inbox row: the newest notification, and every one it stands for (itself first). */
export interface NotificationGroup {
  item: Notification;
  repeats: Notification[];
}

// Everything the reader sees and follows; two rows that differ in none of it are the same row.
function sameRow(a: Notification, b: Notification): boolean {
  return (
    a.event_type === b.event_type &&
    a.summary === b.summary &&
    a.context_url === b.context_url &&
    JSON.stringify(a.wording_params ?? null) === JSON.stringify(b.wording_params ?? null) &&
    JSON.stringify(a.params ?? null) === JSON.stringify(b.params ?? null)
  );
}

/**
 * Folds back-to-back identical notifications into one row, so three bare "settings
 * were updated" lines read as one line marked ×3. Only neighbours fold: a repeat
 * after something else happened is news again. A row with actions of its own
 * (an outcome to settle) never folds, because each one settles separately.
 */
export function groupRepeats(notifications: Notification[]): NotificationGroup[] {
  const groups: NotificationGroup[] = [];
  for (const item of notifications) {
    const last = groups.at(-1);
    if (last && !item.outcome_id && !last.item.outcome_id && sameRow(last.item, item)) {
      last.repeats.push(item);
    } else {
      groups.push({ item, repeats: [item] });
    }
  }
  return groups;
}

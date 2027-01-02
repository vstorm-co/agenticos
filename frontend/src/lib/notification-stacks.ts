import type { Notification } from "@/lib/notifications-api";

/** One entry among the news: the newest notification, and every one it stands for. */
export interface NotificationStack {
  item: Notification;
  all: Notification[];
}

/**
 * Stacks news of one kind about one agent that came one after another, so four
 * answers in a row are one entry that opens to four. Only neighbours stack: the
 * same kind after something else happened is news again.
 */
export function stackNews(notifications: readonly Notification[]): NotificationStack[] {
  const stacks: NotificationStack[] = [];
  for (const item of notifications) {
    const last = stacks.at(-1);
    if (last?.item.event_type === item.event_type && last.item.agent?.id === item.agent?.id)
      last.all.push(item);
    else stacks.push({ item, all: [item] });
  }
  return stacks;
}

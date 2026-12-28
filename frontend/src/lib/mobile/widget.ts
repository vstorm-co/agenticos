/**
 * The phone app's home-screen widget (`mobile/src-tauri/src/widget.rs`): the
 * counts the console already reads, kept for the widget to show with the time
 * they were counted.
 */

import { invokeShell } from "@/lib/desktop/shell";

import type { Conversation } from "@/types";
import type { MobilePushPreferences } from "./notifications";

interface RecentChat {
  id: string;
  agent: string;
  updated: number;
}

/** Never send titles, message text or other people's conversations to the home screen. */
export function widgetChats(
  chats: readonly Conversation[] | undefined,
  prefs: MobilePushPreferences | undefined,
  userId: string | undefined,
): RecentChat[] {
  if (!userId || !chats || !prefs || prefs.hide_previews !== false) return [];
  return chats
    .flatMap((chat) => {
      const agent = chat.agents?.[0]?.name.trim();
      const updated = Date.parse(chat.updated_at ?? chat.created_at);
      if (
        !agent ||
        chat.user_id !== userId ||
        chat.is_archived ||
        chat.origin === "api" ||
        prefs.muted_conversations.includes(chat.id) ||
        !Number.isFinite(updated)
      )
        return [];
      return [
        {
          id: chat.id,
          agent: Array.from(agent).slice(0, 64).join(""),
          updated: Math.floor(updated / 1000),
        },
      ];
    })
    .sort((a, b) => b.updated - a.updated)
    .slice(0, 2);
}

export async function updateWidgetChats(recent: RecentChat[]): Promise<void> {
  await invokeShell("update_widget", { glance: { recent } });
}

export interface Glance {
  /** Approvals waiting for this person's decision. */
  approvals: number;
  /** This person's own runs in flight. */
  running: number;
  /** Percent of the organization's monthly cap left; null with no cap to read. */
  budget_left: number | null;
}

export async function updateWidget(glance: Glance): Promise<void> {
  await invokeShell("update_widget", { glance });
}

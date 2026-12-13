import { apiClient } from "./api-client";

export interface DayItem {
  key: string;
  kind:
    | "overdue"
    | "stalled"
    | "today"
    | "assigned"
    | "discussion"
    | "conversation"
    | "mention"
    | "record"
    | "project"
    | "gaps"
    | "approval"
    | "question"
    | "manual"
    | "failed"
    | "budget"
    | "finished"
    | "dispute"
    | "finding";
  label: string;
  href: string;
  count: number;
  mine: boolean;
  source: "user" | "agent" | "workflow" | "api" | "system" | null;
  status: string | null;
  due_at: string | null;
  ended_at: string | null;
  revision: number | null;
  mentioned: boolean;
}

export interface YourDay {
  generated_at: string;
  read: boolean;
  summary: string | null;
  state: "written" | "sources_only" | "changed";
  items: DayItem[];
  incomplete: (
    | "tasks"
    | "tables"
    | "projects"
    | "gaps"
    | "mentions"
    | "workflows"
    | "conversations"
    | "runs"
    | "approvals"
    | "questions"
    | "findings"
  )[];
  reply_agent_id: string | null;
}

export interface BriefingPreferences {
  muted_table_ids: string[];
  agent_id: string | null;
}

const day = "/me/suggestions/your-day";
const preferences = "/me/suggestions/briefing-preferences";

export const getYourDay = () => apiClient.get<YourDay | null>(day);
export const markDayRead = (time: string) =>
  apiClient.post<void>(day + "/read?generated_at=" + encodeURIComponent(time));
export const getBriefingPreferences = () => apiClient.get<BriefingPreferences>(preferences);
export const changeBriefing = (
  choice: { tableId: string; included: boolean } | { agentId: string | null },
) =>
  "tableId" in choice
    ? apiClient.put<BriefingPreferences>(preferences + "/tables/" + choice.tableId, {
        included: choice.included,
      })
    : apiClient.put<BriefingPreferences>(preferences + "/agent", { agent_id: choice.agentId });

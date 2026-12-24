/** What the console hears when a resource changes somewhere else (#2061). */

export type ChangeResource =
  | "agent"
  | "skill"
  | "context"
  | "knowledge_base"
  | "artifact"
  | "table"
  | "workflow"
  | "member"
  | "invitation"
  | "group"
  | "organization"
  | "trigger"
  | "channel"
  | "notification"
  | "secret"
  | "mcp_connection"
  | "run"
  | "eval_suite"
  | "eval_run"
  | "dataset"
  | "knowledge_gap"
  | "improvement"
  | "conversation"
  | "room"
  | "presence"
  | "table_viewers";

export type ChangeAction = "created" | "updated" | "deleted";

/** A console session, an organization API key, an MCP client signed in over
 *  OAuth, or the in-app Architect. */
export type ChangeSurface = "console" | "api_key" | "mcp" | "assistant";

interface ChangeEventBase {
  organization_id: string;
  resource: ChangeResource;
  /** The changed row; null when the write did not name one. */
  id: string | null;
  action: ChangeAction;
  /** The console tab that made the change, when one did (`X-Console-Tab`). */
  origin_tab: string | null;
}

/** A change somebody made: a write through the console, a key, MCP or the Architect. */
export interface MadeChange extends ChangeEventBase {
  surface: ChangeSurface;
  actor_user_id: string;
  actor_name: string;
}

/**
 * A change a run made rather than a request: a run moving through its states -
 * started, parked, finished - an eval suite's result settling, or a dataset the
 * case generator finished drafting into.
 */
export interface RunChange extends ChangeEventBase {
  resource: "run" | "eval_suite" | "eval_run" | "dataset";
  surface: "run";
  /** The member the run acts as, when it acts as one. */
  actor_user_id: string | null;
  actor_name: null;
}

/** Work the platform does on its own schedule, such as a grouping pass placing questions
 *  or an improvement session moving to its next stage. */
export interface SystemChange extends ChangeEventBase {
  resource: "knowledge_gap" | "improvement" | "room";
  surface: "system";
  actor_user_id: null;
  actor_name: null;
}

/** A persisted routine answer or its delivery state changed after the run ended. */
export interface RoutineChange extends ChangeEventBase {
  resource: "conversation" | "trigger";
  surface: "run";
  actor_user_id: string | null;
  actor_name: null;
}

/** A member just opened the console (#3902): read their presence again. Going
 *  offline sends nothing; it is a lifetime running out on the server. */
export interface PresenceChange extends ChangeEventBase {
  resource: "presence";
  surface: "console";
  /** The member who arrived, the same as `id`. */
  actor_user_id: string;
  actor_name: null;
}

/** Somebody opened a table, moved to another record or cell in it, or left it
 *  (#3902): read who is on it again. A tab that closes without saying so drops
 *  out on the server, and the console reads the list again now and then. */
export interface TableViewersChange extends ChangeEventBase {
  resource: "table_viewers";
  surface: "console";
  /** The member who arrived, moved or left; `id` is the table. */
  actor_user_id: string;
  actor_name: null;
}

export type ChangeEvent =
  MadeChange | RunChange | RoutineChange | SystemChange | PresenceChange | TableViewersChange;

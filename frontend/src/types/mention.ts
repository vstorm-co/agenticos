/**
 * What a person can point an agent at with `@` in the composer (#2189). A
 * `project` is the composer's alone - picking one starts the chat in it - and
 * never goes out as a mention. A `member` is a teammate the message is for
 * (#3746): told about it, and never put in front of the agent. A `participant`
 * is another agent brought into the chat, which answers the message.
 */
export type MentionKind =
  | "mcp"
  | "capability"
  | "agent"
  | "collection"
  | "skill"
  | "context"
  | "conversation"
  | "member"
  | "participant"
  | "project";

/** How a mentioned person who cannot open the chat yet is given it. */
export type MentionShare = "view" | "edit";

/** One mention as a chat frame carries it. */
export interface MentionRef {
  kind: MentionKind;
  id: string;
}

/** Something the composer offers, and what a chip draws. */
export interface Mentionable extends MentionRef {
  name: string;
  /** The MCP tools' prefix, or what an agent does. */
  detail?: string | null;
  /** The catalog's mark for an MCP server; for a capability, the tool whose icon draws it. */
  icon?: string | null;
  /** An MCP server's host, which its brand logo is drawn from. */
  host?: string | null;
  /** An agent's handle, for its face. */
  slug?: string | null;
  has_avatar?: boolean;
  avatar_color?: number | null;
  /** For a `member` who could not open the chat: shared with them as this, as it is sent. */
  share?: MentionShare;
}

export interface MentionableList {
  items: Mentionable[];
  total: number;
}

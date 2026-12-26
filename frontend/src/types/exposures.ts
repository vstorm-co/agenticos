/**
 * Types for agent exposures - where an agent is available.
 *
 * One concept covers every place an agent can be reached, which is why the
 * Builder shows one section rather than one per channel. Today that is a Slack
 * or Telegram bot; the shape is the same when a surface with its own auth is
 * added, because a surface is a row here and not a field on the spec.
 */

import type { UsageReporting } from "@/types/channels";

/** Who shares a workspace. Mirrors the backend's `SessionScope`. */
export type SessionScope = "run" | "conversation" | "channel" | "user" | "agent";

/** A place an agent can be made available. Mirrors the backend's ExposureSurface. */
export type ExposureSurface =
  | "slack"
  | "telegram"
  | "mattermost"
  | "teams"
  | "sms"
  | "email"
  | "discord"
  | "matrix"
  | "google_chat"
  | "imessage"
  | "whatsapp"
  | "zalo"
  | "feishu";

export interface ChannelObservationConfig {
  enabled: boolean;
  model_profile_id: string | null;
  instructions: string;
  decision_mode?: "llm" | "native";
  threshold_percent?: number;
  unmentioned_interval_minutes: number;
  mentioned_interval_minutes: number;
}

export interface Exposure {
  observation?: ChannelObservationConfig;
  observation_user_id?: string | null;
  id: string;
  agent_id: string;
  surface: ExposureSurface;
  channel_bot_id: string;
  /** Resolved server-side, so the section can name a place without reading bots. */
  channel_bot_name: string;
  /** Whether the bot answers people who have not linked an account, so customers talk to the agent here. */
  public_line?: boolean;
  /** Which named environment answers here; null = the default. */
  environment_id: string | null;
  /**
   * Who shares a workspace on *this* surface; null = whatever the spec says.
   *
   * A web chat and a Slack channel are not the same sharing question - one has
   * an account and a conversation, the other has a channel with threads in it -
   * and one value for both was the wrong shape. The spec keeps the default; the
   * binding that admits a run may say something else.
   */
  session_scope: SessionScope | null;
  /**
   * Added to the agent's instructions on this binding only - how to lay a
   * message out here, how to give a link, how long an answer should be.
   *
   * Appended rather than substituted, so a surface can shape an answer and
   * never contradict what the agent is for.
   */
  prompt: string | null;
  /** Current deployment defaults, shown directly in the instruction editor. */
  default_prompt?: string;
  prompt_replaces_defaults?: boolean;
  /**
   * Which channel lookups the agent may make *here*, by tool id.
   *
   * Per bound bot rather than per agent: one agent can answer on an internal
   * Mattermost and a customer Slack, and "may it read what was said in this
   * channel" is a different answer on each. New bindings grant every platform-supported tool; an explicitly
   * empty saved list grants none.
   */
  tools: string[];
  /**
   * What this binding's platform can actually answer, resolved server-side.
   *
   * Telegram gives a bot no channel search and no way to read history, so the
   * form offers a control only where there is something behind it - a checkbox
   * whose only effect is a tool that refuses is a worse answer than no
   * checkbox. The name and description are the registry's own, so the sentence
   * somebody reads while deciding to grant a tool is the one the model reads
   * before deciding to call it.
   */
  available_tools: ExposureTool[];
  /**
   * How talkative the agent is here about what a turn cost.
   *
   * On the binding rather than on the bot, where it used to sit: whether an
   * answer carries a cost footer is part of what this agent says on this
   * surface, and on the bot it was an operator's setting in a table of tokens
   * and addresses.
   */
  /**
   * Placeholders the prompt may carry, filled in from the platform per run.
   *
   * Resolved server-side and served with the binding rather than written out
   * here: what a platform can fill in is decided by what its adapter
   * implements, and a list in the browser goes on offering one the day an
   * adapter stops answering it.
   */
  available_variables: ExposureVariable[];
  usage_reporting: UsageReporting;
  is_active: boolean;
  created_at: string | null;
}

/** One placeholder a binding's instructions may carry. */
export interface ExposureVariable {
  name: string;
  description: string;
}

/** One channel lookup, as the binding's form offers it. */
export interface ExposureTool {
  scope?: "conversation" | "connection";
  id: string;
  name: string;
  description: string;
}

export interface ExposureList {
  items: (Exposure | Pick<Exposure, "surface" | "is_active">)[];
  total: number;
}

/** A bot this agent could be bound to. */
export interface ExposureTarget {
  id: string;
  platform: ExposureSurface;
  name: string;
  is_active: boolean;
  /** Whether the bot answers people who have not linked an account. */
  public_line?: boolean;
}

export interface ExposureTargetList {
  items: ExposureTarget[];
  total: number;
}

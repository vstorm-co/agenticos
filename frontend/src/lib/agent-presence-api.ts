import { z } from "zod";

import { apiClient } from "@/lib/api-client";

const presenceState = z.enum(["idle", "thinking", "working", "waiting", "stopped", "done"]);

export type PresenceState = z.infer<typeof presenceState>;

/** A call a waiting run parked, as `GET /runs/{id}/parked` reads it; only what the row uses. */
const parkedCallSchema = z.object({
  id: z.string().min(1),
  tool_name: z.string(),
  subagent_name: z.string().nullable().optional(),
  may_decide: z.boolean().optional(),
  may_approve: z.boolean().optional(),
});

const parkedQuestionSchema = z.object({
  tool_call_id: z.string().min(1),
  questions: z.array(
    z.object({
      question: z.string(),
      options: z.array(z.object({ label: z.string() })).optional(),
      multi_select: z.boolean().optional(),
      allow_custom: z.boolean().optional(),
    }),
  ),
});

const presenceRunSchema = z.object({
  run_id: z.string().min(1),
  state: presenceState,
  waiting_for: z.enum(["approval", "answer"]).nullable(),
  step: z.string().nullable(),
  step_started_at: z.string().nullable(),
  started_at: z.string(),
  ended_at: z.string().nullable(),
  place: z.enum(["chat", "routine", "channel", "delegation", "api"]),
  place_label: z.string().nullable(),
  conversation_id: z.string().nullable(),
  project_id: z.string().nullable().default(null),
  project_name: z.string().nullable().default(null),
  trigger_id: z.string().nullable(),
  for_agent_id: z.string().nullable(),
  approvals: z.array(parkedCallSchema).default([]),
  questions: z.array(parkedQuestionSchema).default([]),
  live_view: z.string().nullable().default(null),
  headline: z.string().nullable().default(null),
});

const agentPresenceSchema = z.object({
  agent_id: z.string().min(1),
  name: z.string(),
  slug: z.string(),
  has_avatar: z.boolean(),
  avatar_color: z.number().int().min(1).max(10).nullable(),
  pinned: z.boolean(),
  draft: z.boolean().default(false),
  last_conversation_id: z.string().nullable().default(null),
  /** What the agent is for, shown on its idle row until the person first runs it. */
  description: z.string().nullable().default(null),
  /** When it last ran for the person: an idle row says so. */
  last_active_at: z.string().nullable().default(null),
  state: presenceState,
  runs: z.array(presenceRunSchema),
});

const agentPresenceListSchema = z.object({
  items: z.array(agentPresenceSchema),
  total: z.number().int(),
});

export type PresenceRun = z.infer<typeof presenceRunSchema>;
export type PresenceParkedCall = z.infer<typeof parkedCallSchema>;
export type PresenceQuestion = z.infer<typeof parkedQuestionSchema>;
export type AgentPresence = z.infer<typeof agentPresenceSchema>;
export type AgentPresenceList = z.infer<typeof agentPresenceListSchema>;

/** The parked call that the reader may answer, the first of them where there are several. */
export function callToDecide(run: PresenceRun): PresenceParkedCall | undefined {
  return run.approvals.find((call) => call.may_decide);
}

/** Whether a run is parked on calls that only somebody else may answer. */
export function waitsOnOthers(run: PresenceRun): boolean {
  return run.waiting_for === "approval" && run.approvals.length > 0 && !callToDecide(run);
}

/** The caller's agents, most demanding first: what each is doing for them now. */
export async function fetchAgentPresence(): Promise<AgentPresenceList> {
  return agentPresenceListSchema.parse(await apiClient.get<unknown>("/agents/presence"));
}

export async function setAgentPin(agentId: string, pinned: boolean): Promise<void> {
  await apiClient.put(`/agents/${agentId}/pin`, { pinned });
}

/** One question's answer, as the question card sends it. */
export interface QuestionAnswer {
  selected: string[];
  answer: string;
  skipped: boolean;
}

/**
 * Answer the questions a run parked on (`POST /runs/{id}/answers`). The server
 * continues the run inside this request, so it settles only once the agent has
 * answered; a run asked in a chat posts that answer to its chat as well.
 */
export async function answerParkedRun(
  runId: string,
  responses: Record<string, QuestionAnswer[]>,
): Promise<void> {
  await apiClient.post(`/runs/${encodeURIComponent(runId)}/answers`, { responses });
}

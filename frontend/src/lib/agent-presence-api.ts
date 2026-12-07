import { z } from "zod";

import { apiClient } from "@/lib/api-client";

const presenceState = z.enum(["idle", "thinking", "working", "waiting", "stopped", "done"]);

export type PresenceState = z.infer<typeof presenceState>;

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
  trigger_id: z.string().nullable(),
  for_agent_id: z.string().nullable(),
});

const agentPresenceSchema = z.object({
  agent_id: z.string().min(1),
  name: z.string(),
  slug: z.string(),
  has_avatar: z.boolean(),
  avatar_color: z.number().int().min(1).max(10).nullable(),
  pinned: z.boolean(),
  state: presenceState,
  runs: z.array(presenceRunSchema),
});

const agentPresenceListSchema = z.object({
  items: z.array(agentPresenceSchema),
  total: z.number().int(),
});

export type PresenceRun = z.infer<typeof presenceRunSchema>;
export type AgentPresence = z.infer<typeof agentPresenceSchema>;
export type AgentPresenceList = z.infer<typeof agentPresenceListSchema>;

/** The caller's agents, most demanding first: what each is doing for them now. */
export async function fetchAgentPresence(): Promise<AgentPresenceList> {
  return agentPresenceListSchema.parse(await apiClient.get<unknown>("/agents/presence"));
}

export async function setAgentPin(agentId: string, pinned: boolean): Promise<void> {
  await apiClient.put(`/agents/${agentId}/pin`, { pinned });
}

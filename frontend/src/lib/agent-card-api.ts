import { z } from "zod";
import { apiClient } from "@/lib/api-client";

const agentCardSchema = z.object({
  id: z.string().min(1),
  slug: z.string(),
  name: z.string(),
  description: z.string().nullable(),
  kind: z.enum([
    "agent",
    "judge",
    "drafter",
    "generator",
    "classifier",
    "improver",
    "extractor",
    "coverage",
  ]),
  current_version_id: z.string().nullable(),
  current_version: z.number().int().positive().nullable(),
  can_edit: z.boolean(),
  can_publish: z.boolean(),
  status: z.enum(["draft", "published", "archived"]),
  has_avatar: z.boolean(),
  avatar_color: z.number().int().min(1).max(10).nullable(),
  categories: z.array(z.string()),
  tags: z.array(z.string()),
  can_run: z.boolean(),
  can_view_configuration: z.boolean(),
  hides_tool_calls: z.boolean().optional(),
  starters: z.array(z.string()),
});

export type AgentCard = z.infer<typeof agentCardSchema>;

/** A missing or malformed authority flag fails closed, before the Builder mounts. */
export async function fetchAgentCard(agentId: string): Promise<AgentCard> {
  return agentCardSchema.parse(await apiClient.get<unknown>(`/agents/${agentId}/card`));
}

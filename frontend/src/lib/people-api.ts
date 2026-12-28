import { z } from "zod";

import { apiClient } from "@/lib/api-client";

const personCardSchema = z.object({
  user_id: z.string().min(1),
  name: z.string(),
  has_avatar: z.boolean(),
  avatar_color: z.number().nullable(),
  role: z.string(),
  custom_role_name: z.string().nullish(),
  job_title: z.string().nullable(),
  // An IANA zone such as Europe/Warsaw; the card shows the time there, not the name.
  time_zone: z.string().nullable(),
  shared_projects: z.array(z.object({ id: z.string().min(1), name: z.string() })),
  shared_projects_total: z.number().int().nonnegative(),
});

/** A member as a colleague sees them: who they are, and the projects both can open. */
export type PersonCard = z.infer<typeof personCardSchema>;

/**
 * One member of the active organization. Somebody outside it, a deactivated
 * account and an unknown id are all refused the same way, with a 404.
 */
export async function fetchPersonCard(userId: string): Promise<PersonCard> {
  const answer = await apiClient.get<unknown>(`/people/${encodeURIComponent(userId)}`);
  return personCardSchema.parse(answer);
}

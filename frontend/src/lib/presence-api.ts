import { z } from "zod";

import { apiClient } from "@/lib/api-client";

/**
 * How many people one `GET /presence` may name: the backend's `MAX_PEOPLE`, which
 * keeps the ids inside the request line the shipped nginx accepts.
 */
export const PRESENCE_MAX_PEOPLE = 100;

const personPresenceSchema = z.discriminatedUnion("state", [
  z.object({ user_id: z.string().min(1), state: z.enum(["available", "offline"]) }),
  // A status set by hand always has an end; its line of text is optional.
  z.object({
    user_id: z.string().min(1),
    state: z.enum(["focus", "away"]),
    until: z.string(),
    text: z.string().nullable(),
  }),
]);

const personPresenceListSchema = z.object({ items: z.array(personPresenceSchema) });

export type PersonPresence = z.infer<typeof personPresenceSchema>;
export type PersonState = PersonPresence["state"];

/**
 * What each named member of the active organization is doing now. Somebody
 * outside it is left out of the answer, not refused.
 */
export async function fetchPeoplePresence(userIds: string[]): Promise<PersonPresence[]> {
  const answer = await apiClient.get<unknown>("/presence", {
    params: userIds.map((id): [string, string] => ["user_ids", id]),
  });
  return personPresenceListSchema.parse(answer).items;
}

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
  // From the person's calendar: when the meeting ends, and never what it is.
  z.object({
    user_id: z.string().min(1),
    state: z.literal("meeting"),
    until: z.string(),
    text: z.null(),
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

/** Reading your own status does not require access to the directory. */
export async function fetchMyPresence(): Promise<PersonPresence | null> {
  const answer = await apiClient.get<unknown>("/me/status");
  return personPresenceListSchema.parse(answer).items[0] ?? null;
}

/** A status a person sets by hand. Available and Offline are worked out, never set. */
export type StatusState = "focus" | "away";

export interface StatusUpdate {
  state: StatusState;
  /** An instant with an offset; Focus ends within 24 hours, Away within 30 days. */
  until: string;
  text: string | null;
}

/** Set the caller's own status in the active organization, and answer what colleagues now see. */
export async function setMyStatus(update: StatusUpdate): Promise<PersonPresence> {
  return personPresenceSchema.parse(await apiClient.put<unknown>("/me/status", update));
}

/** Clear the caller's own status in the active organization. */
export async function clearMyStatus(): Promise<void> {
  await apiClient.delete("/me/status");
}

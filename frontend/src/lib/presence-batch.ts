import { PRESENCE_MAX_PEOPLE, fetchPeoplePresence, type PersonPresence } from "@/lib/presence-api";

interface Waiting {
  resolve: (presence: PersonPresence | null) => void;
  reject: (error: unknown) => void;
}

let waiting = new Map<string, Waiting[]>();
let scheduled = false;

/**
 * One person's presence, asked for together with everybody else asked for in
 * the same task.
 *
 * Every face on a screen asks for its own person - a table draws one per row -
 * and they all ask while one render commits. Gathering them until the task ends
 * turns thirty faces into one request, each id named once, and only a crowd
 * larger than the server takes in one request is split. Resolves null for
 * somebody the server left out, who is not a member of the organization.
 */
export function loadPresence(userId: string): Promise<PersonPresence | null> {
  return new Promise((resolve, reject) => {
    const queue = waiting.get(userId) ?? [];
    queue.push({ resolve, reject });
    waiting.set(userId, queue);
    if (!scheduled) {
      scheduled = true;
      setTimeout(flush, 0);
    }
  });
}

function flush(): void {
  const asked = [...waiting];
  waiting = new Map();
  scheduled = false;
  for (let start = 0; start < asked.length; start += PRESENCE_MAX_PEOPLE) {
    const chunk = asked.slice(start, start + PRESENCE_MAX_PEOPLE);
    fetchPeoplePresence(chunk.map(([userId]) => userId)).then(
      (items) => {
        const byPerson = new Map(items.map((item) => [item.user_id, item]));
        for (const [userId, queue] of chunk) {
          for (const { resolve } of queue) resolve(byPerson.get(userId) ?? null);
        }
      },
      (error: unknown) => {
        for (const [, queue] of chunk) for (const { reject } of queue) reject(error);
      },
    );
  }
}

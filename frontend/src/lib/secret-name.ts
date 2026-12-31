import { ApiError } from "@/lib/api-error";

/** Past this many keys of one name, the vault's refusal is the more useful answer. */
const NAME_TRIES = 20;

/**
 * Stores a secret under `name`, or the first free "`name` 2", "`name` 3"...
 *
 * A vault name is unique in its organization, and a form that adds a key where it
 * is needed names it after its service without asking. The vault is asked rather
 * than the list read: a key somebody else keeps private holds its name too. A 409
 * about anything but the name is the caller's to show.
 */
export async function storeUnderFreeName<T>(
  name: string,
  store: (name: string) => Promise<T>,
): Promise<T> {
  for (let attempt = 1; ; attempt += 1) {
    const candidate = attempt === 1 ? name : `${name} ${attempt}`;
    try {
      return await store(candidate);
    } catch (error) {
      const taken =
        error instanceof ApiError && error.status === 409 && error.details?.name === candidate;
      if (!taken || attempt >= NAME_TRIES) throw error;
    }
  }
}

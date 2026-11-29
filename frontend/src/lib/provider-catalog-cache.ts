import type { QueryClient } from "@tanstack/react-query";

import { qk } from "@/lib/query-keys";
import type { SecretList } from "@/types/secrets";

/** A credential can change account or region while its public vault id stays the same. */
export function resetCredentialCatalogs(
  client: QueryClient,
  secretId: string | null,
  purpose?: string,
): Promise<void> {
  const provider =
    purpose ??
    client.getQueryData<SecretList>(qk.secrets.list())?.items.find((item) => item.id === secretId)
      ?.purpose;
  // Events and deletion may arrive without a readable vault row. Any implicit
  // listing could have used that credential; explicit other keys and profiles
  // still have their own identities and must remain untouched.
  return client.resetQueries({
    queryKey: qk.providers.all(),
    predicate: ({ queryKey }) => {
      if (queryKey[2] !== "models") return false;
      // Decision listings append a suffix after a key of variable length.
      const catalogKey = queryKey.at(-1) === "decisions" ? queryKey.slice(0, -1) : queryKey;
      const selectedSecretId = catalogKey[4];
      return typeof selectedSecretId === "string"
        ? selectedSecretId === secretId
        : provider === undefined || catalogKey[1] === provider;
    },
  });
}

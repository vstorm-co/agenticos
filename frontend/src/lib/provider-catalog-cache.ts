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
      // Listing options append suffixes after a credential key of variable length.
      const regionalKey = queryKey.at(-2) === "region" ? queryKey.slice(0, -2) : queryKey;
      const catalogKey =
        regionalKey.at(-1) === "decisions" ? regionalKey.slice(0, -1) : regionalKey;
      const selectedSecretId = catalogKey[4];
      return typeof selectedSecretId === "string"
        ? selectedSecretId === secretId
        : provider === undefined || catalogKey[1] === provider;
    },
  });
}

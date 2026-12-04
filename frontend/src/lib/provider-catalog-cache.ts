import type { QueryClient } from "@tanstack/react-query";

import { forgetPersisted } from "@/lib/persisted-query";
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
  const usedTheCredential = (queryKey: readonly unknown[]): boolean => {
    if (queryKey[0] !== "providers" || queryKey[2] !== "models") return false;
    // Listing options append suffixes after a credential key of variable length.
    const regionalKey = queryKey.at(-2) === "region" ? queryKey.slice(0, -2) : queryKey;
    const catalogKey = regionalKey.at(-1) === "decisions" ? regionalKey.slice(0, -1) : regionalKey;
    const selectedSecretId = catalogKey[4];
    return typeof selectedSecretId === "string"
      ? selectedSecretId === secretId
      : provider === undefined || catalogKey[1] === provider;
  };
  // A listing kept in the browser is keyed by organization first; a reset query
  // starts from what is kept, so the copy goes before the reset reads it.
  forgetPersisted((key) => usedTheCredential(key.slice(1)));
  return client.resetQueries({
    queryKey: qk.providers.all(),
    predicate: ({ queryKey }) => usedTheCredential(queryKey),
  });
}

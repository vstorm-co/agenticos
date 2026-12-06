"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { ActingCredentialList, CredentialsRevoked } from "@/types/credentials";

/** What acts as the signed-in person without a session, in every organization. */
export function useActingCredentials(enabled = true) {
  return useQuery({
    queryKey: qk.actingCredentials.all(),
    queryFn: () => apiClient.get<ActingCredentialList>("/users/me/credentials"),
    enabled,
  });
}

/**
 * End all of it at once. Every cached query is dropped afterwards: keys,
 * applications and routines span organizations the page does not name.
 */
export function useRevokeActingCredentials() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.post<CredentialsRevoked>("/users/me/credentials/revoke"),
    onSuccess: () => queryClient.invalidateQueries(),
  });
}

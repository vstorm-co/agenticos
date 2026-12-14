"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { useAuthStore } from "@/stores/auth-store";
import type { ActingCredentialList, CredentialsRevoked } from "@/types/credentials";

/** What acts as the signed-in person without a session, in every organization. */
export function useActingCredentials(enabled = true) {
  return useQuery({
    queryKey: qk.actingCredentials.all(),
    queryFn: () => apiClient.get<ActingCredentialList>("/users/me/credentials"),
    enabled,
  });
}

/** The review a password change left open is settled; the account no longer asks for it. */
function closeCredentialReview() {
  const { user, setUser } = useAuthStore.getState();
  if (user?.credential_review_at) setUser({ ...user, credential_review_at: null });
}

/**
 * End all of it at once. Every cached query is dropped afterwards: keys,
 * applications and routines span organizations the page does not name.
 */
export function useRevokeActingCredentials() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.post<CredentialsRevoked>("/users/me/credentials/revoke"),
    onSuccess: () => {
      closeCredentialReview();
      return queryClient.invalidateQueries();
    },
  });
}

/** Keep what a password change left acting as the person, and stop being shown it. */
export function useDismissCredentialReview() {
  return useMutation({
    mutationFn: () => apiClient.post<void>("/users/me/credentials/review/dismiss"),
    onSuccess: closeCredentialReview,
  });
}

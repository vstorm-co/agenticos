"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";
import type { ActingCredentialList, CredentialsRevoked } from "@/types/credentials";

/**
 * What acts as the signed-in person without a session, in every organization.
 *
 * `fresh` reads it again on mount even when a cached list is recent: creating a
 * key or connecting an application does not refresh the cache.
 */
export function useActingCredentials(enabled = true, { fresh = false } = {}) {
  return useQuery({
    queryKey: qk.actingCredentials.all(),
    queryFn: () => apiClient.get<ActingCredentialList>("/users/me/credentials"),
    enabled,
    refetchOnMount: fresh ? "always" : true,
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

/**
 * Settle the console after the person changed their password: drop every cached
 * read when the change revoked what acts as them, or read back whether it left a
 * review open, which the layout then shows.
 */
export function useAfterPasswordChange() {
  const queryClient = useQueryClient();
  return async (revoked: boolean) => {
    if (revoked) {
      closeCredentialReview();
      await queryClient.invalidateQueries();
      return;
    }
    try {
      const me = await apiClient.get<User>("/users/me");
      const { user, setUser } = useAuthStore.getState();
      if (user) setUser({ ...user, credential_review_at: me.credential_review_at ?? null });
    } catch {
      // The password did change; the review opens with the next read of the account.
    }
  };
}

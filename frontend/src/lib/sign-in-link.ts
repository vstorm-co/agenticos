/**
 * Asking for an emailed sign-in link.
 *
 * Opening the link is a sign-in that proves the person reads the address's mail,
 * which is what received invitations require: a password proves only that somebody
 * knows the password, and the address on an account may never have been confirmed.
 * The link lands back on `returnTo`, which the backend carries inside its token.
 */

import { apiClient } from "@/lib/api-client";

export async function requestSignInLink(email: string, returnTo: string): Promise<void> {
  await apiClient.post("/auth/magic-link/request", { email, return_to: returnTo });
}

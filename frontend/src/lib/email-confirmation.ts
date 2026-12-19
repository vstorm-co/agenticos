/**
 * The refusal an account meets while its email address is unconfirmed and the
 * deployment requires a confirmed one.
 *
 * Password sign-in answers it after mailing a sign-in link, which is what
 * confirms the address. A refresh, an API call or an API key answers it too, so
 * an account signed in before the setting was turned on is sent back to sign in.
 */

import { ApiError } from "@/lib/api-error";

export const EMAIL_CONFIRMATION_REQUIRED = "EMAIL_CONFIRMATION_REQUIRED";

/** The sign-in page's `reason` when a session ended on this refusal. */
export const CONFIRMATION_REASON = "email-confirmation";

/** Whether a failure is the refusal of an unconfirmed address. */
export function confirmationRequired(error: unknown): boolean {
  return error instanceof ApiError && error.code === EMAIL_CONFIRMATION_REQUIRED;
}

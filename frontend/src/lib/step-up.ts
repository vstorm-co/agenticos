import type { StepUpMethod } from "@/stores/step-up-store";

/**
 * How a refused response asks the person to confirm it is them, or null when it
 * is some other refusal.
 *
 * Changing the account's email, handing over or deleting an organization,
 * inviting people, issuing an API key and connecting an application are refused
 * with `STEP_UP_REQUIRED` a while after signing in. The body is read from a clone,
 * so the caller can still read it as the refusal it is.
 */
export async function stepUpMethod(response: Response): Promise<StepUpMethod | null> {
  if (response.status !== 403) return null;
  let body: unknown;
  try {
    body = await response.clone().json();
  } catch {
    return null;
  }
  if (typeof body !== "object" || body === null || !("error" in body)) return null;
  const error = body.error;
  if (typeof error !== "object" || error === null || !("code" in error)) return null;
  if (error.code !== "STEP_UP_REQUIRED") return null;
  const details = "details" in error ? error.details : null;
  const signIn =
    typeof details === "object" &&
    details !== null &&
    "method" in details &&
    details.method === "sign_in";
  return signIn ? "sign_in" : "password";
}

/**
 * How an authorization with Dropbox ended, as the vault page reads it from the URL.
 *
 * The callback route redirects the browser back with `?dropbox=<outcome>` and, for
 * a renewed credential, `&previous=<what became of the earlier authorization>`. A
 * query string can be written by anyone, so only the names below are believed and
 * the page answers each with its own copy; nothing Dropbox said travels in it.
 */
export const DROPBOX_OUTCOMES = [
  "authorized",
  "held",
  "declined",
  "expired",
  "other_account",
  "no_refresh_token",
  "refused",
  "unreachable",
  "missing",
  "failed",
] as const;

export type DropboxOutcome = (typeof DROPBOX_OUTCOMES)[number];

export const DROPBOX_PREVIOUS = ["revoked", "not_revoked", "kept"] as const;

export type DropboxPrevious = (typeof DROPBOX_PREVIOUS)[number];

/** The query parameters this outcome travels in, for the page to strip once read. */
export const DROPBOX_PARAMS = ["dropbox", "previous", "flow"] as const;

export function isDropboxOutcome(value: unknown): value is DropboxOutcome {
  return DROPBOX_OUTCOMES.some((outcome) => outcome === value);
}

function isDropboxPrevious(value: unknown): value is DropboxPrevious {
  return DROPBOX_PREVIOUS.some((previous) => previous === value);
}

export interface DropboxResult {
  outcome: DropboxOutcome;
  previous: DropboxPrevious | null;
  /** `create` when a new credential's dialog is waiting to be reopened; null for a renewal. */
  flow: "create" | null;
}

/** The outcome in a query string, or null when there is none or it is not one of ours. */
export function readDropboxOutcome(search: string): DropboxResult | null {
  const params = new URLSearchParams(search);
  const outcome = params.get("dropbox");
  if (!isDropboxOutcome(outcome)) return null;
  const previous = params.get("previous");
  return {
    outcome,
    previous: isDropboxPrevious(previous) ? previous : null,
    flow: params.get("flow") === "create" ? "create" : null,
  };
}

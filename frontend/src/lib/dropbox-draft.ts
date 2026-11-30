import type { SecretVisibility } from "@/types/secrets";

/**
 * What was typed in the Add dialog before leaving for Dropbox, kept so a failed return
 * can reopen the dialog as it was.
 *
 * Only what is not secret: the name, the note, who may use it and the app key. The app
 * secret is deliberately not here, and neither is anything Dropbox or the backend issues
 * (the state, a code, a refresh token, the reference to a held grant). The person
 * retypes the secret. It lives in `sessionStorage`, which is per tab and ends with it,
 * and every access is guarded: a browser that refuses it just reopens the dialog empty.
 * It is kept under the user and organization that typed it and read back only by the
 * same pair, and signing out clears it.
 */
export interface DropboxDraft {
  name: string;
  description: string | null;
  visibility: SecretVisibility;
  app_key: string;
}

/** Who typed a draft: the signed-in user in the active organization. */
export interface DropboxDraftOwner {
  userId: string | null;
  orgId: string | null;
}

const KEY = "agenticos.dropbox.draft";

function ownerKey({ userId, orgId }: DropboxDraftOwner): string {
  return `${userId ?? ""}:${orgId ?? ""}`;
}

export function saveDropboxDraft(draft: DropboxDraft, owner: DropboxDraftOwner): void {
  try {
    // Picked field by field, so a caller passing more than it should cannot store it.
    const { name, description, visibility, app_key } = draft;
    window.sessionStorage.setItem(
      KEY,
      JSON.stringify({ name, description, visibility, app_key, owner: ownerKey(owner) }),
    );
  } catch {
    // Storage is a convenience; without it the dialog reopens empty.
  }
}

function isDraft(value: unknown): value is DropboxDraft {
  if (value === null || typeof value !== "object") return false;
  const { name, description, visibility, app_key } = value as Record<string, unknown>;
  return (
    typeof name === "string" &&
    (description === null || typeof description === "string") &&
    (visibility === "private" || visibility === "team" || visibility === "org") &&
    typeof app_key === "string"
  );
}

/**
 * The draft, or null when there is none, it is not one of ours, another user or
 * organization kept it, or storage is unavailable.
 */
export function readDropboxDraft(owner: DropboxDraftOwner): DropboxDraft | null {
  try {
    const raw = window.sessionStorage.getItem(KEY);
    if (raw === null) return null;
    const parsed: unknown = JSON.parse(raw);
    if (!isDraft(parsed) || (parsed as { owner?: unknown }).owner !== ownerKey(owner)) {
      return null;
    }
    const { name, description, visibility, app_key } = parsed;
    return { name, description, visibility, app_key };
  } catch {
    return null;
  }
}

export function clearDropboxDraft(): void {
  try {
    window.sessionStorage.removeItem(KEY);
  } catch {
    // Nothing to clear if storage cannot be reached.
  }
}

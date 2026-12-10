import { clientUuid } from "@/lib/ids";
import type { SecretVisibility } from "@/types/secrets";

import { SealedStore } from "./offline/sealed-store";

/** Restore these fields after a failed consent. The app secret is retyped. */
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

interface StoredDraft extends DropboxDraft {
  owner: string;
}

const KEY = "agenticos.dropbox.draft";
const DATABASE = "agenticos-dropbox-drafts";
const MAX_AGE_MS = 15 * 60 * 1000;
const REFERENCE = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

type DraftStore = SealedStore<Record<string, StoredDraft>>;

function ownerKey({ userId, orgId }: DropboxDraftOwner): string | null {
  return userId && orgId ? JSON.stringify([userId, orgId]) : null;
}

function removeReference(expected?: string): string | null {
  try {
    const reference = window.sessionStorage.getItem(KEY);
    if (expected !== undefined && reference !== expected) return null;
    window.sessionStorage.removeItem(KEY);
    // Drop plaintext drafts from earlier builds rather than restoring them.
    return reference && REFERENCE.test(reference) ? reference : null;
  } catch {
    return null;
  }
}

async function withStore<T>(action: (store: DraftStore) => Promise<T>): Promise<T | null> {
  let store: DraftStore | undefined;
  try {
    // The database has one key even when different tabs use different organizations.
    // The reference and the encrypted owner together qualify each individual draft.
    store = await SealedStore.open<Record<string, StoredDraft>>(DATABASE, undefined, DATABASE);
    return await action(store);
  } catch {
    // Draft restoration is optional on devices where local storage or crypto is unavailable.
    return null;
  } finally {
    store?.close();
  }
}

export async function saveDropboxDraft(
  draft: DropboxDraft,
  owner: DropboxDraftOwner,
): Promise<string | null> {
  const previous = removeReference();
  const ownerId = ownerKey(owner);
  if (ownerId === null) {
    await discard(previous);
    return null;
  }

  let reference: string;
  try {
    reference = clientUuid();
    window.sessionStorage.setItem(KEY, reference);
  } catch {
    await discard(previous);
    return null;
  }

  // Pick only these fields even if the caller passes the entire OAuth form.
  const { name, description, visibility, app_key } = draft;
  const saved = await withStore(async (store) => {
    if (previous !== null) await store.delete(previous);
    await store.prune(MAX_AGE_MS);
    await store.put(reference, { name, description, visibility, app_key, owner: ownerId });
    // Reset, logout or another attempt can remove the reference while the write is pending.
    if (window.sessionStorage.getItem(KEY) === reference) return reference;
    await store.delete(reference);
    return null;
  });
  if (saved === null) removeReference(reference);
  return saved;
}

/** Consume a draft once, for the same signed-in user and organization that wrote it. */
export async function takeDropboxDraft(owner: DropboxDraftOwner): Promise<DropboxDraft | null> {
  const reference = removeReference();
  if (reference === null) return null;
  const draft = await withStore(async (store) => (await store.take(reference, MAX_AGE_MS))?.value);
  if (!draft || draft.owner !== ownerKey(owner)) return null;
  const { name, description, visibility, app_key } = draft;
  return { name, description, visibility, app_key };
}

export async function clearDropboxDraft(reference?: string): Promise<void> {
  const current = removeReference(reference);
  await discard(reference ?? current);
}

async function discard(reference: string | null): Promise<void> {
  if (reference !== null) await withStore((store) => store.delete(reference));
}

"use client";

import { createContext, useCallback, useContext, useState } from "react";

import type { ComposerDraft } from "./chat-input";

type Compose = (text: string) => void;

/** Adds text to this chat's message box, after what the person has written. Never sends it. */
export const ComposerDraftContext = createContext<Compose | null>(null);

export function useComposeDraft(): Compose | null {
  return useContext(ComposerDraftContext);
}

/**
 * The draft a chat's own pieces ask for, ahead of the one the page passes in.
 * One chat's slot: a card in another chat on the page has its own.
 */
export function useComposerDraftSlot(outer?: ComposerDraft): [Compose, ComposerDraft | undefined] {
  const [local, setLocal] = useState<ComposerDraft>();
  const compose = useCallback<Compose>(
    (text) => setLocal({ text, append: true, consume: () => setLocal(undefined) }),
    [],
  );
  return [compose, local ?? outer];
}

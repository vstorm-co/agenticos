"use client";

import { createContext, useContext } from "react";

import type { SourceItem } from "@/lib/chat-sources";

/**
 * What a rendered answer knows about itself, for the pieces drawn deep inside
 * its markdown: the sources its citation numbers point at, so a number can
 * preview its passage in place in the prose.
 */
export interface AnswerInfo {
  messageId: string;
  sources: readonly SourceItem[];
  /** Opens the sources panel at a citation; absent where the answer cites nothing. */
  cite?: (index: number) => void;
}

export const AnswerContext = createContext<AnswerInfo | null>(null);

export function useAnswerInfo(): AnswerInfo | null {
  return useContext(AnswerContext);
}

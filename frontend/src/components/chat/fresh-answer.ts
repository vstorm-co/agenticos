"use client";

import { createContext, useContext } from "react";

import type { DelegateRef } from "@/lib/delegations";

/**
 * Whether the reader watched this answer being made, and who made it.
 *
 * What a card does as it arrives - a row pushing in, a value typed into its cell -
 * says "this just happened". In a conversation opened later nothing just happened,
 * so there the card is simply there.
 */
export interface Freshness {
  fresh: boolean;
  /** Who made the answer. */
  agent: DelegateRef | null;
}

export const FreshAnswer = createContext<Freshness>({ fresh: false, agent: null });

export function useFreshAnswer(): Freshness {
  return useContext(FreshAnswer);
}

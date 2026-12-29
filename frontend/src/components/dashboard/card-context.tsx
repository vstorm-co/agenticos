"use client";

import { createContext, use, type ReactNode } from "react";

interface CardContextValue {
  /**
   * What Customize puts at the end of a card's title row: the grip and its menu.
   * A card that has them is being arranged, so its content stops answering.
   */
  controls?: ReactNode;
  /** Nothing in the card moves: it is being arranged, or shown small in the catalog. */
  still?: boolean;
  /** Show a longer period. Only where the page has a period to change. */
  onWiden?: () => void;
}

/** What a card is standing in: the page, Customize, or the catalog. */
export const CardContext = createContext<CardContextValue>({});

export function useCardContext(): CardContextValue {
  return use(CardContext);
}

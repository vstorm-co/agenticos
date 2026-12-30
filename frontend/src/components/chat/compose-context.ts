"use client";

import { createContext } from "react";

/** Puts words in this conversation's composer; absent where nobody can write. */
export const ComposeContext = createContext<((text: string) => void) | undefined>(undefined);

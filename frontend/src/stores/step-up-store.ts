"use client";

import { create } from "zustand";

/** How the account confirms it is the person: its password, or signing in again. */
export type StepUpMethod = "password" | "sign_in";

interface StepUpState {
  /** The confirmation the console is waiting on, or null when it waits on none. */
  method: StepUpMethod | null;
  /**
   * Ask the person to confirm it is them. Resolves true once they have, false when
   * they decline. Requests refused together share the one question.
   */
  ask: (method: StepUpMethod) => Promise<boolean>;
  /** Answer the question that is open. */
  settle: (confirmed: boolean) => void;
}

// Outside the state: a pending answer is not something a render reads.
let pending: Promise<boolean> | null = null;
let answer: ((confirmed: boolean) => void) | null = null;

export const useStepUpStore = create<StepUpState>((set) => ({
  method: null,
  ask: (method) => {
    if (pending) return pending;
    pending = new Promise<boolean>((resolve) => {
      answer = resolve;
    });
    set({ method });
    return pending;
  },
  settle: (confirmed) => {
    answer?.(confirmed);
    pending = null;
    answer = null;
    set({ method: null });
  },
}));

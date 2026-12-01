"use client";

import { create } from "zustand";

/** How the account confirms it is the person: its password, or signing in again. */
export type StepUpMethod = "password" | "sign_in";

interface StepUpState {
  /** The confirmation the console is waiting on, or null when it waits on none. */
  method: StepUpMethod | null;
  /** Identity of this prompt, so a late reply cannot answer its successor. */
  requestId: number | null;
  /** A reset also cancels requests whose first refusal has not arrived yet. */
  cancellationGeneration: number;
  /**
   * Ask the person to confirm it is them. Resolves true once they have, false when
   * they decline. Requests refused together share the one question.
   */
  ask: (method: StepUpMethod) => Promise<boolean>;
  /** Answer the question that is open. */
  settle: (confirmed: boolean, expectedId?: number) => void;
}

// Outside the state: a pending answer is not something a render reads.
let nextRequestId = 0;
let pending: Promise<boolean> | null = null;
let answer: ((confirmed: boolean) => void) | null = null;

export const useStepUpStore = create<StepUpState>((set, get) => ({
  method: null,
  requestId: null,
  cancellationGeneration: 0,
  ask: (method) => {
    if (pending) return pending;
    pending = new Promise<boolean>((resolve) => {
      answer = resolve;
    });
    set({ method, requestId: ++nextRequestId });
    return pending;
  },
  settle: (confirmed, expectedId) => {
    if (expectedId !== undefined && get().requestId !== expectedId) return;
    answer?.(confirmed);
    pending = null;
    answer = null;
    set({
      method: null,
      requestId: null,
      cancellationGeneration: get().cancellationGeneration + (confirmed ? 0 : 1),
    });
  },
}));

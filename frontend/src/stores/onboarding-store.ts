"use client";

import { create } from "zustand";

import type { FlowId } from "@/lib/onboarding/flows";

/**
 * How the tour was opened, and where it has reached.
 *
 * `"tour"` is the first-run walkthrough: every page in order, and closing it
 * records that onboarding is done. `"page"` is the per-page "?" replay: only the
 * current page's highlights, and closing it records nothing — it is contextual
 * help a returning user asked for, not the first run. `"flow"` is a Phase-2
 * interactive walkthrough where the reader actually creates something; it is not
 * driven by driver.js (its overlay would cover the create dialog) but by the
 * coach in `components/onboarding`, and `flowId` says which one is running.
 *
 * UI state only, per the store rule. Whether a user has *finished* onboarding is
 * server truth (`users.onboarding_completed_at`, read through the auth store and
 * written through `PATCH /users/me`), never kept here: a persisted browser flag
 * would let the tour reappear on the next device, and a cleared one would lose a
 * dismissal a colleague made on a shared machine. Nothing in this store survives
 * a reload, which is the point.
 */
export type OnboardingMode = "tour" | "page" | "flow";

/**
 * A reader's answer at a fork in a flow — the "no knowledge base yet, create
 * one?" question. `"yes"` opens the detour that guides the creation and the
 * round-trip back; `"skip"` steps over it. Kept per running flow and cleared
 * when the next one starts, because it is a decision inside a flow, not state
 * that should outlive it.
 */
export type ChoiceValue = "yes" | "skip";

interface OnboardingState {
  isOpen: boolean;
  index: number;
  mode: OnboardingMode;
  /** Which interactive flow is running, when `mode === "flow"`; `null` otherwise. */
  flowId: FlowId | null;
  /**
   * The flow the reader is being *offered*, if any — the "Create X? [Yes] [Not
   * now]" prompt. Independent of `isOpen`: an offer can sit over a closed
   * walkthrough (the "?" walk has ended) and only becomes a running flow if
   * accepted. `null` means no prompt is showing.
   */
  offer: FlowId | null;
  /**
   * Whether the current `offer` was produced by the first-run tour rather than a
   * section's "?" walk — snapshotted when the offer is made, because `mode` is
   * mutable and a later `openPage()` would otherwise flip a tour offer's origin
   * mid-flight. Only the tour's `create-agent` offer is gated on the agent count;
   * the "?" walk's is not, and reading live `mode` at render let a suppressed
   * tour offer resurface over the next walk. `false` when there is no offer.
   */
  offerFromTour: boolean;
  /**
   * The forks the reader has answered in the running flow, keyed by the
   * question step's id. A detour step runs only when its `requires` question is
   * answered `"yes"` here, so recording an answer is what widens the step list
   * to include the guided creation. Emptied at every flow start.
   */
  choices: Record<string, ChoiceValue>;
  /**
   * The agent created earlier in a `create-agent` flow, so the round-trip after
   * a knowledge or skill detour can point back at *that* agent's card — the one
   * the reader just built — rather than the first in the gallery. Captured by
   * the coach from the builder URL and cleared at every flow start.
   */
  flowAgentId: string | null;
  /** Whether the current agent page renders a public profile instead of the Builder. */
  chatOnlyAgentPage: boolean;
  setChatOnlyAgentPage: (chatOnlyAgentPage: boolean) => void;
  /**
   * Whether the page on screen is a system agent's builder, which its path cannot
   * say: the "?" walks that page's own stops and offers it no flow. Set by the
   * builder while it is mounted.
   */
  systemAgentPage: boolean;
  setSystemAgentPage: (systemAgentPage: boolean) => void;
  /** The full walkthrough, opened explicitly from the beginning. */
  openTour: () => void;
  /** The current page's highlights only — the header "?" button. */
  openPage: () => void;
  /** Start an interactive flow, clearing any offer, choices and captured id that led here. */
  openFlow: (flowId: FlowId) => void;
  /** Show the "Create X?" prompt for a flow, without starting it. */
  openOffer: (flowId: FlowId) => void;
  /** Dismiss the prompt — the reader declined, and nothing is recorded. */
  dismissOffer: () => void;
  /** Record a fork's answer and move to `nextIndex` in one update. */
  answer: (questionId: string, value: ChoiceValue, nextIndex: number) => void;
  /** Remember the agent the flow just created, for the return leg of a detour. */
  setFlowAgentId: (agentId: string) => void;
  /** Put a running flow back exactly where it was — see `RunningFlow`. */
  resume: (flow: RunningFlow) => void;
  close: () => void;
  setIndex: (index: number) => void;
}

/**
 * A running flow, small enough to hand across a full-page navigation.
 *
 * Connecting an MCP server over OAuth leaves the app entirely — `window.location`
 * is assigned the provider's consent URL, and the callback returns through another
 * full load — so a walk that reached the connect form was simply gone by the time
 * the connection it created came back, taking the rest of a half-built agent with
 * it. This is what `onboarding-flows.tsx` stows in `sessionStorage` on the way out
 * and puts back on the way in.
 *
 * `sessionStorage`, and only for the length of one redirect: it is scoped to the
 * one browser tab and read once, so it carries a walk across a navigation without
 * making any of this store durable. What must never persist is whether onboarding
 * is *finished* — that is server truth on the user row, for the reasons the
 * docstring above gives — and none of these fields say anything about it.
 */
export interface RunningFlow {
  flowId: FlowId;
  index: number;
  choices: Record<string, ChoiceValue>;
  flowAgentId: string | null;
}

export const useOnboardingStore = create<OnboardingState>((set) => ({
  isOpen: false,
  index: 0,
  mode: "tour",
  flowId: null,
  offer: null,
  offerFromTour: false,
  choices: {},
  flowAgentId: null,
  chatOnlyAgentPage: false,
  setChatOnlyAgentPage: (chatOnlyAgentPage) => set({ chatOnlyAgentPage }),
  systemAgentPage: false,
  setSystemAgentPage: (systemAgentPage) => set({ systemAgentPage }),
  openTour: () => set({ isOpen: true, index: 0, mode: "tour", flowId: null }),
  openPage: () => set({ isOpen: true, index: 0, mode: "page", flowId: null }),
  openFlow: (flowId) =>
    set({
      isOpen: true,
      index: 0,
      mode: "flow",
      flowId,
      offer: null,
      offerFromTour: false,
      choices: {},
      flowAgentId: null,
    }),
  // Snapshots the origin here, not at render: `mode` is mutable, and a walk the
  // reader opens after a suppressed tour offer would otherwise flip that offer's
  // origin and pop it over the new walk.
  openOffer: (flowId) => set((state) => ({ offer: flowId, offerFromTour: state.mode === "tour" })),
  dismissOffer: () => set({ offer: null, offerFromTour: false }),
  // One update, because the recorded answer is what widens the step list and the
  // index has to land inside the widened one. Where it lands is the caller's to
  // decide: this store cannot see the step list, and the answer's destination
  // depends on it — a fork with nothing after it once stepped past the end and
  // trapped the reader on the question they had just answered. `useOnboardingFlow`
  // resolves that against the list the choice produces.
  answer: (questionId, value, nextIndex) =>
    set((state) => ({
      choices: { ...state.choices, [questionId]: value },
      index: nextIndex,
    })),
  setFlowAgentId: (agentId) => set({ flowAgentId: agentId }),
  resume: ({ flowId, index, choices, flowAgentId }) =>
    set({
      isOpen: true,
      mode: "flow",
      flowId,
      index,
      choices,
      flowAgentId,
      offer: null,
      offerFromTour: false,
    }),
  close: () => set({ isOpen: false }),
  setIndex: (index) => set({ index }),
}));

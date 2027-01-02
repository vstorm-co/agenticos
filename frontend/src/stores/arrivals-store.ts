import { create } from "zustand";

/**
 * What the console may open by itself, in the order a person meets it.
 *
 * Each used to decide alone, so a sign-in could bring the permissions, the release
 * notes, a hint and blobby at once. Now each asks for its turn, and one is open at a
 * time: what the app needs from the person, then what is new, then what merely offers
 * itself. The desktop's blobby comes after all of them (`useCompanionArrival`).
 */
export const ARRIVALS = ["setup", "whatsNew", "architect", "install"] as const;
export type Arrival = (typeof ARRIVALS)[number];
/** `checking` keeps the later ones waiting while it finds out whether it has anything to say. */
export type ArrivalState = "none" | "checking" | "ready";

/** A breath between one closing and the next opening. */
export const ARRIVAL_PAUSE_MS = 800;
/** A check that never ends - a computer that keeps reconnecting - must not hold the rest back. */
export const ARRIVAL_CHECK_MS = 5000;

interface ArrivalsState {
  asking: Partial<Record<Arrival, Exclude<ArrivalState, "none">>>;
  showing: Arrival | null;
  ask: (arrival: Arrival, state: ArrivalState) => void;
}

/** Anything a person opened themself, or a walkthrough, goes before all of these. */
function occupied(): boolean {
  return document.querySelector('[role="dialog"], [role="alertdialog"], .driver-popover') !== null;
}

/** Whose turn it is once nothing is open, or null while somebody is still checking. */
function nextArrival(asking: ArrivalsState["asking"]): Arrival | null {
  const first = ARRIVALS.find((arrival) => asking[arrival]);
  return first && asking[first] === "ready" ? first : null;
}

let stopWaiting: (() => void) | null = null;

export const useArrivalsStore = create<ArrivalsState>((set, get) => {
  const show = () => {
    const next = nextArrival(get().asking);
    if (!next || get().showing || occupied()) return;
    stopWaiting?.();
    set({ showing: next });
  };
  const schedule = () => {
    stopWaiting?.();
    if (get().showing || !nextArrival(get().asking)) return;
    let observer: MutationObserver | null = null;
    const timer = setTimeout(() => {
      // Whatever is in the way closes by leaving the page's markup.
      observer = new MutationObserver(show);
      observer.observe(document.body, { childList: true, subtree: true });
      show();
    }, ARRIVAL_PAUSE_MS);
    stopWaiting = () => {
      clearTimeout(timer);
      observer?.disconnect();
      stopWaiting = null;
    };
  };
  return {
    asking: {},
    showing: null,
    ask: (arrival, state) => {
      const { [arrival]: before, ...others } = get().asking;
      if ((before ?? "none") === state) return;
      // One that is open stays open while it checks again: it would close and come back.
      const leaves = get().showing === arrival && state === "none";
      set({
        asking: state === "none" ? others : { ...others, [arrival]: state },
        ...(leaves && { showing: null }),
      });
      schedule();
    },
  };
});

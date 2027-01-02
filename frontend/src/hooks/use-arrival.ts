"use client";

import { useEffect, useState } from "react";

import {
  ARRIVAL_CHECK_MS,
  ARRIVAL_PAUSE_MS,
  useArrivalsStore,
  type Arrival,
  type ArrivalState,
} from "@/stores/arrivals-store";

/** Whether it is this one's turn to be open. See `ARRIVALS` for the order. */
export function useArrival(arrival: Arrival, state: ArrivalState): boolean {
  const ask = useArrivalsStore((store) => store.ask);
  const showing = useArrivalsStore((store) => store.showing === arrival);
  useEffect(() => {
    ask(arrival, state);
    if (state !== "checking" || showing) return;
    const timer = setTimeout(() => ask(arrival, "none"), ARRIVAL_CHECK_MS);
    return () => clearTimeout(timer);
  }, [arrival, ask, showing, state]);
  useEffect(() => () => ask(arrival, "none"), [arrival, ask]);
  return showing && state !== "none";
}

/** Whether the two that cover the screen are through, for what comes after them. */
export function useArrivalsOver(): boolean {
  const quiet = useArrivalsStore(
    ({ asking, showing }) =>
      !asking.setup && !asking.whatsNew && showing !== "setup" && showing !== "whatsNew",
  );
  const [over, setOver] = useState(false);
  useEffect(() => {
    if (!quiet || over) return;
    const timer = setTimeout(() => setOver(true), ARRIVAL_PAUSE_MS);
    return () => clearTimeout(timer);
  }, [quiet, over]);
  return over;
}

"use client";

import { useEffect, useState } from "react";

/** How long a finished save stays said where it was made. */
const SAID_MS = 1400;

/**
 * True for a moment after a save ends well: the tick beside a field, or in place
 * of the button's words, that says it without a message elsewhere on the page.
 */
export function useJustSaved(saving: boolean, failed: boolean): boolean {
  const [was, setWas] = useState(saving);
  const [said, setSaid] = useState(false);
  if (was !== saving) {
    setWas(saving);
    setSaid(!saving && !failed);
  }
  useEffect(() => {
    if (!said) return;
    const timer = setTimeout(() => setSaid(false), SAID_MS);
    return () => clearTimeout(timer);
  }, [said]);
  return said;
}

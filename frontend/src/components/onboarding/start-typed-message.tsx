"use client";

import { useContext, useEffect, useLayoutEffect, useState } from "react";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { TypingGate } from "./start-quick-chat";
import styles from "./start-typed-message.module.css";

/** Reserve the full text's geometry; assistive technology hears one complete message. */
export function StartTypedMessage({ message }: { message: string }) {
  const gate = useContext(TypingGate);
  const instant = gate?.instant === true;
  const [typed, setLength] = useState(0);
  // A reloaded page shows the question it was on whole rather than typing it again.
  const length = instant ? message.length : typed;
  const reducedMotion = useReducedMotion();
  const done = length >= message.length;
  // Before paint, so the answers never flash in under a question still to be written.
  useLayoutEffect(() => {
    if (done || gate === null) return;
    return gate.begin();
  }, [done, gate]);
  useEffect(() => {
    if (instant) return;
    if (reducedMotion) {
      const frame = requestAnimationFrame(() => setLength(message.length));
      return () => cancelAnimationFrame(frame);
    }
    let frame: number;
    const started = performance.now();
    const tick = (now: number) => {
      const next = Math.min(message.length, Math.ceil(((now - started) / 1400) * message.length));
      setLength(next);
      if (next < message.length) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [message, reducedMotion, instant]);
  return (
    <span className={styles.message}>
      <span className={styles.full}>{message}</span>
      <span className={styles.typed} aria-hidden>
        {message.slice(0, length)}
      </span>
    </span>
  );
}

"use client";

import { useEffect, useState, type RefObject } from "react";

import { diffWords } from "@/lib/word-diff";
import { MAX_DIFF_LINES } from "@/lib/diff";
import { layout, locate } from "./frame-comments";

/** What each App said the last time it was on screen, so its next version can be compared. */
const lastSeen = new Map<string, { version: number; text: string }>();

/** A rewrite is not a change to point at: past this the whole page would flash. */
const MOST = 12;

/** The words of `after` that `before` did not have; none for a page rewritten throughout. */
export function newWords(before: string, after: string): string[] {
  const long = (text: string) => text.split(/\s+/).length > MAX_DIFF_LINES;
  if (long(before) || long(after)) return [];
  const added = diffWords(before, after).after.flatMap(({ text, changed }) =>
    changed ? [text] : [],
  );
  return added.length > MOST ? [] : added;
}

/** Lights up the words a new version brought, where they stand on the page. */
export function FrameChanges({
  frame,
  artifactId,
  version,
  flash,
}: {
  frame: RefObject<HTMLIFrameElement | null>;
  artifactId: string;
  version: number;
  flash: boolean;
}) {
  const [marks, setMarks] = useState<ReturnType<typeof locate>>([]);
  useEffect(() => {
    const page = frame.current?.contentWindow;
    if (!page) return;
    const measure = (enabled: boolean) =>
      page.postMessage({ type: "agenticos:measure", enabled }, "*");
    const receive = (event: MessageEvent<unknown>) => {
      if (event.source !== page) return;
      const said = layout.safeParse(event.data);
      if (!said.success || said.data.text === "") return;
      measure(false);
      window.removeEventListener("message", receive);
      const before = lastSeen.get(artifactId);
      lastSeen.set(artifactId, { version, text: said.data.text });
      if (flash && before && before.version < version)
        setMarks(newWords(before.text, said.data.text).flatMap((part) => locate(said.data, part)));
    };
    window.addEventListener("message", receive);
    measure(true);
    return () => {
      window.removeEventListener("message", receive);
      measure(false);
    };
  }, [frame, artifactId, version, flash]);
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
      {marks.map((rect, index) => (
        <span
          key={index}
          data-app-changed
          style={rect}
          className="absolute rounded-md bg-amber-400/40 opacity-0"
        />
      ))}
    </div>
  );
}

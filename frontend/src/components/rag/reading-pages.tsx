"use client";

import { useEffect, useState } from "react";

import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { cn } from "@/lib/utils";
import type { KBDocument } from "@/types";

import styles from "./reading-pages.module.css";

/** The most pages drawn at once; a longer document shows the ones around the page being read. */
export const PAGES_SHOWN = 8;

/** How long the pages take to go back into their file. */
export const PAGES_LEAVE_MS = 700;

type Progress = NonNullable<KBDocument["ingestion_progress"]>;

/** How many pages are read of how many, while they are being read and counted. */
export function pagesOf(
  progress: Progress | null | undefined,
): { read: number; of: number } | null {
  if (progress?.stage !== "reading_pages") return null;
  const { completed, total } = progress;
  return completed === null || !total ? null : { read: Math.min(completed, total), of: total };
}

/**
 * The pages of a document an agent is reading: the read ones ticked over, a line
 * going down the one being read. When they are all read they go into the file.
 */
export function ReadingPages({ progress }: { progress: Progress | null | undefined }) {
  const still = useReducedMotion();
  const pages = pagesOf(progress);
  const [last, setLast] = useState(pages);
  if (pages && (last?.read !== pages.read || last.of !== pages.of)) setLast(pages);
  const leaving = pages === null && last !== null;
  useEffect(() => {
    if (!leaving) return;
    const timer = setTimeout(() => setLast(null), still ? 0 : PAGES_LEAVE_MS);
    return () => clearTimeout(timer);
  }, [leaving, still]);
  const shown = pages ?? last;
  if (!shown) return null;
  const count = Math.min(PAGES_SHOWN, shown.of);
  const first = Math.max(0, Math.min(shown.read - Math.floor(count / 2), shown.of - count));
  return (
    <span aria-hidden data-reading-pages className={cn(styles.pages, leaving && styles.leaving)}>
      {Array.from({ length: count }, (_, at) => {
        const page = first + at;
        const state =
          leaving || page < shown.read ? "read" : page === shown.read ? "reading" : undefined;
        return (
          <span
            key={page}
            data-page={state ?? "waiting"}
            className={styles.page}
            style={{ "--at": at } as React.CSSProperties}
          />
        );
      })}
    </span>
  );
}

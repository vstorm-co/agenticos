"use client";

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { glideOrJump } from "@/lib/motion";
import { cn } from "@/lib/utils";

/** One line on the rail: something a person asked, and enough of it to recognise. */
export interface RailEntry {
  id: string;
  /** Who asked, where that is not the reader. */
  author?: string;
  /** The message's raw text. The rail shows the opening of it, flattened. */
  preview: string;
}

/**
 * A message as one line of plain prose.
 *
 * The line is four centimetres wide and a message can be a page, so this is not
 * a rendering of it - it is a label. Markdown is stripped rather than rendered,
 * and code fences go entirely, because the first line of a block says nothing
 * about the message that carried it.
 */
export function previewOf(text: string): string {
  return (
    text
      .replace(/```[\s\S]*?```/g, " ")
      .replace(/`([^`]*)`/g, "$1")
      .replace(/!\[[^\]]*\]\([^)]*\)/g, " ")
      .replace(/\[([^\]]*)\]\(([^)]*)\)/g, "$1")
      .replace(/^\s{0,3}#{1,6}\s+/gm, "")
      .replace(/^\s*[-*+]\s+/gm, "")
      .replace(/^\s*>\s?/gm, "")
      .replace(/\*\*|__|~~/g, "")
      // A single `*` or `_` pair, where it wraps a word rather than standing on
      // its own - punctuation after it is ordinary, which is why the lookahead is
      // not just whitespace.
      .replace(/(^|\s)[*_]([^*_\n]+)[*_](?=[\s.,;:!?)\]]|$)/g, "$1$2")
      .replace(/\s+/g, " ")
      .trim()
  );
}

/** How close the pointer comes, in pixels, before the lines show. */
const NEAR = 96;

/** Below this the rail tells a reader nothing they cannot see by scrolling a screen. */
const MIN_ENTRIES = 3;

function anchorOf(id: string): HTMLElement | null {
  return document.querySelector<HTMLElement>(`[data-message-id="${CSS.escape(id)}"]`);
}

/**
 * What was asked in this conversation, down the edge of it.
 *
 * One thin line per question, with the one being read lit. They stay out of sight
 * until the pointer comes near; on them, they unfold what each one asked, and a
 * click goes there: scrolling back for the question a number answered means
 * passing every answer on the way.
 *
 * The lines find their targets by the `data-message-id` each message carries, so
 * the rail can never disagree with the transcript about what is in it.
 */
export function TurnRail({ entries, className }: { entries: RailEntry[]; className?: string }) {
  const t = useTranslations("chat.rail");
  const [active, setActive] = useState(entries.length - 1);
  const [near, setNear] = useState(false);
  const rail = useRef<HTMLElement>(null);
  const drawn = entries.length >= MIN_ENTRIES;

  // Watched on the page rather than on a strip laid over the edge, which would
  // take the wheel and the scrollbar from the transcript under it.
  useEffect(() => {
    if (!drawn) return;
    const onMove = (event: PointerEvent) => {
      const box = rail.current?.getBoundingClientRect();
      setNear(
        box !== undefined &&
          event.clientX >= box.left - NEAR &&
          event.clientX <= box.right + NEAR &&
          event.clientY >= box.top - NEAR &&
          event.clientY <= box.bottom + NEAR,
      );
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => window.removeEventListener("pointermove", onMove);
  }, [drawn]);

  // The ids, joined - and the only thing the observer below depends on.
  // `entries` is rebuilt on every content delta, so depending on the array tore
  // the observer down and re-queried the DOM once per streamed token.
  const idKey = entries.map((entry) => entry.id).join("\u0000");

  useEffect(() => {
    const ids = idKey ? idKey.split("\u0000") : [];
    if (ids.length < MIN_ENTRIES) return;
    const order = new Map(ids.map((id, index) => [id, index]));
    // An observer rather than a scroll handler, so nothing runs between frames.
    const observer = new IntersectionObserver(
      (records) => {
        for (const record of records) {
          const index = order.get(record.target.getAttribute("data-message-id") as string);
          if (index === undefined) continue;
          if (record.isIntersecting) setActive(index);
          // It left downwards: what is on screen now is the answer before it.
          else if (record.rootBounds && record.boundingClientRect.top >= record.rootBounds.bottom)
            setActive((now) => Math.min(now, Math.max(0, index - 1)));
        }
      },
      { rootMargin: "0px 0px -50% 0px" },
    );
    for (const id of ids) {
      const anchor = anchorOf(id);
      if (anchor) observer.observe(anchor);
    }
    return () => observer.disconnect();
  }, [idKey]);

  if (!drawn) return null;

  return (
    <nav
      ref={rail}
      aria-label={t("label")}
      className={cn(
        "group/rail absolute top-1/2 right-3 z-20 hidden max-h-[60%] -translate-y-1/2 scrollbar-none overflow-y-auto overscroll-contain rounded-2xl border border-transparent py-2 transition-[opacity,background-color,border-color,box-shadow] duration-200 @min-[68rem]/chat:block",
        "focus-within:bg-popover focus-within:border-border hover:bg-popover hover:border-border focus-within:shadow-lg hover:shadow-lg",
        near ? "pointer-events-auto" : "pointer-events-none opacity-0 focus-within:opacity-100",
        className,
      )}
    >
      <ul>
        {entries.map((entry, index) => {
          const said = previewOf(entry.preview) || t("empty");
          const text = entry.author ? `${entry.author}: ${said}` : said;
          const lit = index === active;
          return (
            <li key={entry.id}>
              <button
                type="button"
                onClick={() => {
                  setActive(index);
                  anchorOf(entry.id)?.scrollIntoView({ behavior: glideOrJump(), block: "center" });
                }}
                aria-label={t("jumpTo", { text })}
                aria-current={lit ? "true" : undefined}
                className="group/line focus-visible:bg-muted hover:bg-muted flex h-3 w-full items-center justify-end px-2 transition-[height] duration-200 outline-none group-focus-within/rail:h-8 group-hover/rail:h-8"
              >
                <span
                  aria-hidden
                  className={cn(
                    "max-w-0 truncate text-left text-sm opacity-0 transition-[max-width,opacity,margin] duration-200 group-focus-within/rail:me-3 group-focus-within/rail:max-w-64 group-focus-within/rail:opacity-100 group-hover/rail:me-3 group-hover/rail:max-w-64 group-hover/rail:opacity-100",
                    lit ? "text-foreground font-medium" : "text-muted-foreground",
                  )}
                >
                  {text}
                </span>
                <span
                  className={cn(
                    "block h-0.5 shrink-0 rounded-full transition-[width,background-color] duration-200",
                    lit ? "bg-foreground w-5" : "bg-foreground/25 w-3",
                  )}
                />
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

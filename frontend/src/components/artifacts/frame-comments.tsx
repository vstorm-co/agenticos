"use client";

import { useEffect, useState, type ReactNode, type RefObject } from "react";
import { z } from "zod";

import { useAppDiscussion } from "./app-discussion";
import { CommentAction, type QuotePosition } from "./comment-action";
import { CommentPin } from "./comment-thread";

const coordinate = z.number().min(-100000).max(100000);
const box = z.tuple([
  z.int().nonnegative(),
  z.int().positive(),
  coordinate,
  coordinate,
  coordinate.positive(),
  coordinate.positive(),
]);
export const layout = z.object({ text: z.string().max(1000000), boxes: z.array(box).max(4096) });
export type Layout = z.infer<typeof layout>;
const position = z.object({ x: coordinate, top: coordinate, bottom: coordinate });
type Rect = { left: number; top: number; width: number; height: number };

export function locate({ text, boxes }: Layout, quote: string): Rect[] {
  const part = quote.trim().replace(/\s+/gu, " ");
  const first = text.indexOf(part);
  if (!part || first === -1 || text.lastIndexOf(part) !== first) return [];
  const lines: Rect[] = [];
  for (const [start, end, x, top, width, height] of boxes) {
    if (end <= first || start >= first + part.length || end <= start) continue;
    const left = x + (width * Math.max(first - start, 0)) / (end - start);
    const right = x + (width * Math.min(first + part.length - start, end - start)) / (end - start);
    const prev = lines.at(-1);
    if (
      prev &&
      Math.abs(top - prev.top) < 2 &&
      left >= prev.left &&
      left <= prev.left + prev.width + 16
    ) {
      prev.width = Math.max(prev.width, right - prev.left);
    } else lines.push({ left, top, width: right - left, height });
  }
  return lines;
}

export type FrameDiscussion = {
  version: string;
  open: boolean;
  canPost: boolean;
  active: string | null;
  select: (quote: string) => void;
  compose: (quote: string) => void;
  /** A comment opened from its pin, beside it. */
  thread: (threadId: string, at: { x: number; y: number }, close: () => void) => ReactNode;
};

export function FrameComments({
  frame,
  id,
  review,
}: {
  frame: RefObject<HTMLIFrameElement | null>;
  id: string;
  review: FrameDiscussion;
}) {
  const { discussion } = useAppDiscussion(id, review.version, !review.open);
  const threads =
    discussion && discussion.access !== "hidden"
      ? discussion.comments.filter((c) => !c.parent_id && !c.resolved && c.quote)
      : [];
  const enabled = threads.length > 0;
  const [shown, setShown] = useState<string | null>(null);
  const [page, setPage] = useState<(Layout & { width: number }) | null>(null);
  const [selection, setSelection] = useState<{ quote: string; at: QuotePosition } | null>(null);
  const { canPost, select } = review;
  useEffect(() => {
    const target = frame.current!;
    const start = () => {
      setSelection(null);
      setPage(null);
      target.contentWindow?.postMessage({ type: "agenticos:measure", enabled }, "*");
    };
    function receive(event: MessageEvent<unknown>) {
      const data = event.data;
      if (
        !target.contentWindow ||
        event.source !== target.contentWindow ||
        !data ||
        typeof data !== "object" ||
        !("type" in data)
      )
        return;
      if (data.type === "agenticos:layout" && enabled) {
        const parsed = layout.safeParse(data);
        if (parsed.success) setPage({ ...parsed.data, width: target.clientWidth });
      }
      if (
        canPost &&
        data.type === "agenticos:quote" &&
        "quote" in data &&
        typeof data.quote === "string"
      ) {
        const quote = data.quote.slice(0, 8000).trim();
        if (quote) select(quote);
        const point = position.safeParse(data);
        setSelection(quote && point.success ? { quote, at: point.data } : null);
      }
    }
    window.addEventListener("message", receive);
    target.addEventListener("load", start);
    start();
    return () => {
      target.removeEventListener("load", start);
      window.removeEventListener("message", receive);
      target.contentWindow?.postMessage({ type: "agenticos:measure", enabled: false }, "*");
    };
  }, [frame, enabled, canPost, select]);
  return (
    <>
      {page && (
        <div className="pointer-events-none absolute inset-0 overflow-hidden">
          {threads.map((thread) => {
            const lines = locate(page, thread.quote);
            const first = lines[0];
            if (!first) return null;
            // Keep the avatar out of the text even for a quote midway through a line.
            let left = first.left,
              right = first.left + first.width;
            for (const [, , x, y, w, h] of page.boxes) {
              if (y < first.top + first.height && y + h > first.top) {
                left = Math.min(left, x);
                right = Math.max(right, x + w);
              }
            }
            const before = left >= 40;
            const narrow = !before && right + 40 > page.width;
            const pin = before ? left - 40 : narrow ? 0 : right + 6;
            return (
              <div key={thread.id}>
                {lines.map((rect, i) => (
                  <span
                    key={i}
                    style={rect}
                    className="bg-foreground/10 data-[active=true]:bg-foreground/20 absolute rounded-sm"
                    data-active={shown === thread.id || review.active === thread.id}
                  />
                ))}
                <CommentPin
                  comment={thread}
                  open={shown === thread.id}
                  narrow={narrow}
                  style={{ top: first.top + first.height / 2 - 16, left: pin }}
                  onClick={() => setShown(shown === thread.id ? null : thread.id)}
                />
                {shown === thread.id &&
                  review.thread(
                    thread.id,
                    { x: pin + (narrow ? 16 : 40), y: first.top + first.height / 2 - 16 },
                    () => setShown(null),
                  )}
              </div>
            );
          })}
        </div>
      )}
      {selection && canPost && (
        <CommentAction
          at={selection.at}
          open={() => {
            review.compose(selection.quote);
            setSelection(null);
          }}
        />
      )}
    </>
  );
}

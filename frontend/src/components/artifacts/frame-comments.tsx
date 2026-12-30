"use client";

import { useEffect, useState, type RefObject } from "react";
import { useTranslations } from "next-intl";
import { z } from "zod";

import { EntityAvatar } from "@/components/ui";
import { useAppDiscussion } from "./app-review";
import { CommentAction, type QuotePosition } from "./comment-action";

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
  show: (thread: string) => void;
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
  const t = useTranslations("appWorkspace");
  const { discussion } = useAppDiscussion(id, review.version, !review.open);
  const threads =
    discussion && discussion.access !== "hidden"
      ? discussion.comments.filter((c) => !c.parent_id && !c.resolved && c.quote)
      : [];
  const enabled = threads.length > 0;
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
            const name = thread.author || t("anonymous");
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
            return (
              <div key={thread.id}>
                {lines.map((rect, i) => (
                  <span
                    key={i}
                    style={rect}
                    className="absolute rounded-sm bg-amber-400/25 data-[active=true]:bg-amber-400/45"
                    data-active={review.active === thread.id}
                  />
                ))}
                <button
                  type="button"
                  className="pointer-events-auto absolute grid size-8 place-items-center rounded-full shadow-sm ring-2 ring-amber-400/60 transition-transform hover:scale-105 data-[narrow=true]:w-3 data-[narrow=true]:shadow-none data-[narrow=true]:ring-0"
                  data-narrow={narrow}
                  style={{
                    top: first.top + first.height / 2 - 16,
                    left: before ? left - 40 : narrow ? 0 : right + 6,
                  }}
                  aria-label={[t("comments"), name, thread.quote].join(" · ")}
                  onClick={() => review.show(thread.id)}
                >
                  {narrow ? (
                    <span className="h-5 w-1.5 rounded-full bg-amber-400" />
                  ) : (
                    <EntityAvatar
                      size="sm"
                      seed={thread.author_id ?? thread.id}
                      name={name}
                      imageSrc={
                        thread.author_id ? "/api/users/avatar/" + thread.author_id : undefined
                      }
                      ariaHidden
                    />
                  )}
                </button>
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

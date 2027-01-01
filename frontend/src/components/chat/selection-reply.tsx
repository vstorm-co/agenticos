"use client";

import { CornerUpLeft } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState, type RefObject } from "react";

import { selectedPassage } from "./reply-quote";

interface QuotePosition {
  x: number;
  top: number;
  bottom: number;
}

/**
 * Reply to the passage selected in one message.
 *
 * Comments in Apps already work this way: select text, then the action. The
 * button sits on the selection so a phone can reach it after a native select,
 * and it stays in the tab order for a keyboard.
 */
export function SelectionReply({
  host,
  enabled,
  onReply,
}: {
  host: RefObject<HTMLElement | null>;
  enabled: boolean;
  onReply: (passage: string) => void;
}) {
  const t = useTranslations("chat.reply");
  const [selection, setSelection] = useState<{ at: QuotePosition; passage: string } | null>(null);

  useEffect(() => {
    if (!enabled) return;
    const root = host.current;
    if (!root) return;
    const body = () => root.querySelector("[data-message-text]");
    const clear = () => setSelection(null);
    const update = () => {
      const passage = selectedPassage(body());
      const selected = window.getSelection();
      if (!passage || !selected || selected.rangeCount === 0) {
        clear();
        return;
      }
      const rect = selected.getRangeAt(0).getBoundingClientRect();
      const origin = root.getBoundingClientRect();
      setSelection({
        passage,
        at: {
          x: rect.left + rect.width / 2 - origin.left,
          top: rect.top - origin.top,
          bottom: rect.bottom - origin.top,
        },
      });
    };
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") clear();
      else if (event.shiftKey || event.key === "Shift") update();
    };
    root.addEventListener("pointerup", update);
    root.addEventListener("keyup", key);
    root.addEventListener("scroll", clear, true);
    window.addEventListener("resize", clear);
    document.addEventListener("selectionchange", update);
    return () => {
      root.removeEventListener("pointerup", update);
      root.removeEventListener("keyup", key);
      root.removeEventListener("scroll", clear, true);
      window.removeEventListener("resize", clear);
      document.removeEventListener("selectionchange", update);
    };
  }, [enabled, host]);

  if (!enabled || !selection) return null;
  const above = selection.at.top >= 50;
  return (
    <button
      type="button"
      className="bg-primary text-primary-foreground motion-safe:animate-in motion-safe:fade-in absolute z-20 flex h-9 -translate-x-1/2 items-center gap-1.5 rounded-full px-3 text-xs shadow-md max-md:h-11"
      style={{
        left: "clamp(4rem, " + selection.at.x + "px, calc(100% - 4rem))",
        top:
          "clamp(4px, " +
          (above ? selection.at.top - 44 : selection.at.bottom + 6) +
          "px, calc(100% - 48px))",
      }}
      onPointerDown={(event) => event.preventDefault()}
      aria-label={t("replyToSelection")}
      onClick={() => {
        onReply(selection.passage);
        setSelection(null);
        window.getSelection()?.removeAllRanges();
      }}
    >
      <CornerUpLeft className="size-3.5" aria-hidden />
      {t("reply")}
    </button>
  );
}

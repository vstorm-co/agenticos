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

const BUTTON_ABOVE = 44;
const BUTTON_BELOW = 6;
const VIEW_PAD = 4;
const BUTTON_RESERVE = 48;

/** The pane the transcript scrolls in, or the window when the message is not in one. */
function viewBox(root: HTMLElement): DOMRect {
  const scroller = root.closest<HTMLElement>("[data-chat-scroller], [data-thread-scroller]");
  if (scroller) {
    const box = scroller.getBoundingClientRect();
    // jsdom reports an unmeasured box as zeros; a real pane has a height.
    if (box.bottom > box.top) return box;
  }
  return new DOMRect(0, 0, window.innerWidth, window.innerHeight);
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
    const blocks = root.querySelectorAll<HTMLElement>("[data-message-text]");
    for (const block of blocks) {
      block.tabIndex = 0;
      block.setAttribute(
        "aria-keyshortcuts",
        // i18n-exempt: key names defined by ARIA, read by assistive technology
        "ArrowLeft ArrowRight ArrowUp ArrowDown Shift+ArrowLeft Shift+ArrowRight Shift+ArrowUp Shift+ArrowDown Enter",
      );
    }
    const clear = () => setSelection(null);
    const update = () => {
      const passage = selectedPassage(root);
      const selected = window.getSelection();
      if (!passage || !selected || selected.rangeCount === 0) {
        clear();
        return;
      }
      const rect = selected.getRangeAt(0).getBoundingClientRect();
      const origin = root.getBoundingClientRect();
      const view = viewBox(root);
      // A long selection can start above the pane. Place Reply on the part
      // still on screen, not on the full range, which may sit off the top.
      const visibleTop = Math.max(rect.top, view.top);
      const visibleBottom = Math.min(rect.bottom, view.bottom);
      if (visibleBottom <= visibleTop) {
        clear();
        return;
      }
      const visibleLeft = Math.max(rect.left, view.left);
      const visibleRight = Math.min(rect.right, view.right);
      setSelection({
        passage,
        at: {
          x: (visibleLeft + visibleRight) / 2 - origin.left,
          top: visibleTop - origin.top,
          bottom: visibleBottom - origin.top,
        },
      });
    };
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        window.getSelection()?.removeAllRanges();
        clear();
        return;
      }
      const block = event.target;
      if (!(block instanceof HTMLElement) || !block.matches("[data-message-text]")) return;
      if (event.key === "Enter") {
        const passage = selectedPassage(block);
        if (passage) {
          event.preventDefault();
          onReply(passage);
          window.getSelection()?.removeAllRanges();
          clear();
        }
        return;
      }
      const vertical = event.key === "ArrowUp" || event.key === "ArrowDown";
      if (
        event.altKey ||
        event.ctrlKey ||
        event.metaKey ||
        (!vertical && event.key !== "ArrowLeft" && event.key !== "ArrowRight")
      )
        return;
      const selected = window.getSelection();
      if (!selected) return;
      event.preventDefault();
      const forward = event.key === "ArrowRight" || event.key === "ArrowDown";
      if (!block.contains(selected.anchorNode) || !block.contains(selected.focusNode)) {
        const range = document.createRange();
        range.selectNodeContents(block);
        range.collapse(forward);
        selected.removeAllRanges();
        selected.addRange(range);
      }
      const { anchorNode, anchorOffset, focusNode, focusOffset } = selected;
      selected.modify(
        event.shiftKey ? "extend" : "move",
        vertical ? (forward ? "forward" : "backward") : forward ? "right" : "left",
        vertical ? "line" : "character",
      );
      if (!block.contains(selected.focusNode) && anchorNode && focusNode) {
        selected.setBaseAndExtent(anchorNode, anchorOffset, focusNode, focusOffset);
      }
      update();
    };
    root.addEventListener("pointerup", update);
    root.addEventListener("keydown", key);
    root.addEventListener("scroll", clear, true);
    window.addEventListener("resize", clear);
    document.addEventListener("selectionchange", update);
    return () => {
      for (const block of blocks) {
        block.removeAttribute("tabindex");
        block.removeAttribute("aria-keyshortcuts");
      }
      root.removeEventListener("pointerup", update);
      root.removeEventListener("keydown", key);
      root.removeEventListener("scroll", clear, true);
      window.removeEventListener("resize", clear);
      document.removeEventListener("selectionchange", update);
    };
  }, [enabled, host, onReply]);

  if (!enabled || !selection) return null;
  const root = host.current;
  const origin = root?.getBoundingClientRect();
  const view = root ? viewBox(root) : null;
  const above = selection.at.top >= 50;
  let top = above ? selection.at.top - BUTTON_ABOVE : selection.at.bottom + BUTTON_BELOW;
  if (origin && view) {
    const minTop = view.top - origin.top + VIEW_PAD;
    const maxTop = view.bottom - origin.top - BUTTON_RESERVE;
    top = Math.min(Math.max(top, minTop), Math.max(minTop, maxTop));
  }
  return (
    <button
      type="button"
      className="bg-primary text-primary-foreground motion-safe:animate-in motion-safe:fade-in absolute z-20 flex h-9 -translate-x-1/2 items-center gap-1.5 rounded-full px-3 text-xs shadow-md max-md:h-11"
      style={{
        left: "clamp(4rem, " + selection.at.x + "px, calc(100% - 4rem))",
        top: top + "px",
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

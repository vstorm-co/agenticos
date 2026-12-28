"use client";
import { MessageSquarePlus } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState, type RefObject } from "react";
import { Button } from "@/components/ui";

export interface QuotePosition {
  x: number;
  top: number;
  bottom: number;
}

export function CommentAction({ at, open }: { at: QuotePosition; open: () => void }) {
  const t = useTranslations("appWorkspace");
  const above = at.top >= 50;
  return (
    <Button
      type="button"
      size="sm"
      className="motion-safe:animate-in motion-safe:fade-in absolute z-10 h-9 -translate-x-1/2 rounded-full px-3 shadow-md max-md:h-11"
      style={{
        left: "clamp(6rem, " + at.x + "px, 100% - 6rem)",
        top: "clamp(4px, " + (above ? at.top - 49 : at.bottom + 6) + "px, 100% - 48px)",
      }}
      onPointerDown={(event) => event.preventDefault()}
      onClick={open}
    >
      <MessageSquarePlus className="size-4" />
      {t("comment")}
    </Button>
  );
}

/** Anchor the shortcut in the workspace so it cannot cover the surrounding console. */
export function EditorCommentAction({
  host,
  open,
}: {
  host: RefObject<HTMLDivElement | null>;
  open: (quote: string) => void;
}) {
  const [selection, setSelection] = useState<{ at: QuotePosition; quote: string } | null>(null);
  useEffect(() => {
    const root = host.current!;
    const clear = () => setSelection(null);
    const update = () => {
      const field = document.activeElement;
      const selected = window.getSelection();
      if (
        field instanceof HTMLTextAreaElement &&
        root.contains(field) &&
        field.selectionStart !== field.selectionEnd
      ) {
        const rect = field.getBoundingClientRect();
        const origin = root.getBoundingClientRect();
        setSelection({
          quote: field.value.slice(
            field.selectionStart,
            Math.min(field.selectionEnd, field.selectionStart + 8000),
          ),
          at: {
            x: rect.left + rect.width / 2 - origin.left,
            top: rect.top - origin.top,
            bottom: Math.min(rect.bottom, rect.top + 44) - origin.top,
          },
        });
      } else if (
        selected &&
        !selected.isCollapsed &&
        root.contains(selected.anchorNode) &&
        root.contains(selected.focusNode) &&
        selected.toString().trim()
      ) {
        const rect = selected.getRangeAt(0).getBoundingClientRect();
        const origin = root.getBoundingClientRect();
        setSelection({
          quote: selected.toString().slice(0, 8000),
          at: {
            x: rect.left + rect.width / 2 - origin.left,
            top: rect.top - origin.top,
            bottom: rect.bottom - origin.top,
          },
        });
      } else clear();
    };
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") clear();
      else if (event.shiftKey || event.key === "Shift") update();
    };
    root.addEventListener("pointerup", update);
    root.addEventListener("keyup", key);
    root.addEventListener("select", update, true);
    root.addEventListener("scroll", clear, true);
    window.addEventListener("resize", clear);
    document.addEventListener("selectionchange", update);
    return () => {
      root.removeEventListener("pointerup", update);
      root.removeEventListener("keyup", key);
      root.removeEventListener("select", update, true);
      root.removeEventListener("scroll", clear, true);
      window.removeEventListener("resize", clear);
      document.removeEventListener("selectionchange", update);
    };
  }, [host]);
  return (
    selection && (
      <CommentAction
        at={selection.at}
        open={() => {
          open(selection.quote);
          setSelection(null);
        }}
      />
    )
  );
}

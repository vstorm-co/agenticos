"use client";

import { useTranslations } from "next-intl";

import { outgoingText } from "@/lib/approval-view";
import { cn } from "@/lib/utils";
import type { ToolApproval } from "@/types/runs";

/** The words a waiting call would send to somebody, or null when it sends none or hides them. */
export function quoteOf(approval: ToolApproval): string | null {
  return approval.content_hidden ? null : outgoingText(approval.tool_args);
}

/** A message read at a glance; pressing it opens the whole request it belongs to. */
export function RequestQuote({
  text,
  onOpen,
  className,
}: {
  text: string;
  onOpen: () => void;
  className?: string;
}) {
  const t = useTranslations("pages.runs");
  return (
    <button
      type="button"
      aria-expanded={false}
      title={t("readWhole")}
      onClick={onOpen}
      className={cn(
        "text-muted-foreground hover:text-foreground focus-visible:ring-ring touch-hit block max-w-3xl rounded-sm text-start text-sm outline-none focus-visible:ring-2",
        className,
      )}
    >
      <bdi dir="auto" className="line-clamp-2 [unicode-bidi:plaintext]">
        {text.replace(/\s+/g, " ").trim()}
      </bdi>
    </button>
  );
}

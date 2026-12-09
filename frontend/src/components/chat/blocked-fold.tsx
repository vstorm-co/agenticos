"use client";

import { useState, type ReactNode } from "react";
import { EyeOff } from "lucide-react";
import { useTranslations } from "next-intl";

import { useBlockedIds } from "@/hooks/use-moderation";

/**
 * A blocked member's message, folded to one line until the reader asks to see it.
 *
 * Blocking hides what somebody writes from the person who blocked them, at once and
 * without reloading the chat: the block list is a query, invalidated by the report
 * that made the block, so every turn of theirs folds the moment it lands.
 */
export function BlockedFold({ authorId, children }: { authorId: string; children: ReactNode }) {
  const t = useTranslations("chat.moderation");
  const blocked = useBlockedIds();
  const [shown, setShown] = useState(false);
  if (shown || !blocked.has(authorId)) return children;
  return (
    <div className="text-muted-foreground flex items-center gap-2 py-2 text-sm">
      <EyeOff className="size-4 shrink-0" aria-hidden />
      <span>{t("hiddenBlocked")}</span>
      <button
        type="button"
        onClick={() => setShown(true)}
        className="text-foreground underline-offset-4 hover:underline"
      >
        {t("showAnyway")}
      </button>
    </div>
  );
}

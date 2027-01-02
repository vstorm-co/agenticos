"use client";

import { useTranslations } from "next-intl";

/**
 * Says an answer is not coming: the process writing it died, and the stale-run
 * sweep closed its run.
 *
 * Only that. A connection that dropped, or a chat left while its agent worked, is
 * not the reader's to fix: the socket reopens, the turn is followed again and the
 * saved answer read, all without a word (`useTurnRecovery`).
 */
export function InterruptedNotice({
  lost = false,
  onAskAgain,
}: {
  lost?: boolean;
  /** Ask the unanswered question again. */
  onAskAgain?: () => void;
}) {
  const t = useTranslations("chat");
  if (!lost) return null;
  return (
    <div className="text-muted-foreground mb-2 flex items-center gap-2 px-1 text-xs" role="status">
      <span>{t("turnLost")}</span>
      {onAskAgain && (
        <button
          type="button"
          onClick={onAskAgain}
          className="text-foreground underline underline-offset-2"
        >
          {t("turnLostAskAgain")}
        </button>
      )}
    </div>
  );
}

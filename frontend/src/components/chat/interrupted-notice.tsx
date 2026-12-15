"use client";

import { useState } from "react";
import { Unplug } from "lucide-react";
import { useTranslations } from "next-intl";

interface InterruptedNoticeProps {
  /** True while a turn whose socket went away is unresolved. */
  interrupted: boolean;
  /**
   * True once the reader has asked something else instead of waiting.
   *
   * An earlier answer can land in the transcript after the later question.
   */
  detached?: boolean;
  /**
   * True when the reader left this conversation while its agent was answering,
   * and has come back before the answer landed.
   */
  left?: boolean;
  /**
   * True when the turn ended and wrote no answer: the process running it died,
   * and the stale-run sweep closed it. Nothing is coming, so the notice stops
   * saying something is and offers to ask again.
   */
  lost?: boolean;
  /** Recover the live stream and look for the persisted reply. */
  onRecheck?: () => Promise<boolean | undefined>;
  /** Ask the unanswered question again. */
  onAskAgain?: () => void;
}

/**
 * Says the connection went away while the agent was answering.
 *
 * Every frame that ends a turn arrives on the socket, so a socket that dropped
 * mid-answer ends nothing on screen: the composer spun until somebody reloaded
 * the page, and there was no reading of that screen except "it has broken".
 *
 * The turn can finish after the connection drops. Checking the transcript
 * recovers the saved reply when one exists.
 *
 * The re-read is a button rather than a poll because the turn finishes when it
 * finishes. A reader who has waited long enough presses it; one who would rather
 * ask something else types instead, which also clears this.
 */
export function InterruptedNotice({
  interrupted,
  detached = false,
  left = false,
  lost = false,
  onRecheck,
  onAskAgain,
}: InterruptedNoticeProps) {
  const t = useTranslations("chat");
  if (lost) {
    return (
      <div className="text-warning-ink mb-2 flex items-center gap-2 px-1 text-xs" role="status">
        <Unplug className="h-3 w-3" aria-hidden />
        <span>{t("turnLost")}</span>
        {onAskAgain && (
          <button type="button" onClick={onAskAgain} className="underline underline-offset-2">
            {t("turnLostAskAgain")}
          </button>
        )}
      </div>
    );
  }
  if (!interrupted && !detached && !left) return null;

  return (
    <div
      className="text-warning-ink mb-2 flex items-center gap-2 px-1 text-xs"
      role="status"
      aria-live="polite"
    >
      <Unplug className="h-3 w-3" aria-hidden />
      <span>
        {interrupted
          ? t("turnInterrupted")
          : detached
            ? t("turnStillArriving")
            : t("turnLeftRunning")}
      </span>
      {onRecheck && <Recheck check={onRecheck} />}
    </div>
  );
}

function Recheck({ check }: { check: () => Promise<boolean | undefined> }) {
  const t = useTranslations("chat");
  const [status, setStatus] = useState<"idle" | "checking" | "checked" | "failed">("idle");
  return (
    <>
      {status === "checked" && <span>{t("turnChecked")}</span>}
      {status === "failed" && <span>{t("turnCheckFailed")}</span>}
      <button
        type="button"
        disabled={status === "checking"}
        onClick={async () => {
          setStatus("checking");
          const result = await check();
          setStatus(result === undefined ? "idle" : result ? "checked" : "failed");
        }}
        className="underline underline-offset-2"
      >
        {status === "checking" ? t("loading") : t("turnInterruptedRecheck")}
      </button>
    </>
  );
}

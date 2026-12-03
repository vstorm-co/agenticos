"use client";

import { Check } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { GlyphIcon } from "@/components/icons/glyph";
import { AvatarFace } from "@/components/ui/avatar-face";
import { StatusRing } from "@/components/ui/status-ring";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { AUTH_PANEL_GLYPHS } from "@/lib/auth-glyphs.generated";
import { cn } from "@/lib/utils";

import styles from "./auth-panel.module.css";

/**
 * How long each beat of the scene holds, in milliseconds: the question is
 * typed, sent, checked in Stripe, answered, the refund asks for approval, and
 * somebody approves it. After the last beat it starts again.
 */
export const BEATS = [2600, 1300, 900, 2400, 1700, 2800] as const;
/** The beat a still picture shows: everything has happened. */
const LAST = BEATS.length - 1;

const TYPED = 0;
const SENT = 1;
const CHECKED = 2;
const ANSWERED = 3;
const ASKED = 4;
const APPROVED = 5;

/** A floating surface in the panel: the card colour, a hairline and a soft lift. */
const SURFACE = "bg-card text-foreground shadow-float ring-foreground/5 absolute ring-1";

const APPEAR = {
  initial: { opacity: 0, y: 8 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0 },
  transition: { duration: 0.4, ease: [0.22, 1, 0.36, 1] },
} as const;

/** Steps through `BEATS` and around again; held on the last beat when `still`. */
function useBeat(still: boolean): number {
  const [beat, setBeat] = useState(0);
  useEffect(() => {
    if (still) return;
    const timer = window.setTimeout(
      () => setBeat((current) => (current + 1) % BEATS.length),
      BEATS[beat],
    );
    return () => window.clearTimeout(timer);
  }, [beat, still]);
  return still ? LAST : beat;
}

/** Types `text` out over `ms`, with a caret while it goes. */
function Typing({ text, ms }: { text: string; ms: number }) {
  const [count, setCount] = useState(0);
  useEffect(() => {
    const started = performance.now();
    let frame = 0;
    const tick = (now: number) => {
      const next = Math.min(text.length, Math.ceil(((now - started) / ms) * text.length));
      setCount(next);
      if (next < text.length) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [text, ms]);
  return (
    <>
      {text.slice(0, count)}
      <span className="bg-foreground ml-px inline-block h-[1.05em] w-[1.5px] translate-y-[0.15em] animate-pulse" />
    </>
  );
}

function Spinner() {
  return (
    <span className="border-foreground/15 border-t-foreground size-3.5 shrink-0 animate-spin rounded-full border-2" />
  );
}

/**
 * The panel beside the sign-in form: a piece of the product at work, played
 * as a short loop in the landing page's manner. A customer asks in Slack, the
 * agent checks Stripe and answers, and the refund it wants waits for a person
 * to approve it - working in the team's tools, governed, in one scene - over
 * the house dusk pastels. Somebody who asked for less motion sees the last
 * frame, still. The service marks come from the small auth glyph table, never
 * the full brand table, which would put every mark on the sign-in page's
 * critical path (#955).
 *
 * Decoration: hidden from assistive technology, and below `lg` not drawn - the
 * form beside it is the page's one task.
 */
export function AuthPanel() {
  const t = useTranslations("pages.auth");
  const art = useTranslations("pages.auth.panelArt");
  const reduced = useReducedMotion();
  const beat = useBeat(reduced);
  const sent = beat >= SENT;

  return (
    <aside aria-hidden className="hidden p-3 lg:block">
      <div
        data-beat={beat}
        className={cn(
          styles.panel,
          "relative flex h-full flex-col items-center justify-center overflow-hidden rounded-3xl",
        )}
      >
        <div className={cn(styles.blob, styles.lavender, "-top-32 -left-24 size-[30rem]")} />
        <div className={cn(styles.blob, styles.orchid, "top-1/3 -right-16 size-[24rem]")} />
        <div className={cn(styles.blob, styles.mint, "-right-32 -bottom-40 size-[30rem]")} />
        <div className={cn(styles.blob, styles.blue, "-bottom-24 left-1/4 size-[22rem]")} />
        <div className="bg-dots absolute inset-0" />

        <div className="relative flex flex-1 items-center justify-center">
          <div
            className="relative shrink-0 scale-[0.85] xl:scale-100 2xl:scale-110"
            style={{ width: 460, height: 430 }}
          >
            <div
              className={cn(SURFACE, "flex flex-col rounded-2xl")}
              style={{ left: 0, top: 0, width: 384, height: 356 }}
            >
              <div className="border-border/60 flex items-center gap-3 border-b px-4 py-3">
                <StatusRing tone="live" label="">
                  <AvatarFace seed="support" thinking={beat === SENT} className="size-8" />
                </StatusRing>
                <div className="min-w-0 flex-1">
                  <p className="text-sm leading-5 font-medium">{art("agentName")}</p>
                  <p className="text-muted-foreground flex items-center gap-1 text-xs">
                    <GlyphIcon glyph={AUTH_PANEL_GLYPHS.slack} className="size-3" />
                    {/* i18n-exempt: a Slack channel name, the same in every language */}
                    #support
                  </p>
                </div>
              </div>

              <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-hidden px-4 pt-4 text-[13px] leading-[19px]">
                <AnimatePresence initial={false}>
                  {sent && (
                    <motion.p
                      key="question"
                      {...APPEAR}
                      className="bg-muted ml-auto max-w-[80%] rounded-2xl rounded-br-md px-3 py-2"
                    >
                      {art("question")}
                    </motion.p>
                  )}
                  {sent && (
                    <motion.p
                      key="step"
                      {...APPEAR}
                      transition={{ ...APPEAR.transition, delay: 0.25 }}
                      className="text-muted-foreground flex items-center gap-2 text-xs"
                    >
                      <span className="bg-muted flex size-5 items-center justify-center rounded-md">
                        <GlyphIcon glyph={AUTH_PANEL_GLYPHS.stripe} className="size-3" />
                      </span>
                      {art("step")}
                      {beat >= CHECKED ? (
                        <Check data-step="done" className="text-success size-3.5" />
                      ) : (
                        <Spinner />
                      )}
                    </motion.p>
                  )}
                  {beat >= ANSWERED && (
                    <motion.p key="reply" {...APPEAR} className="max-w-[90%]">
                      {beat === ANSWERED ? (
                        <Typing text={art("reply")} ms={BEATS[ANSWERED] - 600} />
                      ) : (
                        art("reply")
                      )}
                    </motion.p>
                  )}
                </AnimatePresence>
              </div>

              <div className="border-border/60 m-3 mt-2 rounded-xl border px-3 py-2.5 text-[13px] leading-5">
                {beat === TYPED ? (
                  <Typing text={art("question")} ms={BEATS[TYPED] - 500} />
                ) : (
                  <span className="text-muted-foreground">{art("composer")}</span>
                )}
              </div>
            </div>

            <AnimatePresence>
              {beat >= ASKED && (
                <motion.div
                  key="approval"
                  initial={{ opacity: 0, y: 16, scale: 0.98 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.5, ease: [0.22, 1, 0.36, 1] }}
                  className={cn(SURFACE, "rounded-2xl p-4")}
                  style={{ left: 176, top: 300, width: 284 }}
                >
                  <p className="text-muted-foreground flex items-center gap-1.5 text-xs">
                    <span
                      className={cn(
                        "size-1.5 rounded-full transition-colors",
                        beat >= APPROVED ? "bg-success" : "bg-warning",
                      )}
                    />
                    {art("approvalAsk")}
                  </p>
                  <p className="mt-1 text-sm font-medium">{art("approvalAction")}</p>
                  <div className="mt-3 flex h-8 gap-2">
                    {beat >= APPROVED ? (
                      <motion.span
                        key="approved"
                        {...APPEAR}
                        data-approved
                        className="bg-success/10 text-success flex flex-1 items-center justify-center gap-1.5 rounded-lg text-xs font-medium"
                      >
                        <Check className="size-3.5" />
                        {art("approved")}
                      </motion.span>
                    ) : (
                      <>
                        <span className="bg-foreground text-background flex flex-1 items-center justify-center rounded-lg text-xs font-medium">
                          {art("approve")}
                        </span>
                        <span className="bg-muted flex flex-1 items-center justify-center rounded-lg text-xs font-medium">
                          {art("deny")}
                        </span>
                      </>
                    )}
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </div>

        <div className="relative flex flex-col items-center gap-1.5 px-8 pb-12 text-center">
          <p className="text-foreground text-base font-medium">{t("panelTitle")}</p>
          <p className="text-muted-foreground max-w-md text-sm">
            {t.rich("tagline", { b: (chunks) => chunks })}
          </p>
        </div>
      </div>
    </aside>
  );
}

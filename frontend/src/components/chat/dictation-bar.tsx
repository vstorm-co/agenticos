"use client";

import { Spinner } from "@/components/ui/spinner";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Check, Mic, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import {
  PILL_SPRING,
  VOICE_SURFACE_BUTTON,
  VOICE_SURFACE_DONE,
} from "@/components/voice/floating-pill";
import type { DictationActions, DictationState } from "@/hooks/use-dictation";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { cn } from "@/lib/utils";

/** How many bars the waveform holds; the newest enters on the right. */
const BARS = 64;
/** How often the waveform takes a reading, matching the hook's level rate. */
const WAVE_EVERY_MS = 70;
/** Steps in the reduced-motion level indicator. */
const STEPS = 5;
const STEP_HEIGHTS = ["h-[5px]", "h-2", "h-[11px]", "h-3.5", "h-4"];

/** Seconds as `m:ss`, the way a recorder shows them. */
export function clock(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

const ICON_BUTTON = "h-9 w-9 shrink-0 touch-hit";

/** The level over the last few seconds, scrolling left, faded at its old end. */
function Waveform({
  level,
  flat,
  bars = BARS,
  className,
}: {
  level: number;
  flat: boolean;
  /** How many readings it holds; the pill's is short. */
  bars?: number;
  /** The row's size and the bars' ink, where the default does not fit. */
  className?: string;
}) {
  const [history, setHistory] = useState<number[]>(() => Array<number>(bars).fill(0));
  const levelRef = useRef(level);
  useEffect(() => {
    levelRef.current = level;
  });
  useEffect(() => {
    if (flat) return;
    const timer = setInterval(
      () => setHistory((previous) => [...previous.slice(1), levelRef.current]),
      WAVE_EVERY_MS,
    );
    return () => clearInterval(timer);
  }, [flat]);

  return (
    <div
      aria-hidden="true"
      data-testid="waveform"
      className={cn(
        "flex h-8 min-w-0 flex-1 items-center justify-end gap-0.5 overflow-hidden [mask-image:linear-gradient(90deg,transparent,#000_18%)]",
        className,
      )}
    >
      {history.map((value, index) => (
        <i
          key={index}
          // Eased between readings, so the wave flows rather than steps.
          className={cn(
            "block h-6 w-[3px] flex-none rounded-sm bg-current transition-transform duration-100 ease-out",
            flat ? "opacity-35" : "opacity-80",
          )}
          style={{ transform: `scaleY(${Math.max(0.12, Math.min(1, value))})` }}
        />
      ))}
    </div>
  );
}

/** Five steps lit by level: the meter when nothing may move. */
function LevelSteps({ level }: { level: number }) {
  const on = Math.round(Math.min(1, level) * STEPS);
  return (
    <span
      aria-hidden="true"
      data-testid="level-steps"
      className="flex h-4 flex-1 items-end justify-end gap-[3px]"
    >
      {STEP_HEIGHTS.map((height, index) => (
        <i
          key={height}
          data-on={index < on}
          className={cn(
            "block w-1 rounded-[1px]",
            height,
            index < on ? "bg-current" : "bg-current opacity-25",
          )}
        />
      ))}
    </span>
  );
}

/**
 * The composer's control row while dictating: Cancel, the level, the clock and
 * Stop - and nothing else. Every hint and error goes in the strip under the box.
 *
 * While transcribing it says so, with how much audio is on its way, and keeps
 * Cancel: the request can still be abandoned. While a recording takes longer
 * than a second to upload it says how much of it has gone up instead; the
 * pulse, which says "no telling how long", is for the wait after that.
 */
export function DictationBar({
  state,
  actions,
}: {
  state: DictationState;
  actions: DictationActions;
}) {
  const t = useTranslations("chat.dictation");
  const reduced = useReducedMotion();
  // Read here, not by the page: only the bar redraws as the voice moves.
  const level = useSyncExternalStore(state.meter.subscribe, state.meter.read, () => 0);
  const stopRef = useRef<HTMLButtonElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const live = state.phase === "recording";
  const transcribing = state.phase === "transcribing";

  // Where Enter and Space should land the moment there is something to stop.
  useEffect(() => {
    if (live) stopRef.current?.focus();
  }, [live]);

  // Stop is gone once it has been pressed, and focus went with it to <body>,
  // where Escape never reaches the form that cancels. Cancel is the first child
  // in both layouts, so it stays mounted: focus lands there instead.
  useEffect(() => {
    if (transcribing && document.activeElement === document.body) cancelRef.current!.focus();
  }, [transcribing]);

  if (transcribing) {
    return (
      <div className="flex items-center gap-2 pt-0.5 pb-1" aria-busy="true">
        <Button
          ref={cancelRef}
          type="button"
          variant="ghost"
          size="icon"
          onClick={actions.cancel}
          className={ICON_BUTTON}
          aria-label={t("cancelTranscription")}
          title={t("cancelTitle")}
        >
          <X className="text-muted-foreground h-4 w-4" />
        </Button>
        <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-2 gap-y-0.5 text-sm">
          {state.upload === null ? (
            <span className="font-medium motion-safe:animate-pulse">{t("transcribing")}</span>
          ) : (
            <span data-testid="dictation-upload" className="font-medium tabular-nums">
              {t("uploading", { percent: state.upload })}
            </span>
          )}
          <span className="text-muted-foreground font-mono text-xs">
            {t("ofAudio", { duration: clock(state.elapsed) })}
          </span>
        </div>
        <Button
          type="button"
          size="icon"
          disabled
          className={ICON_BUTTON}
          aria-label={t("transcribing")}
        >
          <Spinner className="h-4 w-4 motion-safe:animate-spin" />
        </Button>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-2 pt-0.5 pb-1">
      <Button
        ref={cancelRef}
        type="button"
        variant="ghost"
        size="icon"
        onClick={actions.cancel}
        className={ICON_BUTTON}
        aria-label={t("cancel")}
        title={t("cancelTitle")}
      >
        <X className="text-muted-foreground h-4 w-4" />
      </Button>
      {reduced ? <LevelSteps level={level} /> : <Waveform level={level} flat={!live} />}
      {/* Not live: a clock announced every second is noise. The status region
          in the composer says what matters, once. */}
      <span
        role="timer"
        aria-label={t("timerLabel")}
        className={cn(
          "inline-flex min-w-[46px] items-center gap-2 font-mono text-sm leading-none tabular-nums",
          live ? "text-foreground" : "text-muted-foreground",
        )}
      >
        {live && (
          <span
            aria-hidden="true"
            className="bg-destructive h-[7px] w-[7px] rounded-full motion-safe:animate-[pulse_1.6s_ease-in-out_infinite]"
          />
        )}
        {clock(state.elapsed)}
      </span>
      <Button
        ref={stopRef}
        type="button"
        size="icon"
        onClick={actions.stop}
        disabled={!live}
        className={ICON_BUTTON}
        aria-label={t("stop")}
        title={t("stopTitle")}
      >
        <Check className="h-4 w-4" />
      </Button>
    </div>
  );
}

const PILL =
  "bg-foreground text-background flex items-center gap-2 overflow-hidden rounded-full py-1.5 pr-1.5 pl-1.5 shadow-lg";
/** What changes inside a pill crosses over while the pill eases to its new width. */
const SWAP = {
  initial: { opacity: 0, filter: "blur(4px)" },
  animate: { opacity: 1, filter: "blur(0px)" },
  exit: { opacity: 0, filter: "blur(4px)" },
} as const;
const DICTATION_INLINE =
  "text-foreground flex min-h-10 w-full min-w-0 flex-wrap items-center gap-x-2 gap-y-1 py-1";

const PILL_BUTTON =
  "h-9 w-9 shrink-0 rounded-full touch-hit text-background hover:bg-background/15 hover:text-background";
const PILL_DONE =
  "h-9 w-9 shrink-0 rounded-full touch-hit bg-background text-foreground hover:bg-background/90";

function LiveMic({ level, reduced }: { level: number; reduced: boolean }) {
  return (
    <span
      aria-hidden
      className="bg-destructive/10 text-destructive mx-1 grid size-8 shrink-0 place-items-center rounded-full transition-shadow duration-100 motion-reduce:transition-none md:hidden"
      style={{
        // i18n-exempt: CSS halo radius driven by the microphone level.
        boxShadow: `0 0 0 ${reduced ? 0 : 2 + Math.min(1, level) * 6}px color-mix(in srgb,currentColor 16%,transparent)`,
      }}
    >
      <Mic className="size-4" />
    </span>
  );
}

/** A red dot and the elapsed recording time. */
function Recording({ seconds, live }: { seconds: number; live: boolean }) {
  const t = useTranslations("chat.dictation");
  return (
    <span
      role="timer"
      aria-label={t("timerLabel")}
      className="inline-flex items-center gap-2 font-mono text-sm leading-none tabular-nums"
    >
      {live && (
        <span
          aria-hidden="true"
          className="bg-destructive h-[7px] w-[7px] rounded-full motion-safe:animate-[pulse_1.6s_ease-in-out_infinite]"
        />
      )}
      {clock(seconds)}
    </span>
  );
}

/**
 * Dictation controls show elapsed time and audio level while recording, then
 * upload and transcription progress. The transcript lands in the editor.
 */
export function DictationPill({
  state,
  actions,
  subtle = false,
}: {
  state: DictationState;
  actions: DictationActions;
  subtle?: boolean;
}) {
  const t = useTranslations("chat.dictation");
  const reduced = useReducedMotion();
  const level = useSyncExternalStore(state.meter.subscribe, state.meter.read, () => 0);
  const stopRef = useRef<HTMLButtonElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const live = state.phase === "recording";
  const transcribing = state.phase === "transcribing";
  const swap = reduced ? { duration: 0 } : { duration: 0.18 };
  useEffect(() => {
    if (live) stopRef.current?.focus();
  }, [live]);
  // Done leaves with its half of the pill, which still holds focus while it
  // fades out: Cancel takes it, so Escape keeps reaching the pill.
  useEffect(() => {
    const away = document.activeElement;
    if (transcribing && (away === document.body || away === stopRef.current)) {
      cancelRef.current!.focus();
    }
  }, [transcribing]);

  return (
    <motion.div
      layout={!reduced}
      transition={reduced ? { duration: 0 } : { layout: PILL_SPRING }}
      role="group"
      aria-label={t("pill")}
      aria-busy={transcribing || undefined}
      className={subtle ? DICTATION_INLINE : PILL}
      // The pill sits outside the composer's form, so Escape is handled here too.
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        actions.cancel();
      }}
    >
      <Button
        ref={cancelRef}
        type="button"
        variant="ghost"
        size="icon"
        onClick={actions.cancel}
        className={subtle ? VOICE_SURFACE_BUTTON : PILL_BUTTON}
        aria-label={transcribing ? t("cancelTranscription") : t("cancel")}
        title={t("cancelTitle")}
      >
        <X className="h-4 w-4" />
      </Button>
      <AnimatePresence mode="popLayout" initial={false}>
        {transcribing ? (
          <motion.span
            key="transcribing"
            {...SWAP}
            transition={swap}
            className="flex min-w-0 items-center gap-2 pr-3 text-sm"
          >
            <Spinner
              className="h-3.5 w-3.5 shrink-0 opacity-70 motion-safe:animate-spin"
              aria-hidden
            />
            {state.upload === null ? (
              <span className="font-medium">{t("transcribing")}</span>
            ) : (
              <span data-testid="dictation-upload" className="font-medium tabular-nums">
                {t("uploading", { percent: state.upload })}
              </span>
            )}
            <span className="hidden text-xs tabular-nums opacity-60 sm:inline">
              {t("ofAudio", { duration: clock(state.elapsed) })}
            </span>
          </motion.span>
        ) : (
          <motion.span
            key="recording"
            {...SWAP}
            transition={swap}
            className={cn("flex items-center gap-2", subtle && "min-w-0 flex-1")}
          >
            {subtle && live && <LiveMic level={level} reduced={reduced} />}
            <Recording seconds={state.elapsed} live={live} />
            {reduced ? (
              <span className="w-14">
                <LevelSteps level={level} />
              </span>
            ) : (
              <Waveform
                level={level}
                flat={!live}
                bars={18}
                className="h-5 w-12 flex-none sm:w-20"
              />
            )}
            <Button
              ref={stopRef}
              type="button"
              size="icon"
              onClick={actions.stop}
              disabled={!live}
              className={subtle ? cn(VOICE_SURFACE_DONE, "ml-auto") : PILL_DONE}
              aria-label={t("stop")}
              title={t("stopTitle")}
            >
              <Check className="h-4 w-4" />
            </Button>
          </motion.span>
        )}
      </AnimatePresence>
    </motion.div>
  );
}

/**
 * The browser's own recognition, listening: the same pill with no clock to keep -
 * the words appear in the box as they are recognised - and Done to stop.
 */
export function BrowserDictationPill({
  level,
  onDone,
  subtle = false,
}: {
  level: number;
  onDone: () => void;
  subtle?: boolean;
}) {
  const t = useTranslations("chat.dictation");
  const reduced = useReducedMotion();
  const doneRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (subtle) doneRef.current?.focus({ preventScroll: true });
  }, [subtle]);
  return (
    <div
      role="group"
      aria-label={t("pill")}
      className={cn(subtle ? DICTATION_INLINE : PILL, "pl-4")}
      onKeyDown={(event) => {
        if (event.key === "Escape") onDone();
      }}
    >
      {subtle && <LiveMic level={level} reduced={reduced} />}
      <span className="inline-flex items-center gap-2 text-sm font-medium">
        <span
          aria-hidden="true"
          className="bg-destructive h-[7px] w-[7px] rounded-full motion-safe:animate-[pulse_1.6s_ease-in-out_infinite]"
        />
        {t("listening")}
      </span>
      {reduced ? (
        <span className="w-14">
          <LevelSteps level={level} />
        </span>
      ) : (
        <Waveform level={level} flat={false} bars={18} className="h-5 w-12 flex-none sm:w-20" />
      )}
      <Button
        ref={doneRef}
        type="button"
        size="icon"
        onClick={onDone}
        className={subtle ? cn(VOICE_SURFACE_DONE, "ml-auto") : PILL_DONE}
        aria-label={t("done")}
        title={t("done")}
      >
        <Check className="h-4 w-4" />
      </Button>
    </div>
  );
}

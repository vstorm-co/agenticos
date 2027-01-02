"use client";

import { Pause, Play } from "lucide-react";
import { useTranslations } from "next-intl";
import { useMemo, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { clock } from "@/lib/voice/clock";

/** How many bars a clip is drawn as, whatever its length. */
const BARS = 44;

/** Generated clips carry text but no word timestamps. Estimate position by written
 * length. Each bar stands for the word spoken there, taller for a longer one and lower
 * at its edges: the text's rhythm, not a measured loudness. */
function transcript(text: string) {
  const words = text.trim().split(/\s+/).filter(Boolean);
  let letters = 0;
  const ends = words.map((word) => (letters += word.length + 1));
  const heights = Array.from({ length: BARS }, (_, index) => {
    const at = (letters * (index + 0.5)) / BARS;
    const word = ends.findIndex((end) => end > at);
    // With no words to go by, the bars are only the track the position moves along.
    if (word < 0) return 6;
    const length = words[word]!.length + 1;
    const inside = (at - (ends[word]! - length)) / length;
    return Math.round(4 + Math.min(24, 3 * length) * Math.sin(Math.PI * inside));
  });
  return { words, ends, heights, letters };
}

/**
 * A clip and its words. The player stands from the start: while the clip is being
 * recorded (`url` is undefined) or its length is on the way, the bars shimmer in the
 * place they will play in, so the browser's own player never flashes by first.
 */
export function SpeechPlayer({ url, text }: { url: string | undefined; text: string }) {
  const audio = useRef<HTMLAudioElement>(null);
  const [failed, setFailed] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [duration, setDuration] = useState<number | null>(null);
  const t = useTranslations("chat.answerMedia");
  const { words, ends, heights, letters } = useMemo(() => transcript(text), [text]);
  // A stream with no length, or one this player failed on, is the browser's to play.
  const native = failed || duration === 0;
  const loading = !native && duration === null;
  const progress = duration && !native ? Math.min(1, seconds / duration) : 0;
  const next = ends.findIndex((n) => n > letters * progress);
  const active = next < 0 ? words.length - 1 : next;
  const first = Math.floor(active / 9) * 9;
  return (
    <div
      aria-busy={loading}
      className="bg-card border-border max-w-md rounded-2xl border px-3 py-2"
    >
      <audio
        ref={audio}
        src={url}
        className={native ? "w-full" : "hidden"}
        controls={native}
        preload="metadata"
        onDurationChange={(e) => {
          const total = e.currentTarget.duration;
          setDuration(Number.isFinite(total) ? total : 0);
        }}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onTimeUpdate={(e) => setSeconds(e.currentTarget.currentTime)}
        onError={() => setFailed(true)}
      />
      {!native && (
        <div className="flex items-center gap-3">
          <button
            type="button"
            className="bg-foreground text-background grid size-11 shrink-0 place-items-center rounded-full disabled:opacity-40"
            disabled={url === undefined}
            aria-label={t(playing ? "pause" : "play")}
            onClick={() => {
              const element = audio.current;
              if (!element) return;
              if (element.paused)
                void element.play().catch((error: unknown) => {
                  if (!(error instanceof DOMException && error.name === "AbortError"))
                    setFailed(true);
                });
              else element.pause();
            }}
          >
            {playing ? <Pause size={18} /> : <Play size={18} />}
          </button>
          <div
            className={cn(
              "relative flex h-11 min-w-0 flex-1 items-center gap-0.5 overflow-hidden rounded-lg focus-within:ring",
              loading && "skeleton-sheen",
            )}
          >
            {heights.map((height, index) => (
              <span
                key={index}
                aria-hidden
                className={cn(
                  "flex-1 rounded-full",
                  index / heights.length < progress ? "bg-foreground" : "bg-foreground/25",
                )}
                style={{ height }}
              />
            ))}
            <input
              aria-label={t("seek")}
              type="range"
              min={0}
              step="any"
              max={duration ?? 0}
              disabled={loading}
              value={seconds}
              aria-valuetext={clock(Math.floor(seconds))}
              onChange={(event) => {
                if (audio.current) {
                  const position = event.currentTarget.valueAsNumber;
                  audio.current.currentTime = position;
                  setSeconds(position);
                }
              }}
              className="absolute inset-0 size-full cursor-pointer opacity-0"
            />
          </div>
          <span className="text-muted-foreground text-xs tabular-nums">
            {clock(Math.floor(seconds))} / {duration === null ? "–:––" : clock(Math.ceil(duration))}
          </span>
        </div>
      )}
      {words.length > 0 && (
        <p className="text-muted-foreground mt-2 text-sm leading-6 break-words">
          {words.slice(first, first + 9).map((word, i) => (
            <span
              key={first + i}
              className={cn(
                i + first === active &&
                  seconds > 0 &&
                  !native &&
                  "text-foreground bg-foreground/10 rounded-md",
              )}
            >
              {word}{" "}
            </span>
          ))}
        </p>
      )}
    </div>
  );
}

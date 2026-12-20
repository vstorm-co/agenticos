"use client";

import { Pause, Play } from "lucide-react";
import { useTranslations } from "next-intl";
import { useMemo, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { clock } from "@/lib/voice/clock";

/** Generated clips carry text but no word timestamps. Estimate position by
 * written length. The bars represent text density, not measured loudness. */
function transcript(text: string) {
  const words = text.trim().split(/\s+/);
  let letters = 0;
  const ends = words.map((word) => (letters += word.length + 1));
  const count = Math.min(48, words.length);
  const heights = Array.from({ length: count }, (_, index) => {
    const left = Math.floor((words.length * index) / count);
    const right = Math.floor((words.length * (index + 1)) / count);
    return Math.min(28, 4 + (2 * (ends[right - 1]! - (ends[left - 1] ?? 0))) / (right - left));
  });
  return { words, ends, heights, letters };
}

export function SpeechPlayer({ url, text }: { url: string; text: string }) {
  const audio = useRef<HTMLAudioElement>(null);
  const [failed, setFailed] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [duration, setDuration] = useState(0);
  const t = useTranslations("chat.answerMedia");
  const { words, ends, heights, letters } = useMemo(() => transcript(text), [text]);
  const native = duration <= 0 || failed;
  const progress = native ? 0 : Math.min(1, seconds / duration);
  const next = ends.findIndex((n) => n > letters * progress);
  const active = next < 0 ? words.length - 1 : next;
  const first = Math.floor(active / 9) * 9;
  return (
    <div className="bg-card border-border max-w-md rounded-2xl border px-3 py-2">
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
            className="bg-foreground text-background grid size-11 shrink-0 place-items-center rounded-full"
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
          <div className="relative flex h-11 min-w-0 flex-1 items-center gap-0.5 rounded-lg focus-within:ring">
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
              max={duration}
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
            {clock(Math.floor(seconds))} / {clock(Math.ceil(duration))}
          </span>
        </div>
      )}
      <p className="text-muted-foreground mt-2 text-sm leading-6 break-words">
        {words.slice(first, first + 9).map((word, i) => (
          <span
            key={first + i}
            className={cn(
              i + first === active && !native && "text-foreground bg-foreground/10 rounded-md",
            )}
          >
            {word}{" "}
          </span>
        ))}
      </p>
    </div>
  );
}

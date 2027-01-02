"use client";

import { useCallback, useState, type PointerEvent } from "react";

import { useBlobGaze } from "@/hooks/use-blob-gaze";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import {
  BLOB_BODY,
  BLOB_INK,
  BLOB_LEFT_EYE,
  BLOB_RIGHT_EYE,
  BLOB_SHEEN,
  BLOB_SMILING_EYES,
  EYE_SIZE_TRANSFORM,
  blobLook,
  blobTransform,
  eyeShiftTransform,
  themedDisc,
} from "@/lib/avatar-blob";
import { cn } from "@/lib/utils";

import styles from "./avatar-face.module.css";

/** What an agent's run is doing for the person looking, drawn as a pose or a motion. */
export type AvatarMood =
  | "thinking"
  | "reading"
  | "writing"
  | "working"
  | "waiting"
  /** A step went wrong and the agent goes on by itself. */
  | "retrying"
  /** The device has no network. */
  | "offline"
  /** Stopped by the person: it sits and waits. */
  | "stopped"
  | "failed"
  /** Out of budget: a pause, not a failure. */
  | "asleep"
  | "done";

/** The moods of a run still going, which move on their own rather than under the pointer. */
const MOVING: ReadonlySet<AvatarMood> = new Set([
  "thinking",
  "reading",
  "writing",
  "working",
  "waiting",
  "retrying",
  "offline",
]);

/** Drawn only for the moods that wear them, in the body's own 100-unit box. */
const CLOSED_EYES = "M38.5 45q5.5 6 11 0M56 45q5.5 6 11 0";
const SIGNAL = ["M80 24a9 9 0 0 1 9 9", "M80 16a17 17 0 0 1 17 17", "M80 8a25 25 0 0 1 25 25"];
const SNORES = ["M76 22h8l-8 9h8", "M88 8h6l-6 7h6"];

export interface AvatarFaceProps {
  /** The stable id the face is generated from, so one entity keeps its face. */
  seed: string;
  /** The chosen colour slot (1..10); null or absent lets the seed pick the colour. */
  colorSlot?: number | null;
  /** Draws the face mid-thought, for an agent that is working right now. */
  thinking?: boolean;
  /** Which step a run is at, waiting on the person, stopped, or done. */
  mood?: AvatarMood;
  /** Omit the backdrop for compact agent portraits in chat. */
  background?: boolean;
  /**
   * The one large face a screen is built around - the chat's welcome, the
   * setup conversation: it blinks on its own, follows the pointer with its
   * eyes, hops once when it appears and again when it is clicked. Never for a
   * face in a list, where a row of them moving would read as notifications.
   */
  alive?: boolean;
  /** Where an `alive` face looks, in page coordinates, in place of the page's own pointer. */
  lookAt?: { x: number; y: number } | null;
  className?: string;
}

/** How a drawn-on pair of eyes is stroked. */
const LINE = { fill: "none", stroke: BLOB_INK, strokeLinecap: "round" } as const;

/** A small squash-and-stretch hop, the landing's, played once per click. */
const HOP: Keyframe[] = [
  { transform: "translateY(0) scale(1, 1)" },
  { transform: "translateY(-6px) scale(0.94, 1.06)", offset: 0.3 },
  { transform: "translateY(0) scale(1.07, 0.93)", offset: 0.55 },
  { transform: "translateY(-1.5px) scale(0.99, 1.01)", offset: 0.75 },
  { transform: "translateY(0) scale(1, 1)" },
];

/**
 * The face somebody wears when they never uploaded a picture: the landing's
 * blob, from the content-os house style, seeded per entity (`blobLook`).
 *
 * Generated from the seed rather than stored, so the same id always draws the
 * same blob and a person or an agent is recognisable across every screen
 * without a row, a request or an upload. A disc behind it, because every avatar
 * normally sits in a circle: the body's colour mixed into the card surface, so
 * it is pale in the light theme and a dark tint in the dark one rather than a
 * white coin. Chat omits the disc and enlarges the body to use the portrait
 * area without another frame.
 *
 * Idle faces blink and glance on hover - of the face, or of the card, link or
 * button it sits in; only an agent doing work, or the one face a screen is
 * built around (`alive`), moves on its own. Plain CSS
 * animation, so no timer per avatar, and it holds still under reduced motion -
 * the system's setting or the console's.
 *
 * Decorative, and deliberately: every one of these is drawn beside the name it
 * stands for, so a `<title>` on it would be the same words read twice.
 *
 * The `mo-avatar`, `mo-root`, `mo-expr` and `mo-always` classes are hooks other
 * surfaces and their tests find a generated face by; they carry no styling.
 */
export function AvatarFace({
  seed,
  colorSlot,
  thinking = false,
  mood,
  background = true,
  alive = false,
  lookAt,
  className,
}: AvatarFaceProps) {
  const look = blobLook(seed, colorSlot);
  const gaze = useBlobGaze<SVGSVGElement>(alive, lookAt);
  const reduced = useReducedMotion();
  // A hiccup or a yawn is played for whoever saw it happen. A face that is drawn
  // already failed - an old answer read back - takes the pose and holds still.
  const [drawnWith] = useState(mood);
  const [seen, setSeen] = useState(alive);
  if (!seen && mood !== drawnWith) setSeen(true);
  const hop = useCallback(
    (event: PointerEvent<SVGSVGElement>) => {
      const body = event.currentTarget.querySelector(".mo-root");
      if (reduced || !body) return;
      body.animate(HOP, { duration: 650, easing: "ease-out" });
    },
    [reduced],
  );
  const eyes = (
    <g fill={BLOB_INK} transform={eyeShiftTransform(look)}>
      <g transform={EYE_SIZE_TRANSFORM}>
        <g className={styles.gaze}>
          <g className={styles.look}>
            <g className={styles.eyes}>
              <path d={BLOB_LEFT_EYE} />
              <path d={BLOB_RIGHT_EYE} />
            </g>
            {mood === "done" && (
              <path className={styles.smile} d={BLOB_SMILING_EYES} strokeWidth={4.5} {...LINE} />
            )}
            {mood === "asleep" && (
              <path className={styles.closed} d={CLOSED_EYES} strokeWidth={4} {...LINE} />
            )}
          </g>
        </g>
      </g>
    </g>
  );

  return (
    <svg
      ref={alive ? gaze : undefined}
      viewBox="0 0 100 100"
      aria-hidden="true"
      onPointerDown={alive && lookAt === undefined ? hop : undefined}
      className={cn(
        "mo-avatar h-full w-full",
        styles.face,
        thinking && cn(styles.thinking, "mo-always"),
        mood && cn(styles[mood], MOVING.has(mood) && "mo-always"),
        alive && styles.alive,
        seen && styles.seen,
        className,
      )}
    >
      {background && <circle cx="50" cy="50" r="50" style={{ fill: themedDisc(look.body) }} />}
      <g className={cn("mo-root", styles.bob)}>
        <g transform={blobTransform(look, background)}>
          <path d={BLOB_BODY} style={{ fill: look.body }} />
          <path className="mo-sheen" d={BLOB_SHEEN} fill="#fff" fillOpacity={0.4} />
          {/* Thinking looks up and to the side, the pose of somebody working
              something out. The group stays for every mood, so the eyes glide
              from one to the next. */}
          <g
            className={cn(
              styles.expression,
              (thinking || mood === "thinking") && cn("mo-expr", styles.lookUp),
            )}
          >
            {eyes}
          </g>
          {mood === "asleep" && (
            <>
              <ellipse className={styles.yawn} cx="52" cy="64" rx="5" ry="6.5" fill={BLOB_INK} />
              <g className={styles.snores} stroke={look.body} strokeWidth={3} fill="none">
                {SNORES.map((d) => (
                  <path key={d} d={d} strokeLinejoin="round" strokeLinecap="round" />
                ))}
              </g>
            </>
          )}
          {mood === "offline" && (
            <g className={styles.signal} stroke={look.body} strokeWidth={3.5} fill="none">
              {SIGNAL.map((d) => (
                <path key={d} d={d} strokeLinecap="round" />
              ))}
            </g>
          )}
        </g>
      </g>
    </svg>
  );
}

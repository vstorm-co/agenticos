"use client";

import { useCallback, type PointerEvent } from "react";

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
  THINKING_EYES,
  blobLook,
  blobTransform,
  eyeShiftTransform,
  themedDisc,
} from "@/lib/avatar-blob";
import { cn } from "@/lib/utils";

import styles from "./avatar-face.module.css";

/** What an agent's run is doing for the person looking, drawn as a pose or a motion. */
export type AvatarMood =
  "thinking" | "reading" | "writing" | "working" | "waiting" | "stopped" | "done";

/** The moods of a run still going, which move on their own rather than under the pointer. */
const MOVING: ReadonlySet<AvatarMood> = new Set([
  "thinking",
  "reading",
  "writing",
  "working",
  "waiting",
]);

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
  className?: string;
}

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
  className,
}: AvatarFaceProps) {
  const look = blobLook(seed, colorSlot);
  const gaze = useBlobGaze<SVGSVGElement>(alive);
  const reduced = useReducedMotion();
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
              {mood === "done" ? (
                <path
                  d={BLOB_SMILING_EYES}
                  fill="none"
                  stroke={BLOB_INK}
                  strokeWidth={4.5}
                  strokeLinecap="round"
                />
              ) : (
                <>
                  <path d={BLOB_LEFT_EYE} />
                  <path d={BLOB_RIGHT_EYE} />
                </>
              )}
            </g>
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
      onPointerDown={alive ? hop : undefined}
      className={cn(
        "mo-avatar h-full w-full",
        styles.face,
        thinking && cn(styles.thinking, "mo-always"),
        mood && cn(styles[mood], MOVING.has(mood) && "mo-always"),
        alive && styles.alive,
        className,
      )}
    >
      {background && <circle cx="50" cy="50" r="50" style={{ fill: themedDisc(look.body) }} />}
      <g className={cn("mo-root", styles.bob)}>
        <g transform={blobTransform(look, background)}>
          <path d={BLOB_BODY} style={{ fill: look.body }} />
          <path d={BLOB_SHEEN} fill="#fff" fillOpacity={0.4} />
          {/* Thinking looks up and to the side, the pose of somebody working
              something out, on a creature already moving. */}
          {thinking || mood === "thinking" ? (
            <g className="mo-expr" transform={THINKING_EYES}>
              {eyes}
            </g>
          ) : (
            eyes
          )}
        </g>
      </g>
    </svg>
  );
}

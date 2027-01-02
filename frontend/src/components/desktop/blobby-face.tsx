"use client";

import { AvatarFace, type AvatarMood } from "@/components/ui/avatar-face";
import type { Expression } from "@/lib/desktop/blobby-engine";
import type { Face } from "@/lib/desktop/blobby-cast";

/** The agents' own poses, for what blobby feels. An approval waits on the person, so it does too. */
const MOODS: Record<Expression, AvatarMood | undefined> = {
  idle: undefined,
  happy: "done",
  love: "done",
  sleepy: "asleep",
  thinking: "thinking",
  surprised: "waiting",
};

interface BlobbyFaceProps {
  face: Face;
  expression: Expression;
  /** Where to look, in this page's coordinates; `null` rests the eyes. */
  gaze: { x: number; y: number } | null;
  size: number;
}

/** Blobby's face: the blob the agents wear in the console, alive, with its eyes on the cursor. */
export function BlobbyFace({ face, expression, gaze, size }: BlobbyFaceProps) {
  return (
    <span className="block" style={{ width: size, height: size }}>
      <AvatarFace
        seed={face.seed}
        colorSlot={face.colorSlot}
        background={false}
        alive
        mood={MOODS[expression]}
        lookAt={gaze}
      />
    </span>
  );
}

/**
 * Blobby's cast, and the face any of its characters wears.
 *
 * The cast is `blobby-cast.json`, which the desktop shell also compiles in for
 * its menu (`blobby.rs`): one list, so the menu and this page cannot offer
 * different creatures under one name. Each member is the agents' own blob in a
 * colour of its own, so blobby is one of the family the console draws.
 */

import cast from "@/lib/desktop/blobby-cast.json";
import type { BlobbyCharacter } from "@/lib/desktop/commands";

export interface CastMember {
  id: string;
  name: string;
  /** Its colour, from the ten the avatar picker offers. */
  color_slot: number;
}

export const BLOBBY_CAST: readonly CastMember[] = cast;

/** What an `AvatarFace` is drawn from for a character. */
export interface Face {
  seed: string;
  colorSlot: number | null;
}

export function faceOf(character: BlobbyCharacter): Face {
  switch (character.kind) {
    case "cast": {
      // A member a newer shell knows and this console does not draws the first.
      const member = BLOBBY_CAST.find((m) => m.id === character.id) ?? BLOBBY_CAST[0]!;
      return { seed: member.id, colorSlot: member.color_slot };
    }
    case "agent":
      // The handle, as `AgentAvatar` draws it: the same face the agent wears everywhere.
      return { seed: character.slug, colorSlot: character.color_slot };
    case "custom":
      return { seed: character.seed, colorSlot: character.color_slot };
  }
}

/** Which set of lines a character speaks: its own for the cast, a shared one otherwise. */
export function voiceOf(character: BlobbyCharacter): string {
  if (character.kind === "cast" && BLOBBY_CAST.some((m) => m.id === character.id)) {
    return character.id;
  }
  return "anyone";
}

/** How many lines each voice has in the catalog (`desktop.blobby.lines.<voice>.<n>`). */
export const LINES_PER_VOICE = 4;

/** One line, never the one said last. */
export function pickLine(random: () => number, last: number | null): number {
  const candidates = Array.from({ length: LINES_PER_VOICE }, (_, i) => i).filter((i) => i !== last);
  return candidates[Math.floor(random() * candidates.length)]!;
}

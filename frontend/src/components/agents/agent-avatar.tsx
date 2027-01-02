"use client";

import { useState } from "react";

import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui";
import { AvatarFace, type AvatarMood } from "@/components/ui/avatar-face";
import { agentAvatarUrl } from "@/lib/agent-avatar-url";
import { useOrgStore } from "@/stores/org-store";
import { cn } from "@/lib/utils";

const SIZES = {
  sm: "h-6 w-6 text-xs",
  row: "h-7 w-7 text-xs",
  md: "h-9 w-9 text-xs",
  lg: "h-14 w-14 text-base",
  xl: "h-20 w-20 text-lg",
} as const;

export interface AgentAvatarProps {
  /** Which agent's uploaded picture to fetch, when it has one. */
  agentId: string;
  /**
   * The handle the generated face is drawn from.
   *
   * Not the id, which is what it used to be, and not the name. The handle is
   * derived from the name and then frozen, so the face can be shown before the
   * agent exists - the creation dialog draws it while somebody is still typing -
   * and renaming still does not hand an agent somebody else's face. Required
   * rather than optional: a fallback to the id would give one agent two faces
   * depending on which screen you were looking at.
   */
  slug: string;
  /** False skips the request entirely and renders the fallback. */
  hasAvatar?: boolean;
  /** The chosen colour slot (1..10); null or absent derives it from the id. */
  colorSlot?: number | null;
  size?: keyof typeof SIZES;
  /**
   * Bumped to defeat the browser cache after an upload. Without it a replaced
   * picture keeps rendering as the old one until a hard reload, because the URL
   * did not change.
   */
  version?: number;
  /**
   * Draws the face mid-thought while the agent is answering. Only worth setting
   * where a turn is actually in flight - it costs inline SVG per face.
   */
  thinking?: boolean;
  /** Working, waiting on the reader, stopped, or done: see `AvatarFace`'s `mood`. */
  mood?: AvatarMood;
  /** Unframed portrait treatment shared across the console. */
  unframed?: boolean;
  /** The one face a screen is built around: see `AvatarFace`'s `alive`. */
  alive?: boolean;
  className?: string;
}

/**
 * An agent's picture, everywhere an agent is named.
 *
 * The image is fetched from the API rather than from a public URL: reading it
 * goes through the same access check as reading the agent, so an avatar cannot
 * be used to confirm that an agent id exists.
 *
 * Without one, a face generated from the agent's handle - not a generic robot
 * glyph. A wall of identical robots tells the reader nothing, and telling two
 * agents apart at a glance is the whole point of having a picture. The handle
 * rather than the name, because it is frozen at creation: renaming an agent does
 * not hand it somebody else's face, and the face can be drawn before the agent
 * exists at all.
 */
export function AgentAvatar({
  agentId,
  slug,
  hasAvatar = false,
  colorSlot,
  size = "md",
  version,
  thinking,
  mood,
  className,
  unframed = true,
  alive,
}: AgentAvatarProps) {
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const src = hasAvatar ? agentAvatarUrl(agentId, organizationId, version) : null;
  // Which address failed, rather than a flag: a new upload or another agent in
  // the same slot is a new address, and gets its own chance to load.
  const [failed, setFailed] = useState<string | null>(null);
  return (
    <Avatar
      data-agent-avatar={agentId}
      className={cn(SIZES[size], "shrink-0", className, unframed && "ring-0")}
    >
      {src && (
        <AvatarImage
          src={src}
          alt=""
          onLoadingStatusChange={(status) => {
            if (status === "error") setFailed(src);
          }}
        />
      )}
      {/* No fill of its own: the face brings its own disc, and a colour behind
          it would show as a ring wherever the two discs disagree. Never drawn
          while an uploaded picture loads: the generated face is another colour
          than the picture, so the slot changed colour under the reader as the
          picture arrived, on every list it sits in. A quiet placeholder until then, unless
          the picture is here at once, and the face only for one that could not
          be loaded. */}
      {src && failed !== src && (
        <AvatarFallback delayMs={120} className="bg-foreground/8 skeleton animate-pulse" />
      )}
      {(!src || failed === src) && (
        <AvatarFallback className="bg-transparent">
          <AvatarFace
            seed={slug}
            colorSlot={colorSlot}
            thinking={thinking}
            mood={mood}
            alive={alive}
            background={!unframed}
            className={unframed ? "scale-110" : undefined}
          />
        </AvatarFallback>
      )}
    </Avatar>
  );
}

"use client";

import { useState } from "react";

import { cn } from "@/lib/utils";

/**
 * A chat's name in the list, which is written only once its first answer is.
 *
 * Until then a line stands where it will be, rather than a "New chat" that is
 * swapped for something else a moment later; the name then fades in word by
 * word, the way the answer itself did.
 */
export function ChatName({
  title,
  placeholder,
  naming,
}: {
  title: string | null | undefined;
  placeholder: string;
  /** The first answer is being written, so a name is on its way. */
  naming: boolean;
}) {
  const [unnamed, setUnnamed] = useState(!title);
  const [arrived, setArrived] = useState(false);
  if (unnamed !== !title) {
    setUnnamed(!title);
    setArrived(unnamed);
  }
  if (title)
    return arrived
      ? title.split(/(?<=\s)/).map((word, index) => (
          <span
            key={index}
            className="stream-word"
            style={{ animationDelay: `${Math.min(index, 8) * 60}ms` }}
          >
            {word}
          </span>
        ))
      : title;
  return (
    <span className={cn(naming && "relative block w-28")}>
      <span className={cn(naming && "sr-only")}>{placeholder}</span>
      {naming && (
        <span
          aria-hidden
          data-naming
          className="bg-foreground/10 my-1 block h-3 w-full rounded-full motion-safe:animate-pulse"
        />
      )}
    </span>
  );
}

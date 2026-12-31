import { useEffect, useRef, useState } from "react";

import type { AvatarMood } from "@/components/ui/avatar-face";
import { useOnline } from "@/hooks/use-online";
import { answerMood } from "@/lib/answer-mood";
import type { ChatMessage } from "@/types";

/** How long a face is pleased with an answer it has just finished. */
export const PLEASED_MS = 2400;

/**
 * `answerMood`, a search for a signal while an answer waits for the network, and
 * a moment's smile when one finishes while it is watched.
 */
export function useAnswerMood(message: ChatMessage): AvatarMood | undefined {
  const online = useOnline();
  const mood = !online && message.isStreaming ? "offline" : answerMood(message);
  const streaming = Boolean(message.isStreaming);
  const was = useRef(streaming);
  const [pleased, setPleased] = useState(false);
  useEffect(() => {
    const finished = was.current && !streaming;
    was.current = streaming;
    if (!finished) return;
    setPleased(true);
    const timer = setTimeout(() => setPleased(false), PLEASED_MS);
    return () => clearTimeout(timer);
  }, [streaming]);
  return mood ?? (pleased ? "done" : undefined);
}

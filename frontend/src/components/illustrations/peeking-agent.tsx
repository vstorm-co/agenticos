import type { ReactNode } from "react";
import {
  CircleAlert,
  Lock,
  LockKeyhole,
  Search,
  SearchX,
  TimerOff,
  type LucideIcon,
} from "lucide-react";

import { AvatarFace } from "@/components/ui/avatar-face";
import { cn } from "@/lib/utils";

import styles from "./peeking-agent.module.css";

/** Icons of a page that is not empty but closed, expired, unmatched or broken. */
const CLOSED: ReadonlySet<LucideIcon> = new Set([
  CircleAlert,
  Lock,
  LockKeyhole,
  Search,
  SearchX,
  TimerOff,
]);

/** Whether an empty state with this icon is a page still waiting for its first thing. */
export function waitsForFirst(icon: LucideIcon): boolean {
  return !CLOSED.has(icon);
}

/**
 * A page with nothing on it yet: what it says, on a card an agent looks over.
 *
 * It comes up from behind the edge, looks about and ducks again. Only for "nothing
 * here yet" - a search without matches, a refusal and a failure keep their icon,
 * since nobody is pleased to see those. Inside a card the frame is dropped and the
 * agent looks over a plain line.
 */
export function PeekingAgent({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <div data-peeking-agent className={cn("flex w-full flex-col items-center", className)}>
      <div aria-hidden className={styles.window}>
        <div className={styles.face}>
          <AvatarFace seed="agenticos" mood="reading" background={false} />
        </div>
      </div>
      <div className={styles.card}>{children}</div>
    </div>
  );
}

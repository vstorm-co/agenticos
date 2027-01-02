import type { ReactNode } from "react";
import { GitPullRequest } from "lucide-react";

import { NativeDisclosure } from "@/components/ui/native-disclosure";

/**
 * Changes an agent proposed, waiting above the library they belong to: one line
 * until somebody opens it, so ten of them never push the library off the screen.
 */
export function UpdatesToReview({
  title,
  summary,
  children,
}: {
  title: string;
  summary: string;
  children: ReactNode;
}) {
  return (
    <NativeDisclosure className="bg-card rounded-2xl border">
      <summary className="px-(--card-pad) py-3.5">
        <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1">
          <GitPullRequest className="size-4 shrink-0" aria-hidden />
          <span className="text-sm font-semibold">{title}</span>
          <span className="text-muted-foreground text-sm font-normal">{summary}</span>
        </span>
      </summary>
      <div className="divide-border @container divide-y border-t">{children}</div>
    </NativeDisclosure>
  );
}

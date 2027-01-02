"use client";

import {
  CircleAlert,
  Archive,
  TriangleAlert,
  CheckCircle2,
  CircleSlash,
  Clock,
  Loader2,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";

import { Badge } from "@/components/ui";
import { ragStatus } from "@/lib/rag-status";
import type { RAGStatusTone } from "@/lib/rag-status";
import { cn } from "@/lib/utils";
import type { KBDocument } from "@/types";

/** How each tone is drawn. Keyed by tone so a new status needs no entry here. */
const TONE_ICON: Record<RAGStatusTone, { Icon: LucideIcon; spin: boolean }> = {
  stored: { Icon: Archive, spin: false },
  progress: { Icon: Loader2, spin: true },
  success: { Icon: CheckCircle2, spin: false },
  failure: { Icon: CircleAlert, spin: false },
  cancelled: { Icon: CircleSlash, spin: false },
  unknown: { Icon: Clock, spin: false },
};

/**
 * A document's or a sync source's status, as a word and a colour.
 *
 * One component for both, because two of them is what let them disagree: this
 * was a document badge mapping `completed`/`pending`/`failed` and a sync badge
 * testing `failed`, and the worker writes none of those four (#356). Both now
 * ask `ragStatus`, and a failed anything is `text-destructive` rather than the
 * same muted grey as a finished one.
 */
export function RagStatusBadge({
  status,
  message,
  className,
}: {
  status: string;
  message: string | null;
  className?: string;
}) {
  const t = useTranslations("ragStatus");
  const { words, tone } = ragStatus(status);
  const { Icon, spin } = TONE_ICON[tone];
  return (
    <Badge
      variant="outline"
      title={message ?? undefined}
      className={cn(
        "border-border gap-1 font-normal",
        // Most documents are done: a pill on each of them drew more than the few that are not.
        tone === "success" && "border-transparent px-0",
        tone === "failure" ? "text-destructive" : "text-muted-foreground",
        className,
      )}
    >
      <Icon className={cn("h-3 w-3", spin && "animate-spin")} />
      {words === null ? status : t(words)}
    </Badge>
  );
}

/**
 * How many pictures of a finished document the model could not describe.
 *
 * Drawn only for a `done` document with at least one failure: a failed or running
 * document has its own status, and the count is final only once ingestion ends.
 */
export function PictureWarning({ document }: { document: KBDocument }) {
  const t = useTranslations("ragStatus");
  const warning = document.ingestion_warnings?.image_description;
  if (document.status !== "done" || !warning || warning.failed <= 0) return null;
  return (
    <span className="text-muted-foreground flex items-center gap-1 text-xs">
      <TriangleAlert className="h-3 w-3 shrink-0" />
      {t("picturesNotDescribed", { failed: warning.failed, total: warning.total })}
    </span>
  );
}

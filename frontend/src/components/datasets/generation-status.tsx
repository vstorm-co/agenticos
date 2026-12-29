"use client";

import { Spinner } from "@/components/ui/spinner";
import Link from "next/link";
import { AlertTriangle } from "lucide-react";
import { useTranslations } from "next-intl";

import { ROUTES } from "@/lib/constants";
import type { CaseGeneration } from "@/types/case-generation";

/**
 * How the newest generation is going, when there is something to say.
 *
 * A finished one says only what it left out - its drafts are the list below. A
 * running one and a failed one each say so, with the generator's run one click
 * away: that is where its cost and its transcript are. A failed one that left
 * every draft out says how many, and why.
 */
export function GenerationStatus({ generation }: { generation: CaseGeneration | undefined }) {
  const t = useTranslations("datasets");
  if (generation === undefined) return null;
  const { unreadable_count: unreadable, rejected_count: rejected } = generation;
  const leftOut =
    unreadable + rejected > 0 ? (
      <span>
        {unreadable > 0 && t("leftOutUnreadable", { count: unreadable })}{" "}
        {rejected > 0 && t("leftOutRejected", { count: rejected })}
      </span>
    ) : null;
  if (generation.status === "ready") {
    return (
      leftOut && (
        <p className="text-muted-foreground text-sm" role="status">
          {leftOut}
        </p>
      )
    );
  }
  const run =
    generation.run_id !== null ? (
      <Link className="underline" href={`${ROUTES.RUNS}?run=${generation.run_id}`}>
        {t("generatorRun")}
      </Link>
    ) : null;
  if (generation.status === "running") {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm" role="status">
        <Spinner className="h-4 w-4" aria-hidden />
        {t("generating", { count: generation.requested_count })}
      </p>
    );
  }
  return (
    <p className="text-destructive-ink flex flex-wrap items-center gap-2 text-sm" role="alert">
      <AlertTriangle className="h-4 w-4" aria-hidden />
      {generation.error ?? t("generationFailed")}
      {leftOut}
      {run}
    </p>
  );
}

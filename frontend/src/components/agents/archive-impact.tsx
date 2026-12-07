"use client";

import { useLocale, useTranslations } from "next-intl";

import { useArchiveImpact } from "@/hooks/use-agent-archive";
import type { ArchiveStopKind } from "@/types/agent-archive";

const ORDER: ArchiveStopKind[] = ["routine", "watch", "eval_suite", "exposure", "embed", "task"];

/**
 * The archive confirmation's line naming what it will turn off - "Also stops 3
 * routines, 1 eval suite and 2 planned tasks" - read when the dialog opens. Nothing is
 * said while it loads or when nothing runs for the agent.
 */
export function ArchiveImpactLine({ agentId }: { agentId: string }) {
  const t = useTranslations("agents.archiveImpact");
  const locale = useLocale();
  const { impact } = useArchiveImpact(agentId);
  if (impact === null) return null;
  const parts = ORDER.filter((kind) => (impact.counts[kind] ?? 0) > 0).map((kind) =>
    t(kind, { count: impact.counts[kind] }),
  );
  if (parts.length === 0) return null;
  return (
    <p className="text-sm font-medium">
      {t("stops", { list: new Intl.ListFormat(locale).format(parts) })}
    </p>
  );
}

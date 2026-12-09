"use client";

import { useLocale, useTranslations } from "next-intl";

import { useArchiveImpact } from "@/hooks/use-agent-archive";
import type { ArchiveStopKind } from "@/types/agent-archive";

import { AgentLinkList } from "./agent-link-list";

const ORDER: ArchiveStopKind[] = ["routine", "watch", "eval_suite", "exposure", "embed", "task"];

/**
 * The archive confirmation's lines naming what it will turn off - "Also stops 3
 * routines, 1 eval suite and 2 planned tasks" - and the agents that delegate to it,
 * whose runs fail while it is archived, read when the dialog opens. Nothing is said
 * while it loads or when nothing depends on the agent; a failed read says so.
 */
export function ArchiveImpactLine({ agentId }: { agentId: string }) {
  const t = useTranslations("agents.archiveImpact");
  const locale = useLocale();
  const { impact, failed } = useArchiveImpact(agentId);
  if (failed) return <p className="text-destructive text-sm">{t("failed")}</p>;
  if (impact === null) return null;
  const parts = ORDER.filter((kind) => (impact.counts[kind] ?? 0) > 0).map((kind) =>
    t(kind, { count: impact.counts[kind] }),
  );
  const delegating = impact.delegators.length + impact.hidden_delegators > 0;
  if (parts.length === 0 && !delegating) return null;
  return (
    <>
      {parts.length > 0 && (
        <p className="text-sm font-medium">
          {t("stops", { list: new Intl.ListFormat(locale).format(parts) })}
        </p>
      )}
      {delegating && (
        <p className="text-sm font-medium">
          {t.rich("delegators", {
            named: impact.delegators.length,
            hidden: impact.hidden_delegators,
            names: () => <AgentLinkList agents={impact.delegators} />,
          })}
        </p>
      )}
    </>
  );
}

"use client";

import { useLocale, useTranslations } from "next-intl";

import { useArchiveImpact } from "@/hooks/use-agent-archive";
import type { ArchiveStopKind } from "@/types/agent-archive";

import { AgentLinkList } from "./agent-link-list";

/** The order an archive names what it turns off in. */
export const ARCHIVE_STOP_ORDER: ArchiveStopKind[] = [
  "routine",
  "watch",
  "eval_suite",
  "exposure",
  "embed",
  "task",
];

/**
 * The archive confirmation's lines naming what it will turn off - "Also stops 3
 * routines, 1 eval suite and 2 planned tasks", then each by name, except what is
 * only counted - and the agents that delegate to it,
 * whose runs fail while it is archived, read when the dialog opens. Nothing is said
 * while it loads or when nothing depends on the agent; a failed read says so.
 */
export function ArchiveImpactLine({ agentId }: { agentId: string }) {
  const t = useTranslations("agents.archiveImpact");
  const locale = useLocale();
  const { impact, failed } = useArchiveImpact(agentId);
  if (failed) return <p className="text-destructive text-sm">{t("failed")}</p>;
  if (impact === null) return null;
  const parts = ARCHIVE_STOP_ORDER.filter((kind) => (impact.counts[kind] ?? 0) > 0).map((kind) =>
    t(kind, { count: impact.counts[kind] }),
  );
  const delegating = impact.delegators.length + impact.hidden_delegators > 0;
  if (parts.length === 0 && !delegating) return null;
  const named = ARCHIVE_STOP_ORDER.flatMap((kind) =>
    impact.items.filter((item) => item.kind === kind),
  );
  return (
    <>
      {parts.length > 0 && (
        <p className="text-sm font-medium">
          {t("stops", { list: new Intl.ListFormat(locale).format(parts) })}
        </p>
      )}
      {named.length > 0 && (
        <ul className="text-muted-foreground max-h-40 list-disc overflow-y-auto pl-5 text-sm">
          {named.map((item) => (
            <li key={`${item.kind}:${item.id}`}>{item.name}</li>
          ))}
        </ul>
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

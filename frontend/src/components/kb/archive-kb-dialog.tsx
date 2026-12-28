"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { ConfirmDialog } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import type { KnowledgeBase } from "@/types";
import { useKBArchive, useKBArchiveImpact } from "@/hooks/use-kb-archive";

/**
 * Confirms archiving a knowledge base, naming the live agents that bind it.
 *
 * Nothing is blocked: the agents keep the binding and skip the base until it is
 * restored, so the list is there for the person to decide whether to archive
 * those agents too. Agents the caller may not inspect are only counted.
 */
export function ArchiveKBDialog({
  kb,
  open,
  onOpenChange,
}: {
  kb: Pick<KnowledgeBase, "id" | "name">;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("knowledgeBases.archive");
  const { archive } = useKBArchive();
  const { impact, current, failed } = useKBArchiveImpact(kb.id, open);
  const named = impact?.agents ?? [];
  const hidden = impact?.hidden_agents ?? 0;
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("title", { name: kb.name })}
      description={t("description")}
      confirmLabel={t("confirm")}
      loading={archive.isPending}
      confirmDisabled={!current}
      onConfirm={async () => {
        try {
          await archive.mutateAsync(kb.id);
        } catch {
          // The hook has already said why; the dialog stays for another try.
          return;
        }
        onOpenChange(false);
      }}
    >
      {failed && <p className="text-destructive text-sm">{t("impactFailed")}</p>}
      {named.length + hidden > 0 && (
        <div className="space-y-1.5 text-sm">
          <p className="font-medium">{t("usedBy", { count: named.length + hidden })}</p>
          <ul className="list-disc space-y-0.5 pl-5">
            {named.map((agent) => (
              <li key={agent.id}>
                <Link href={ROUTES.AGENT_DETAIL(agent.id)} className="underline">
                  {agent.name}
                </Link>
              </li>
            ))}
          </ul>
          {hidden > 0 && (
            <p className="text-muted-foreground text-xs">{t("hiddenAgents", { count: hidden })}</p>
          )}
        </div>
      )}
    </ConfirmDialog>
  );
}

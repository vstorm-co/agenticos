"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { ConfirmDialog } from "@/components/ui";
import { useSkillArchive, useSkillArchiveImpact } from "@/hooks/use-skill-archive";
import { ROUTES } from "@/lib/constants";

/**
 * Confirms archiving a skill: the live agents that bind it, with links, and the
 * improvement sessions and checks the archive cancels, so no work stops unseen.
 *
 * Nothing is blocked: the agents keep the binding and do not load the skill until
 * it is restored. Agents the caller may not inspect are only counted.
 */
export function ArchiveSkillDialog({
  skill,
  open,
  onOpenChange,
}: {
  skill: { id: string; name: string };
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("skills.archive");
  const { archive } = useSkillArchive();
  const { impact, current, failed } = useSkillArchiveImpact(skill.id, open);
  const named = impact?.agents ?? [];
  const hidden = impact?.hidden_agents ?? 0;
  const sessions = impact?.sessions_cancelled ?? 0;
  const checks = impact?.checks_cancelled ?? 0;
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("title", { name: skill.name })}
      description={t("description")}
      confirmLabel={t("confirm")}
      loading={archive.isPending}
      confirmDisabled={!current}
      onConfirm={async () => {
        try {
          await archive.mutateAsync(skill.id);
        } catch {
          // The hook has already said why; the dialog stays for another try.
          return;
        }
        onOpenChange(false);
      }}
    >
      <div className="space-y-2 text-sm">
        {failed && <p className="text-destructive">{t("impactFailed")}</p>}
        {named.length + hidden > 0 && (
          <div className="space-y-1">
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
              <p className="text-muted-foreground text-xs">
                {t("hiddenAgents", { count: hidden })}
              </p>
            )}
          </div>
        )}
        {sessions + checks > 0 && (
          <p className="text-amber-700 dark:text-amber-400">{t("cancels", { sessions, checks })}</p>
        )}
      </div>
    </ConfirmDialog>
  );
}

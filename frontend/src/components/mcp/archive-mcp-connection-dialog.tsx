"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { ConfirmDialog } from "@/components/ui";
import {
  useMcpConnectionArchive,
  useMcpConnectionArchiveImpact,
} from "@/hooks/use-mcp-connection-archive";
import { ROUTES } from "@/lib/constants";
import type { McpArchiveScope } from "@/lib/mcp-connection-archive-api";

/**
 * Confirms archiving a connection: the live agents that bind it, with links, and
 * the routines, watches and published workflows it reaches, so nothing stops unseen.
 *
 * Nothing is blocked: agents keep the binding and leave its tools out until it
 * is restored. Agents the caller may not inspect are only counted.
 */
export function ArchiveMcpConnectionDialog({
  scope,
  connection,
  open,
  onOpenChange,
}: {
  scope: McpArchiveScope;
  connection: { id: string; name: string; label: string | null };
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("mcp.archive");
  const { archive } = useMcpConnectionArchive(scope);
  const { impact, current, failed } = useMcpConnectionArchiveImpact(scope, connection.id, open);
  const named = impact?.agents ?? [];
  const hidden = impact?.hidden_agents ?? 0;
  const routines = impact?.routines ?? 0;
  const watches = impact?.watches ?? 0;
  const workflows = impact?.workflows ?? 0;
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("title", { name: connection.label ?? connection.name })}
      description={t("description")}
      confirmLabel={t("confirm")}
      loading={archive.isPending}
      confirmDisabled={!current}
      onConfirm={async () => {
        try {
          await archive.mutateAsync(connection.id);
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
        {routines > 0 && (
          <p className="text-amber-700 dark:text-amber-400">{t("routines", { count: routines })}</p>
        )}
        {watches > 0 && (
          <p className="text-amber-700 dark:text-amber-400">{t("watches", { count: watches })}</p>
        )}
        {workflows > 0 && (
          <p className="text-amber-700 dark:text-amber-400">
            {t("workflows", { count: workflows })}
          </p>
        )}
      </div>
    </ConfirmDialog>
  );
}

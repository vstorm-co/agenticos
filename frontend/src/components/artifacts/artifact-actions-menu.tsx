"use client";

import Link from "next/link";
import { Play } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import type { ArtifactActionView } from "@/types/artifact";

/**
 * "This page can run: X, Y" in the viewer's strip: the workflows and agents the page
 * may ask to start for this person, each a link to that workflow's runs or that
 * agent's page. Nothing without actions - a page that cannot run anything has
 * nothing to announce.
 *
 * Names are the workflows' and agents' own, never the page's labels.
 */
export function ArtifactActionsMenu({ actions }: { actions: readonly ArtifactActionView[] }) {
  const t = useTranslations("artifacts");
  const nav = useTranslations("nav");
  if (actions.length === 0) return null;
  const agents = actions.some((action) => action.kind === "agent");
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          size="sm"
          variant="ghost"
          className="max-sm:size-9 max-sm:p-0"
          data-tour="artifact-actions"
          title={t("actions.canRun", {
            names: actions.map((action) => action.name).join(", "),
          })}
        >
          <Play className="h-3.5 w-3.5 shrink-0" aria-hidden />
          <span className="sr-only sm:not-sr-only">
            {agents ? t("actions.run") : nav("workflows")}
          </span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel>
          {agents ? t("actions.runsOfAgents") : t("actions.runsOf")}
        </DropdownMenuLabel>
        {actions.map((action) => {
          const href = action.agent_id
            ? ROUTES.AGENT_DETAIL(action.agent_id)
            : action.workflow_id
              ? ROUTES.WORKFLOW_RUNS(action.workflow_id)
              : null;
          return href === null ? null : (
            <DropdownMenuItem key={href} asChild>
              <Link href={href}>{action.name}</Link>
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

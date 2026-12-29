"use client";

import { useTranslations } from "next-intl";

import { useWaitingSuggestions } from "@/hooks/use-authoring";
import { ROUTES } from "@/lib/constants";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { FileText, Waypoints } from "lucide-react";
import { AgentFace } from "../agent-face";
import { CardRows } from "../primitives/card-rows";
import { Tile } from "../primitives/status-list";
import type { DashboardWidgetProps } from "./types";

/** One skill or context file with its changes, opening the list where they are decided. */
const SHOWN = 5;

const SKILL = (
  <Tile>
    <Waypoints aria-hidden />
  </Tile>
);

/**
 * What the authoring assistant suggested and nobody has decided, by what it
 * changes: per agent the reader may edit, its instruction, tool and setting
 * changes; per skill and context file, how many changes wait; and the skills it
 * proposed writing from nothing - each one click from where it is decided.
 */
export function AuthoringSuggestionsWidget({ title, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.authoring-suggestions");
  const { waiting, isLoading, error, refetch } = useWaitingSuggestions();
  const agents = waiting?.agents ?? [];
  const skillFiles = waiting?.skill_files ?? [];
  const contextFiles = waiting?.context_files ?? [];
  const newSkills =
    (waiting?.skills ?? 0) - skillFiles.reduce((sum, file) => sum + file.changes, 0);

  return (
    <WidgetFrame title={title} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : agents.length === 0 &&
        skillFiles.length === 0 &&
        contextFiles.length === 0 &&
        newSkills === 0 ? (
        <WidgetEmpty widget="authoring-suggestions" />
      ) : (
        <CardRows
          rows={[
            ...agents.map((row) => ({
              id: row.agent_id,
              mark: <AgentFace agentId={row.agent_id} className="size-8" />,
              title: row.name,
              sub: t("counts", {
                instructions: row.instructions,
                tools: row.tools,
                fields: row.fields ?? 0,
              }),
              href: `${ROUTES.AGENTS}/${row.agent_id}?tab=build`,
            })),
            ...skillFiles.map((file) => ({
              id: file.id,
              mark: SKILL,
              title: file.name,
              sub: t("skillChanges", { count: file.changes }),
              href: ROUTES.SKILLS,
            })),
            ...(newSkills > 0
              ? [
                  {
                    id: "new-skills",
                    mark: SKILL,
                    title: t("newSkills", { count: newSkills }),
                    href: ROUTES.SKILLS,
                  },
                ]
              : []),
            ...contextFiles.map((file) => ({
              id: file.id,
              mark: (
                <Tile>
                  <FileText aria-hidden />
                </Tile>
              ),
              title: file.name,
              sub: t("contextChanges", { count: file.changes }),
              href: ROUTES.CONTEXT,
            })),
          ].slice(0, SHOWN)}
        />
      )}
    </WidgetFrame>
  );
}

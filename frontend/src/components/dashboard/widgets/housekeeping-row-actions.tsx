"use client";

import { type ReactNode, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { ArchiveAgentDialog } from "@/components/agents/archive-agent-dialog";
import { FindingActions, type FindingAction } from "@/components/housekeeping";
import { ArchiveKBDialog } from "@/components/kb/archive-kb-dialog";
import { ArchiveMcpConnectionDialog } from "@/components/mcp/archive-mcp-connection-dialog";
import { ArchiveSkillDialog } from "@/components/skills/archive-skill-dialog";
import { useChannelBots } from "@/hooks/use-channel-bots";
import { useSuiteReview } from "@/hooks/use-eval-suites";
import { useSkillForkArchive } from "@/hooks/use-skill-archive";
import { useTriggers } from "@/hooks/use-triggers";
import { useWatches } from "@/hooks/use-watches";
import { useWorkflowActions } from "@/hooks/use-workflow-actions";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { qk } from "@/lib/query-keys";

interface RowActionsProps {
  finding: HousekeepingFinding;
  /** Opening the resource where it lives, offered after the row's own actions. */
  open: FindingAction;
  /**
   * What draws the actions; the Review menu by default. The detail panel draws the same
   * list as rows, so the two cannot offer different actions for one suggestion.
   */
  render?: (actions: FindingAction[]) => ReactNode;
}

type Draw = (actions: FindingAction[]) => ReactNode;

interface SubProps {
  finding: HousekeepingFinding;
  open: FindingAction;
  draw: Draw;
}

/**
 * Agent suggestions the card opens rather than archives: already archived, about its
 * model, or a draft never published, which its owner deletes on the agents tab.
 */
const AGENT_OPEN_ONLY = new Set(["archived_long", "expensive_model", "never_published"]);

/** The suggestions each dialog-archived type answers with Archive; the rest are opened. */
const ARCHIVED_IN_DIALOG = new Set([
  "skill:not_loaded",
  "mcp_connection:not_called",
  "mcp_connection:personal_not_called",
]);

/**
 * The dashboard card's review menu for one suggestion. It acts inline only where the
 * action can be undone - archive, pause, deactivate - through the same hooks and
 * confirmations as the resource's own tab; a delete, a revocation, a schedule change
 * or anything about keys and models keeps Open, which goes to where that is decided.
 */
export function HousekeepingRowActions({ finding, open, render }: RowActionsProps) {
  const reason = finding.reason_key;
  const draw: Draw =
    render ?? ((actions) => <FindingActions finding={finding} actions={actions} />);
  switch (finding.resource_type) {
    case "agent":
      return AGENT_OPEN_ONLY.has(reason) ? (
        draw([open])
      ) : (
        <AgentActions draw={draw} finding={finding} />
      );
    case "workflow":
      return reason === "no_run" ? (
        <WorkflowActions draw={draw} finding={finding} open={open} />
      ) : (
        draw([open])
      );
    case "routine":
      return finding.parent_id && (reason === "output_unread" || reason === "paused_long") ? (
        <RoutineActions draw={draw} finding={finding} agentId={finding.parent_id} open={open} />
      ) : (
        draw([open])
      );
    case "watch":
      return reason === "output_unread" || reason === "paused_long" ? (
        <WatchActions draw={draw} finding={finding} open={open} />
      ) : (
        draw([open])
      );
    case "knowledge_base":
      return reason === "not_searched" && !finding.params.is_default ? (
        <DialogArchiveActions draw={draw} finding={finding} open={open} />
      ) : (
        draw([open])
      );
    case "skill":
    case "mcp_connection":
      return ARCHIVED_IN_DIALOG.has(`${finding.resource_type}:${reason}`) ? (
        <DialogArchiveActions draw={draw} finding={finding} open={open} />
      ) : (
        draw([open])
      );
    case "skill_fork":
      return reason === "fork_unused" ? (
        <ForkActions draw={draw} finding={finding} open={open} />
      ) : (
        draw([open])
      );
    case "channel_bot":
      return reason === "no_message" ? (
        <BotActions draw={draw} finding={finding} open={open} />
      ) : (
        draw([open])
      );
    case "eval_suite":
      return finding.parent_id && reason === "schedule_unchanged" ? (
        <SuiteActions draw={draw} finding={finding} agentId={finding.parent_id} open={open} />
      ) : (
        draw([open])
      );
    default:
      return draw([open]);
  }
}

function useArchiveLabel() {
  return useTranslations("housekeeping.actions")("archive");
}

/**
 * Re-reads the card's suggestions and counts. The workflow, routine, watch, knowledge
 * base and agent hooks refresh only their own lists, so the card asks for itself.
 */
function useRefreshSuggestions() {
  const queryClient = useQueryClient();
  return () => void queryClient.invalidateQueries({ queryKey: qk.housekeeping.everywhere() });
}

/** An agent's own name links to it on the row, so its menu offers Archive alone. */
function AgentActions({ finding, draw }: { finding: HousekeepingFinding; draw: Draw }) {
  const archiveLabel = useArchiveLabel();
  const refresh = useRefreshSuggestions();
  const [archiving, setArchiving] = useState(false);
  return (
    <>
      {draw([{ key: "archive", label: archiveLabel, onSelect: () => setArchiving(true) }])}
      {archiving && (
        <ArchiveAgentDialog
          agent={{ id: finding.resource_id, name: finding.resource_name }}
          onClose={() => {
            setArchiving(false);
            refresh();
          }}
        />
      )}
    </>
  );
}

function WorkflowActions({ finding, open, draw }: SubProps) {
  const archiveLabel = useArchiveLabel();
  const { archive } = useWorkflowActions();
  const refresh = useRefreshSuggestions();
  return draw([
    {
      key: "archive",
      label: archiveLabel,
      onSelect: () => archive.mutate(finding.resource_id, { onSuccess: refresh }),
    },
    open,
  ]);
}

function RoutineActions({ finding, agentId, open, draw }: SubProps & { agentId: string }) {
  const t = useTranslations("housekeeping.actions");
  const { setActive, archive } = useTriggers(agentId);
  const refresh = useRefreshSuggestions();
  const actions: FindingAction[] = [
    ...(finding.reason_key === "output_unread"
      ? [
          {
            key: "pause",
            label: t("pause"),
            onSelect: () =>
              setActive.mutate(
                { triggerId: finding.resource_id, isActive: false },
                { onSuccess: refresh },
              ),
          },
        ]
      : []),
    {
      key: "archive",
      label: t("archive"),
      onSelect: () => archive.mutate(finding.resource_id, { onSuccess: refresh }),
    },
    open,
  ];
  return draw(actions);
}

function WatchActions({ finding, open, draw }: SubProps) {
  const t = useTranslations("housekeeping.actions");
  const tw = useTranslations("watches");
  const tErrors = useTranslations("errors");
  const watches = useWatches({ enabled: false });
  const refresh = useRefreshSuggestions();
  const act = async (work: () => Promise<unknown>, message: string) => {
    try {
      await work();
      refresh();
      toast.success(message);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };
  const actions: FindingAction[] = [
    ...(finding.reason_key === "output_unread"
      ? [
          {
            key: "pause",
            label: t("pause"),
            onSelect: () =>
              void act(
                () => watches.update({ id: finding.resource_id, changes: { is_active: false } }),
                tw("paused"),
              ),
          },
        ]
      : []),
    {
      key: "archive",
      label: t("archive"),
      onSelect: () => void act(() => watches.archive(finding.resource_id), tw("archived")),
    },
    open,
  ];
  return draw(actions);
}

function DialogArchiveActions({ finding, open, draw }: SubProps) {
  const archiveLabel = useArchiveLabel();
  const refresh = useRefreshSuggestions();
  const [archiving, setArchiving] = useState(false);
  const target = { id: finding.resource_id, name: finding.resource_name };
  /** Mounted only while open, so the dialog's only change is closing. */
  const onOpenChange = () => {
    setArchiving(false);
    refresh();
  };
  return (
    <>
      {draw([{ key: "archive", label: archiveLabel, onSelect: () => setArchiving(true) }, open])}
      {archiving && finding.resource_type === "knowledge_base" && (
        <ArchiveKBDialog kb={target} open onOpenChange={onOpenChange} />
      )}
      {archiving && finding.resource_type === "skill" && (
        <ArchiveSkillDialog skill={target} open onOpenChange={onOpenChange} />
      )}
      {archiving && finding.resource_type === "mcp_connection" && (
        <ArchiveMcpConnectionDialog
          scope={finding.personal ? "personal" : "organization"}
          connection={{ ...target, label: null }}
          open
          onOpenChange={onOpenChange}
        />
      )}
    </>
  );
}

function ForkActions({ finding, open, draw }: SubProps) {
  const t = useTranslations("housekeeping.actions");
  const archiveFork = useSkillForkArchive();
  return draw([
    {
      key: "archive",
      label: t("archiveFork"),
      onSelect: () =>
        archiveFork.mutate({
          skillId: String(finding.params.skill_id),
          forkId: finding.resource_id,
        }),
    },
    open,
  ]);
}

function BotActions({ finding, open, draw }: SubProps) {
  const t = useTranslations("housekeeping.actions");
  const { setActive } = useChannelBots(false);
  return draw([
    {
      key: "deactivate",
      label: t("deactivate"),
      onSelect: () => setActive.mutate({ botId: finding.resource_id, isActive: false }),
    },
    open,
  ]);
}

function SuiteActions({ finding, agentId, open, draw }: SubProps & { agentId: string }) {
  const t = useTranslations("housekeeping.actions");
  const { pause } = useSuiteReview();
  return draw([
    {
      key: "pause",
      label: t("pause"),
      onSelect: () => pause.mutate({ agentId, suiteId: finding.resource_id }),
    },
    open,
  ]);
}

"use client";

import { useState } from "react";
import { TriggerFormDialog } from "./trigger-form-dialog";
import { Button } from "@/components/ui";
import { useTranslations } from "next-intl";

import { PortalCatalog } from "@/components/triggers/portal-catalog";
import { Dialog } from "@/components/ui";
import { RoutineDialogFrame } from "./routine-dialog-frame";
import { useAgents, useCanCreateTrigger, usePermissions } from "@/hooks";
import { coversOrganization, Perm } from "@/types/permissions";

interface NewEventTriggerDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/**
 * The default path to a new event trigger, from every entry point that has no
 * page to navigate to - the agent panel and the chat sidebar.
 *
 * It embeds the portal grid in place: picking a portal proceeds into
 * `PortalTriggerDialog` with its own agent picker, so no context is lost even from
 * the sidebar, and the raw source-and-secret form is demoted to the grid's
 * "Advanced: API trigger" hatch rather than a default button. The two
 * abilities the grid should not decide for itself are resolved here - creating a
 * trigger is gated on the same per-agent floor as the buttons that open this
 * dialog (`useCanCreateTrigger`, true for a Viewer holding a run grant on one
 * agent, where the role-level `agents:run` would be false), and connecting the
 * organization's account needs `mcp:manage` - the permission the org
 * MCP-connection and GitHub OAuth routes those buttons invoke actually require,
 * which `connections:manage` is not - and the cards hide the actions the caller
 * may not use.
 */
export function NewEventTriggerDialog({ open, onOpenChange }: NewEventTriggerDialogProps) {
  const t = useTranslations("triggers");
  const ts = useTranslations("eventSources");
  const [sourceRoutine, setSourceRoutine] = useState(false);
  const { can, scopeOf } = usePermissions();
  const canManagePortals = coversOrganization(scopeOf(Perm.mcpManage));
  const canCreate = useCanCreateTrigger();
  const canViewSources = can(Perm.eventSourcesView);
  const { agents } = useAgents({ enabled: open && canCreate && canViewSources });
  const canAttachSource =
    canCreate &&
    canViewSources &&
    agents.some((agent) => agent.status === "published" && agent.can_run && agent.can_edit);

  if (sourceRoutine)
    return (
      <TriggerFormDialog
        agentId={null}
        open={open}
        initialType="event"
        reusableSourceOnly
        onOpenChange={(next) => {
          if (!next) setSourceRoutine(false);
          onOpenChange(next);
        }}
      />
    );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <RoutineDialogFrame title={t("newEventTitle")} description={t("newEventDescription")}>
        {canAttachSource && (
          <Button variant="outline" onClick={() => setSourceRoutine(true)}>
            {ts("sourceRoutine")}
          </Button>
        )}
        <PortalCatalog compact canRun={canCreate} canManageConnections={canManagePortals} />
      </RoutineDialogFrame>
    </Dialog>
  );
}

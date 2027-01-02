"use client";

import { AccessLabel } from "@/components/sharing/access-label";
import { RowActions } from "@/components/ui/row-actions";
import { PhoneResourceRow } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import { RESOURCE_ICONS, ResourceIcon } from "@/components/ui/resource-icon";

import Link from "next/link";
import {
  ResourceCard,
  ResourceCardHeader,
  ResourceCardDescription,
  ResourceCardFooter,
} from "@/components/ui/resource-card";
import { useState } from "react";
import {
  Activity,
  Archive,
  ArchiveRestore,
  Building2,
  Copy,
  Lock,
  Trash2,
  Users,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { ConfirmDialog } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { PreviewBand, PreviewChip, StepsPreview } from "@/components/ui/preview-band";
import { StatusRing } from "@/components/ui/status-ring";
import { seedPastel } from "@/lib/avatar-blob";
import { stepIcon } from "./node-visuals";
import { cn } from "@/lib/utils";
import type { WorkflowRead } from "@/lib/workflows/types";

const VISIBILITY_ICON = { org: Building2, team: Users, private: Lock } as const;
/**
 * One workflow in the catalog - the agents gallery's card, for a workflow.
 *
 * The whole card links to the editor and the actions sit outside that link, for
 * the reason `AgentCard` gives: a button nested in an anchor navigates when you
 * meant to press it, and is invalid to a screen reader besides.
 */
export function WorkflowCard({
  workflow,
  canCreate,
  canEdit,
  busy,
  onDuplicate,
  onArchive,
  onRestore,
  onDelete,
}: {
  workflow: WorkflowRead;
  canCreate: boolean;
  /** Whether the member's role edits workflows: the menu to archive, restore or delete. */
  canEdit: boolean;
  busy?: boolean;
  onDuplicate: () => void;
  onArchive: () => void;
  onRestore: () => void;
  /** Resolves once deleted; a refusal rejects, and the card stays. */
  onDelete: () => Promise<unknown>;
}) {
  const t = useTranslations("pages.workflows");
  const tc = useTranslations("common");
  const tw = useTranslations("workflows");
  const [deleting, setDeleting] = useState(false);
  const steps = workflow.first_steps ?? [];
  const archived = workflow.status === "archived";
  const live = workflow.current_version_id !== null;
  const visibility = (
    workflow.visibility in VISIBILITY_ICON ? workflow.visibility : "private"
  ) as keyof typeof VISIBILITY_ICON;
  const VisibilityIcon = VISIBILITY_ICON[visibility];
  const tone = archived ? "off" : live ? "live" : "draft";
  const state = archived ? t("statusArchived") : live ? t("statusLive") : t("statusDraft");
  const management = (
    <RowActions
      name={workflow.name}
      actions={[
        {
          key: "runs",
          label: t("allRuns"),
          icon: Activity,
          href: ROUTES.WORKFLOW_RUNS(workflow.id),
        },
        canCreate && {
          key: "duplicate",
          label: tw("menuDuplicate"),
          icon: Copy,
          onSelect: onDuplicate,
        },
        canEdit &&
          (archived
            ? { key: "restore", label: t("restore"), icon: ArchiveRestore, onSelect: onRestore }
            : { key: "archive", label: t("archive"), icon: Archive, onSelect: onArchive }),
        canEdit &&
          archived && {
            key: "delete",
            label: t("delete"),
            icon: Trash2,
            destructive: true,
            onSelect: () => setDeleting(true),
          },
      ]}
    />
  );
  const confirmDelete = (
    <ConfirmDialog
      open={deleting}
      onOpenChange={setDeleting}
      title={t("deleteTitle", { name: workflow.name })}
      description={t("deleteDescription")}
      confirmLabel={t("delete")}
      destructive
      onConfirm={() =>
        onDelete().then(
          () => setDeleting(false),
          () => setDeleting(false),
        )
      }
    />
  );
  if (usePhoneLayout()) {
    return (
      <>
        <PhoneResourceRow
          name={workflow.name}
          avatar={
            <StatusRing quietLive tone={tone} label={state} shape="tile">
              <ResourceIcon kind="workflow" icon={workflow.icon} className="size-10" />
            </StatusRing>
          }
          busy={busy}
          href={ROUTES.WORKFLOW_DETAIL(workflow.id)}
          label={tc("openNamed", { name: workflow.name })}
          access={{ icon: VisibilityIcon, label: t(`visibility.${visibility}`) }}
          actions={management}
        />
        {confirmDelete}
      </>
    );
  }

  return (
    <div className="h-full rounded-xl">
      <ResourceCard
        className={cn(archived && "opacity-70", busy && "pointer-events-none opacity-50")}
      >
        <Link
          href={ROUTES.WORKFLOW_DETAIL(workflow.id)}
          className="focus-visible:ring-ring absolute inset-0 rounded-[inherit] outline-none focus-visible:ring-2"
          aria-label={tc("openNamed", { name: workflow.name })}
        />
        <PreviewBand
          tint={seedPastel(workflow.id)}
          chip={<PreviewChip tone={tone}>{state}</PreviewChip>}
        >
          <StepsPreview
            icons={
              steps.length > 0 ? steps.map(stepIcon) : [RESOURCE_ICONS[workflow.icon ?? "workflow"]]
            }
          />
        </PreviewBand>
        <ResourceCardHeader className="pointer-events-none">
          {/* Only an icon somebody chose: the band already says it is a workflow. */}
          {workflow.icon && <ResourceIcon kind="workflow" icon={workflow.icon} />}
          <div className="min-w-0 flex-1 space-y-2">
            <h3 className="text-foreground line-clamp-2 text-base font-semibold break-words">
              {workflow.name}
            </h3>
            <AccessLabel icon={VisibilityIcon} label={t(`visibility.${visibility}`)} />
          </div>
        </ResourceCardHeader>
        <ResourceCardDescription className="pointer-events-none my-4">
          {workflow.description || t("cardNoDescription")}
        </ResourceCardDescription>
        <ResourceCardFooter className="pointer-events-none justify-end pt-3">
          <div className="pointer-events-auto ml-auto flex items-center gap-1">{management}</div>
        </ResourceCardFooter>
      </ResourceCard>
      {confirmDelete}
    </div>
  );
}

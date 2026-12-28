"use client";

import { PhoneResourceRow, PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import { IconTooltip } from "@/components/ui/tooltip";
import type { ReactNode } from "react";
import Link from "next/link";
import { Archive, ArchiveRestore, AppWindow, Globe, MoreHorizontal, Trash2 } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";

import { ArtifactThumbnail, PageSketch } from "@/components/artifacts/artifact-thumbnail";
import { StatusDot } from "@/components/agents/status-badge";
import { AudienceChip, useAudienceAccess } from "@/components/sharing/audience-chip";
import {
  ResourceCard,
  ResourceCardHeader,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui";
import { PreviewBand, PreviewChip } from "@/components/ui/preview-band";
import { StatusRing } from "@/components/ui/status-ring";
import { seedPastel } from "@/lib/avatar-blob";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { Artifact } from "@/types/artifact";

export interface ArtifactCardActions {
  onArchive: () => void;
  onRestore: () => void;
  onDelete: () => void;
}

/**
 * One app in the gallery, drawn like the others: its page on the band, its state
 * on the corner, then its name and who may open it.
 *
 * Who can reach it is never implicit - everyone, its departments, a public link -
 * because "who else is reading this" is the first thing to know about a report
 * before forwarding it. An archived page is only sketched: it would not load.
 *
 * The whole card is the link to the page and the menu sits outside it, for the
 * reason `AgentCard` gives. `actions` is passed only to a member who may change
 * pages; without it there is no menu.
 */
export function ArtifactCard({
  artifact,
  actions,
  busy,
}: {
  artifact: Artifact;
  actions?: ArtifactCardActions;
  busy?: boolean;
}) {
  const t = useTranslations("artifacts");
  const edit = useTranslations("appWorkspace");
  const ta = useTranslations("agents");
  const tc = useTranslations("common");
  const format = useFormatter();
  const groups = artifact.shared_groups ?? [];
  const version = artifact.current_version?.number ?? 0;
  const archived = artifact.archived_at !== null;
  const state = archived
    ? ({ tone: "off", label: t("archivedBadge") } as const)
    : version > 0
      ? ({ tone: "live", label: t("statusPublished") } as const)
      : ({ tone: "draft", label: edit("draft") } as const);
  const access = useAudienceAccess(artifact.visibility, groups);
  const menu = actions && (
    <DropdownMenu>
      <IconTooltip label={ta("moreActionsFor", { name: artifact.title })}>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={ta("moreActionsFor", { name: artifact.title })}
            className="text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-ring pointer-events-auto -my-1.5 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md transition-colors outline-none focus-visible:ring-2"
          >
            <MoreHorizontal className="h-4 w-4" />
          </button>
        </DropdownMenuTrigger>
      </IconTooltip>
      <DropdownMenuContent align="end">
        {archived ? (
          <DropdownMenuItem onSelect={actions.onRestore}>
            <ArchiveRestore className="h-4 w-4" />
            {t("unarchive")}
          </DropdownMenuItem>
        ) : (
          <DropdownMenuItem onSelect={actions.onArchive}>
            <Archive className="h-4 w-4" />
            {t("archive")}
          </DropdownMenuItem>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem
          className="text-destructive focus:text-destructive"
          onSelect={actions.onDelete}
        >
          <Trash2 className="h-4 w-4" />
          {ta("deletePermanently")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
  if (usePhoneLayout()) {
    return (
      <PhoneResourceRow
        name={artifact.title}
        href={ROUTES.ARTIFACT_DETAIL(artifact.id)}
        busy={busy}
        actions={menu}
        label={tc("openNamed", { name: artifact.title })}
        avatar={
          <StatusRing quietLive tone={state.tone} label={state.label} shape="tile">
            <PhoneResourceIcon>
              <AppWindow />
            </PhoneResourceIcon>
          </StatusRing>
        }
        access={artifact.public_url ? { icon: Globe, label: t("publicBadge") } : access}
      />
    );
  }
  return (
    <ResourceCard className={cn("min-h-52", busy && "pointer-events-none opacity-50")}>
      <Link
        href={ROUTES.ARTIFACT_DETAIL(artifact.id)}
        className="focus-visible:ring-ring absolute inset-0 rounded-[inherit] outline-none focus-visible:ring-2"
        aria-label={tc("openNamed", { name: artifact.title })}
      />
      <PreviewBand
        tint={seedPastel(artifact.id)}
        chip={<PreviewChip tone={state.tone}>{state.label}</PreviewChip>}
      >
        <PageStack earlier={version - 1}>
          {artifact.current_version !== null && !archived ? (
            <ArtifactThumbnail
              artifactId={artifact.id}
              title={artifact.title}
              versionId={artifact.current_version.id}
            />
          ) : (
            <PageSketch />
          )}
        </PageStack>
      </PreviewBand>
      <ResourceCardHeader className="pointer-events-none">
        <div className="min-w-0 flex-1 space-y-2">
          <h3
            className={cn(
              "text-foreground line-clamp-2 text-base font-semibold break-words",
              archived && "text-muted-foreground",
            )}
          >
            {artifact.title}
          </h3>
          <div className="text-muted-foreground flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-xs">
            <AudienceChip visibility={artifact.visibility} groups={groups} />
            {artifact.public_url !== null && (
              <span className="flex items-center gap-1">
                <Globe className="size-3.5 shrink-0" aria-hidden />
                {t("publicBadge")}
              </span>
            )}
            {/* An archived page serves nothing, live data included. */}
            {artifact.live && !archived && (
              <span className="flex items-center gap-2">
                <StatusDot className="bg-success" />
                {t("liveBadge")}
              </span>
            )}
            {artifact.environment_name !== null && (
              <span title={t("environmentBadge")} className="pointer-events-auto truncate">
                {artifact.environment_name}
              </span>
            )}
          </div>
        </div>
      </ResourceCardHeader>
      <div className="relative mt-auto pt-4">
        <div className="pointer-events-none flex min-h-8 items-center justify-between gap-2 border-t pt-3">
          <span className="text-muted-foreground min-w-0 truncate text-xs" title={artifact.name}>
            {version
              ? t("publishedVersion", {
                  version,
                  when: format.dateTime(new Date(artifact.published_at), { dateStyle: "medium" }),
                })
              : edit("draft")}
          </span>
          {menu}
        </div>
      </div>
    </ResourceCard>
  );
}

/** The page on the band, with an edge showing for each earlier version, two at most. */
function PageStack({ earlier, children }: { earlier: number; children: ReactNode }) {
  return (
    <div className="absolute inset-x-8 top-10 bottom-0">
      {["inset-x-6 -top-3 opacity-40", "inset-x-3 -top-1.5 opacity-70"]
        .slice(2 - Math.min(2, Math.max(0, earlier)))
        .map((place) => (
          <span
            key={place}
            data-earlier-version
            className={cn("bg-card absolute bottom-0 rounded-t-lg", place)}
          />
        ))}
      <div className="bg-card ring-foreground/6 relative h-full overflow-hidden rounded-t-lg ring-1">
        {children}
      </div>
    </div>
  );
}

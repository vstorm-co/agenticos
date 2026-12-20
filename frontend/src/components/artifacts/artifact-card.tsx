"use client";

import { PhoneResourceRow, PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { usePhoneLayout } from "@/hooks/use-phone-layout";

import { IconTooltip } from "@/components/ui/tooltip";
import Link from "next/link";
import {
  Archive,
  ArchiveRestore,
  AppWindow,
  Globe,
  MoreHorizontal,
  Trash2,
  Users,
} from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";

import { ArtifactThumbnail } from "@/components/artifacts/artifact-thumbnail";
import { LiveBadge } from "@/components/artifacts/live-badge";
import { groupsLabel, useAudienceAccess } from "@/components/sharing/audience-chip";
import {
  Badge,
  ResourceCard,
  DocPeek,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui";
import { StatusRing } from "@/components/ui/status-ring";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { Artifact } from "@/types/artifact";

export interface ArtifactCardActions {
  onArchive: () => void;
  onRestore: () => void;
  onDelete: () => void;
}

/**
 * One artifact in the list: the page itself, live, on top.
 *
 * Earlier versions stack behind it, one sheet per version kept past the first,
 * so a report that has been through seven drafts looks it. Who can reach it is
 * never implicit: a badge for an organization-wide page and another for one with
 * a public link, because "who else is reading this" is the first thing to know
 * about a report before forwarding it. Whether it is served is the ring round
 * the page, as on the agents gallery: green while it is, dashed once archived -
 * and an archived page draws no page that would not load.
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
  const tAudience = useTranslations("audience");
  const groups = artifact.shared_groups ?? [];
  const version = artifact.current_version?.number ?? 0;
  const archived = artifact.archived_at !== null;
  const access = useAudienceAccess(artifact.visibility, groups);
  if (usePhoneLayout()) {
    return (
      <PhoneResourceRow
        name={artifact.title}
        href={ROUTES.ARTIFACT_DETAIL(artifact.id)}
        busy={busy}
        label={tc("openNamed", { name: artifact.title })}
        avatar={
          <StatusRing
            tone={archived ? "off" : "live"}
            label={archived ? t("archivedBadge") : version ? t("statusPublished") : edit("draft")}
            shape="tile"
          >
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
    <ResourceCard
      className={cn(
        "peek-card group overflow-hidden p-0",
        busy && "pointer-events-none opacity-50",
      )}
    >
      <Link
        href={ROUTES.ARTIFACT_DETAIL(artifact.id)}
        className="focus-visible:ring-ring absolute inset-0 rounded-2xl outline-none focus-visible:ring-2"
        aria-label={tc("openNamed", { name: artifact.title })}
      />
      {/* Drawn inside the page's edge: the card clips anything outside it. */}
      <StatusRing
        tone={archived ? "off" : "live"}
        label={archived ? t("archivedBadge") : version ? t("statusPublished") : edit("draft")}
        shape="tile"
        className="pointer-events-none flex w-full rounded-t-2xl rounded-b-none -outline-offset-2"
      >
        <DocPeek
          sheets={version - 1}
          badge={version > 0 ? t("versionBadge", { version }) : edit("draft")}
          className="h-40 w-full"
          paperClassName="p-0"
        >
          {artifact.current_version !== null && !archived && (
            <ArtifactThumbnail
              artifactId={artifact.id}
              title={artifact.title}
              versionId={artifact.current_version.id}
            />
          )}
        </DocPeek>
      </StatusRing>
      <div className="pointer-events-none relative flex flex-1 flex-col gap-1.5 p-5">
        <span className="text-foreground line-clamp-2 text-base font-semibold break-words">
          {artifact.title}
        </span>
        <span className="text-muted-foreground block truncate font-mono text-xs">
          {artifact.name}
        </span>
        <span className="mt-auto flex flex-wrap items-center gap-1.5 border-t pt-4">
          {artifact.environment_name !== null && (
            <Badge variant="outline" title={t("environmentBadge")} className="pointer-events-auto">
              {artifact.environment_name}
            </Badge>
          )}
          {artifact.visibility === "org" && <Badge variant="secondary">{t("sharedOrg")}</Badge>}
          {/* Its departments, as every other resource's card names them. */}
          {groups.length > 0 && (
            <Badge variant="secondary" className="gap-1">
              <Users className="h-3 w-3" aria-hidden />
              {groupsLabel(groups, tAudience)}
            </Badge>
          )}
          {/* An archived page serves nothing, live data included. */}
          {artifact.live && !archived && <LiveBadge />}
          {artifact.public_url !== null && (
            <Badge variant="outline" className="gap-1">
              <Globe className="h-3 w-3" />
              {t("publicBadge")}
            </Badge>
          )}
        </span>
        <div className="mt-2 flex items-center justify-between gap-2 pt-1">
          <span className="text-muted-foreground min-w-0 truncate text-xs">
            {t("publishedVersion", {
              version,
              when: format.dateTime(new Date(artifact.published_at), {
                dateStyle: "medium",
                timeStyle: "short",
              }),
            })}
          </span>
          {actions && (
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
          )}
        </div>
      </div>
    </ResourceCard>
  );
}

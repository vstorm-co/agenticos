"use client";

import Image from "next/image";
import Link from "next/link";
import { Download } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { FileIcon } from "@/components/files";
import { Button, ResourceCard, TextPeek } from "@/components/ui";
import { RESOURCE_CARD_TRIGGER } from "@/components/ui/resource-card";
import { PreviewBand } from "@/components/ui/preview-band";
import { seedPastel } from "@/lib/avatar-blob";
import { ROUTES } from "@/lib/constants";
import { resolveFileKind, suffixOf } from "@/lib/file-kinds";
import type { FlatFile } from "@/lib/sandbox-workspaces-api";
import { formatBytes, timeAgo } from "@/lib/utils";
import { documentName } from "@/lib/workspace-files";

/**
 * One file an agent is keeping, as the Documents page shows it.
 *
 * The shape every gallery card has - its content on a tinted band, the name and
 * what it is under it - with the band's colour the one its agent's files share.
 * Its name is the one the person gave it, not the path it is filed under. Who
 * else can see it is the agent's sentence about its workspace, kept as the
 * tooltip on the agent's name, which opens the folder the file sits in.
 */
export function DocumentTile({
  file,
  onOpen,
  onDownload,
}: {
  file: FlatFile;
  onOpen: () => void;
  onDownload: () => void;
}) {
  const t = useTranslations("sandboxes");
  const tc = useTranslations("common");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const name = documentName(file.path, file.from_upload);
  const thumbnail = resolveFileKind(file.path) === "image" ? file.thumbnail : null;
  const meta = [
    suffixOf(file.path).toUpperCase(),
    file.size === null ? null : formatBytes(file.size),
    file.modified_at === null ? null : timeAgo(file.modified_at, tTime, locale),
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <ResourceCard className="min-h-0 p-4">
      <button
        type="button"
        onClick={onOpen}
        aria-label={tc("openNamed", { name })}
        className={RESOURCE_CARD_TRIGGER}
      >
        <PreviewBand
          tint={seedPastel(file.agent_id)}
          className="-mx-4 -mt-4 mb-4 h-36 self-stretch"
        >
          <span className="bg-card ring-foreground/6 absolute inset-x-7 top-6 bottom-0 block overflow-hidden rounded-t-lg ring-1">
            {thumbnail !== null ? (
              <Image src={thumbnail} alt={name} fill className="object-cover" unoptimized />
            ) : file.preview ? (
              <span className="block px-4 py-3.5">
                <TextPeek
                  source={file.preview}
                  format={suffixOf(file.path) === "md" ? "markdown" : "plain"}
                />
              </span>
            ) : (
              <span className="flex h-full items-center justify-center">
                <FileIcon name={file.path} className="text-muted-foreground h-9 w-9" />
              </span>
            )}
          </span>
        </PreviewBand>
        <span title={file.path} className="text-foreground w-full truncate font-semibold">
          {name}
        </span>
        <span className="text-muted-foreground mt-1 text-xs">{meta}</span>
      </button>
      <div className="relative mt-3 flex min-h-8 items-center gap-2">
        <AgentAvatar
          agentId={file.agent_id}
          slug={file.agent_slug}
          hasAvatar={file.agent_has_avatar}
          colorSlot={file.agent_avatar_color}
          size="sm"
          className="h-7 w-7"
        />
        <span className="text-muted-foreground flex min-w-0 flex-1 flex-col text-xs leading-4">
          <Link
            href={ROUTES.DOCUMENT_FOLDER(file.workspace_id)}
            title={file.access_label}
            className="hover:text-foreground truncate"
          >
            {file.agent_name}
          </Link>
          <span>{file.from_upload ? t("workspaces.fromMe") : t("workspaces.fromTheAgent")}</span>
        </span>
        <Button
          variant="ghost"
          size="icon"
          aria-label={tc("downloadNamed", { name })}
          onClick={onDownload}
          className="text-muted-foreground h-8 w-8 shrink-0"
        >
          <Download className="h-4 w-4" />
        </Button>
      </div>
    </ResourceCard>
  );
}

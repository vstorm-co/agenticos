"use client";

import Image from "next/image";
import Link from "next/link";
import { Download } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { FileIcon } from "@/components/files";
import { Button } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { resolveFileKind, suffixOf } from "@/lib/file-kinds";
import type { FlatFile } from "@/lib/sandbox-workspaces-api";
import { formatBytes, timeAgo } from "@/lib/utils";
import { documentName } from "@/lib/workspace-files";

/** One file as a row: what kind, its name as the person knows it, and a download. */
export function FileRow({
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
    t(file.from_upload ? "workspaces.fromMe" : "workspaces.fromTheAgent"),
  ].filter(Boolean);

  return (
    <div className="group/row list-row flex min-w-0 items-center gap-3 py-2">
      <button
        type="button"
        onClick={onOpen}
        aria-label={tc("openNamed", { name })}
        className="flex min-w-0 flex-1 items-center gap-3 text-left max-md:min-h-11"
      >
        <span className="bg-muted relative grid h-9 w-9 shrink-0 place-items-center overflow-hidden rounded-lg">
          {thumbnail !== null ? (
            <Image src={thumbnail} alt="" fill className="object-cover" unoptimized />
          ) : (
            <FileIcon name={file.path} className="text-muted-foreground h-4 w-4" />
          )}
        </span>
        <span className="min-w-0">
          <span title={file.path} className="text-foreground block truncate text-sm font-medium">
            {name}
          </span>
          <span className="text-muted-foreground block truncate text-xs">{meta.join(" · ")}</span>
        </span>
      </button>
      <Link
        href={ROUTES.DOCUMENT_FOLDER(file.workspace_id)}
        title={file.access_label}
        className="text-muted-foreground max-w-1/4 truncate py-3.5 text-xs hover:underline"
      >
        {file.agent_name}
      </Link>
      <Button
        variant="ghost"
        size="icon"
        aria-label={tc("downloadNamed", { name })}
        onClick={onDownload}
        className="text-muted-foreground touch:opacity-100 h-8 w-8 shrink-0 opacity-0 group-hover/row:opacity-100 focus-visible:opacity-100 max-md:size-11 max-md:opacity-100"
      >
        <Download className="h-3.5 w-3.5" />
      </Button>
    </div>
  );
}

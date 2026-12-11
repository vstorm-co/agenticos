"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, FileX2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button, Skeleton } from "@/components/ui";
import { useFileActions } from "@/hooks/use-file-content";
import type { FileAccess } from "@/lib/file-access";
import { resolveFileKind, suffixOf } from "@/lib/file-kinds";
import {
  listedEntry,
  presentedFileAccess,
  presentedFileListing,
  type PresentedFile,
} from "@/lib/presented-file";

import { FileIcon } from "./file-icon";
import { FileViewer } from "./file-viewer";

/**
 * An existing file shown as a card, read where it is kept (#3686, #3712).
 *
 * The listing of the file's own origin - the project's files, the agent
 * workspace's, or a personal App task's - says whether it is still there and whether this reader may see
 * it at all. A listing that refuses is the reader's access gone or the location
 * removed; a listing without the file is the file deleted or moved. While the
 * turn that presented it is still running, a workspace that flushes at the end
 * of the turn may not list it yet, so the controls stay - and the listing is read
 * again once the turn ends, or the pre-flush one would call the file missing.
 *
 * Until a listing has answered for the file, the card shows a placeholder rather
 * than a guess: neither "deleted or moved" from a listing read before the file
 * existed, nor controls that a moment later give way to that sentence.
 */
export function PresentedFileCard({ file, live = false }: { file: PresentedFile; live?: boolean }) {
  const t = useTranslations("files");
  const [opened, setOpened] = useState(false);
  const listing = useQuery({ ...presentedFileListing(file), retry: false });
  const { refetch } = listing;
  // Set while rendering rather than in an effect: the render in which the turn
  // has just ended would otherwise judge the file by the listing read during it.
  const [wasLive, setWasLive] = useState(live);
  const [settling, setSettling] = useState(false);
  if (wasLive !== live) {
    setWasLive(live);
    setSettling(!live);
  }
  useEffect(() => {
    if (!settling) return;
    let current = true;
    void refetch().finally(() => {
      if (current) setSettling(false);
    });
    return () => {
      current = false;
    };
  }, [settling, refetch]);
  const entry = listing.data ? listedEntry(listing.data.items, file.path, file.origin.kind) : null;
  const unavailable = listing.isError;
  const checking =
    !live &&
    !unavailable &&
    entry === null &&
    (settling || listing.isPending || listing.isFetching);
  const missing =
    !live &&
    !checking &&
    listing.isSuccess &&
    entry === null &&
    !listing.data.truncated &&
    listing.data.unreadable_reason === null;
  const path = entry?.path ?? file.path;
  const access = presentedFileAccess(file, path);
  const suffix = suffixOf(file.name);
  const place =
    file.origin.kind === "project"
      ? t("presented.inProject")
      : file.origin.kind === "task"
        ? t("presented.inTask")
        : t("presented.inWorkspace");

  return (
    <div
      className="border-foreground/12 flex items-center gap-3 rounded-xl border p-2.5"
      data-testid="presented-file"
      aria-busy={checking}
    >
      <span className="bg-foreground/5 text-foreground/60 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg">
        {unavailable || missing ? (
          <FileX2 className="h-4 w-4" aria-hidden />
        ) : (
          <FileIcon name={file.name} className="h-4 w-4" />
        )}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium">{file.name}</span>
        <span className="text-muted-foreground block truncate text-xs">
          {unavailable
            ? t("presented.unavailable")
            : missing
              ? t("presented.missing", { place })
              : [t(`kinds.${resolveFileKind(file.name)}`), suffix.toUpperCase(), place]
                  .filter(Boolean)
                  .join(" · ")}
        </span>
      </span>
      {checking && (
        <span className="flex shrink-0 items-center gap-1" aria-hidden>
          <Skeleton className="h-7 w-12" />
          <Skeleton className="h-7 w-24" />
        </span>
      )}
      {!unavailable && !missing && !checking && (
        // Keyed by the path read: a refusal of the turn-time spelling is not the
        // answer for the listing's, and would otherwise sit beside working buttons.
        <PresentedFileActions
          key={path}
          access={access}
          name={file.name}
          onOpen={() => setOpened(true)}
        />
      )}
      {opened && (
        <FileViewer
          file={{
            name: file.name,
            path,
            size: entry?.size ?? file.size,
            modifiedAt: entry?.modified_at ?? null,
          }}
          access={access}
          onClose={() => setOpened(false)}
        />
      )}
    </div>
  );
}

function PresentedFileActions({
  access,
  name,
  onOpen,
}: {
  access: FileAccess;
  name: string;
  onOpen: () => void;
}) {
  const t = useTranslations("files");
  const tc = useTranslations("common");
  const { download, error } = useFileActions(access);
  return (
    <span className="flex shrink-0 items-center gap-1">
      {error !== null && <span className="text-destructive mr-1 text-xs">{error}</span>}
      <Button variant="ghost" size="sm" className="h-7 text-xs" onClick={onOpen}>
        {t("open")}
      </Button>
      <Button
        variant="outline"
        size="sm"
        className="h-7 text-xs"
        aria-label={tc("downloadNamed", { name })}
        onClick={download}
      >
        <Download className="h-3.5 w-3.5" />
        {t("download")}
      </Button>
    </span>
  );
}

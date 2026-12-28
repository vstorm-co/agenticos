"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { resolveFileKind, suffixOf } from "@/lib/file-kinds";
import {
  listedEntry,
  presentedFileAccess,
  presentedFileListing,
  type PresentedFile,
} from "@/lib/presented-file";

import { FileResultCard, type FilePanel } from "./file-result-card";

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
export function PresentedFileCard({
  file,
  live = false,
  panel,
}: {
  file: PresentedFile;
  live?: boolean;
  panel?: FilePanel | null;
}) {
  const t = useTranslations("files");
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
  const suffix = suffixOf(file.name);
  const place =
    file.origin.kind === "project"
      ? t("presented.inProject")
      : file.origin.kind === "task"
        ? t("presented.inTask")
        : t("presented.inWorkspace");

  return (
    <div data-testid="presented-file" aria-busy={checking}>
      <FileResultCard
        file={{
          name: file.name,
          path,
          size: entry?.size ?? file.size,
          modifiedAt: entry?.modified_at ?? null,
        }}
        panel={panel}
        access={unavailable || missing || checking ? null : presentedFileAccess(file, path)}
        checking={checking}
        missing={unavailable || missing}
        detail={
          unavailable
            ? t("presented.unavailable")
            : missing
              ? t("presented.missing", { place })
              : [t(`kinds.${resolveFileKind(file.name)}`), suffix.toUpperCase(), place]
                  .filter(Boolean)
                  .join(" · ")
        }
      />
    </div>
  );
}

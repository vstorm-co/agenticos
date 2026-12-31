"use client";

import { FilterChip } from "@/components/ui/filter-chip";
import { useEffect, useEffectEvent, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useLocale, useTranslations } from "next-intl";
import { AppIcon } from "@/components/icons/product-icons";
import { Download, FolderOpen, LayoutGrid, List, PanelRight } from "lucide-react";
import { toast } from "sonner";
import { WorkspaceReadNotice } from "./workspace-read-notice";

import Image from "next/image";
import { DocPeek, IconButton, TextPeek } from "@/components/ui";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { FileCard, FileIcon, PathTree } from "@/components/files";
import { useConversationWorkspace } from "@/hooks";
import { useChanged } from "@/hooks/use-changed";
import { useWorkOnStore } from "@/stores/work-on-store";
import { useShell } from "@/hooks/use-shell";
import { isDesktopShell } from "@/lib/desktop/shell";
import { useLocalWorkspace } from "@/hooks/use-desktop";
import { useFilePreviewStore } from "@/stores";
import { left } from "@/stores/file-preview-store";
import { attachmentAccess, getFileUrl } from "@/lib/file-api";
import { cn, formatBytes } from "@/lib/utils";
import { isRenderSafeImage } from "@/lib/file-kinds";
import { treeOf, type WorkspaceTreeNode } from "@/lib/workspace-tree";
import { suffixOf, resolveFileKind } from "@/lib/file-kinds";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import {
  downloadConversationFolder,
  workspaceFileAccess,
  type FileSource,
} from "@/lib/workspace-files";
import { workspaceOriginKey, type ConversationFile } from "@/lib/conversation-workspace-api";
import type { ChatMessageFile } from "@/types";
import { latestApps } from "./chat-apps";
import { ChatWorkspaceFrame } from "./chat-workspace-frame";
import { ChatWorkspaceBoundary, useRequiredChatWorkspace } from "./chat-workspace-context";
import { PanelRow, PanelRows, PanelSection } from "./chat-panel-parts";
import { PanelEmpty } from "./panel-empty";
import { WorkspaceFilePreview } from "./workspace-file-preview";

interface WorkspaceFilesProps {
  beforeFirstMessage?: boolean;
  overlay?: boolean;
  conversationId: string | null;
  /** Bumped when a turn ends, because a turn is what changes the files. */
  revision: number;
  /** Count only. Never use a default listing to read from a selected location. */
  defaultItems?: ConversationFile[];
  /**
   * What people attached to this conversation, newest last.
   *
   * Listed beside what the agent wrote because "Files" in a chat means the files in
   * that chat, and somebody who has just dragged in a CSV looks for it here. Passed
   * in rather than fetched: the messages already carry their attachments, both live
   * and after a reload, so a request would be asking for what is on screen.
   *
   * They are also *not* the same thing as the workspace's `/uploads` copy. An agent
   * with a workspace gets one written there and can open it; an agent without one
   * gets nothing, and before this the panel had nothing to show either.
   */
  attachments: ChatMessageFile[];
  /** The host for the panel toggle, floating in main chat or beside embedded controls. */
  buttonSlot: HTMLElement | null;
  /** What the panel is called, where nothing in it says whose it is. */
  title?: string;
  /** What stands over the files: who answers, its browser and computer, its sources. */
  overview?: ReactNode;
}

type Selection =
  | { kind: "workspace"; file: ConversationFile; source: FileSource }
  | { kind: "attachment"; file: ChatMessageFile };

/** Conversation files and attachments in the shared workspace, with an inline reader.
 *
 * Keep the owner label visible: an agent-scoped workspace is shared between chats.
 * The reader stays mounted when another tab is selected or the workspace closes.
 */
export function WorkspaceFiles(props: WorkspaceFilesProps) {
  return (
    <ChatWorkspaceBoundary conversationId={props.conversationId}>
      <Files {...props} />
    </ChatWorkspaceBoundary>
  );
}

function Files({
  conversationId,
  revision,
  defaultItems,
  attachments,
  buttonSlot,
  beforeFirstMessage = false,
  overlay = false,
  title,
  overview,
}: WorkspaceFilesProps) {
  const t = useTranslations("chat.files");
  const controls = useTranslations("chat.controls");
  const host = useRequiredChatWorkspace();
  const listedApps = useMemo(() => latestApps(host.apps), [host.apps]);
  const panel = useTranslations("chat.workspace");
  const locale = useLocale();
  const tools = useTranslations("chat.tools");
  // A chat working on this computer keeps its files in the folder there, which
  // only the desktop app can list (#2305); everywhere else it is the server's.
  const shell = useShell();
  const target = useWorkOnStore((state) => state.targetFor(conversationId));
  const localRoot =
    isDesktopShell(shell) && target !== null && !target.computer_grant ? target.folder : null;
  const output = host.filePanel?.current;
  const visible = host.activePanel === "files" && !beforeFirstMessage;
  const cloud = useConversationWorkspace(
    !beforeFirstMessage && localRoot === null ? conversationId : null,
    { originPicker: true, enabled: visible && !output },
  );
  const local = useLocalWorkspace(
    beforeFirstMessage ? null : localRoot,
    t("onThisComputer", { folder: localRoot?.split(/[\\/]/).filter(Boolean).at(-1) ?? "" }),
  );
  const { workspace, error, refresh } = localRoot === null ? cloud : local;
  const isLoading = localRoot === null && cloud.isLoading;
  const openAttachment = useFilePreviewStore((state) => state.open);
  const attachmentId = useFilePreviewStore((state) => state.openId);
  const attachmentRequest = useFilePreviewStore((state) => state.openRequest);
  const availableAttachments = useFilePreviewStore((state) => state.available);
  const closeAttachment = useFilePreviewStore((state) => state.close);
  const selectAttachment = useFilePreviewStore((state) => state.select);
  const [opened, setOpened] = useState(visible);
  if (visible && !opened) setOpened(true);
  const panelId = `${host.id}-panel-files`;
  const toggle = useRef<HTMLButtonElement>(null);
  const [reading, setReading] = useState<Selection | null>(null);
  // Tiles read best for the handful of files a chat makes; the tree, for a
  // workspace deep enough to need its folders.
  const [view, setView] = useState<"tiles" | "list">("tiles");
  const [previousLocation, setPreviousLocation] = useState({ conversationId, localRoot });
  if (
    previousLocation.conversationId !== conversationId ||
    previousLocation.localRoot !== localRoot
  ) {
    setPreviousLocation({ conversationId, localRoot });
    if (previousLocation.conversationId !== null || previousLocation.localRoot !== localRoot) {
      setReading(null);
    }
  }
  const source = useMemo<FileSource | null>(() => {
    if (localRoot !== null) return { kind: "local", root: localRoot };
    return cloud.source;
  }, [cloud.source, localRoot]);
  const sourceIdentity = JSON.stringify(
    localRoot === null ? cloud.contentKey : ["local", localRoot],
  );
  if (useChanged(sourceIdentity) && reading?.kind === "workspace") setReading(null);
  if (useChanged(output) && output && reading) setReading(null);
  const [consumedAttachment, setConsumedAttachment] = useState(-1);
  if (consumedAttachment !== attachmentRequest && attachmentId !== null) {
    const file = availableAttachments.find((one) => one.id === attachmentId);
    if (file) {
      setConsumedAttachment(attachmentRequest);
      setReading({ kind: "attachment", file });
    }
  }
  const [listed, setListed] = useState(availableAttachments);
  if (listed !== availableAttachments) {
    setListed(availableAttachments);
    // Taken back with its message while it was being read.
    if (reading?.kind === "attachment" && left(reading.file, listed, availableAttachments))
      setReading(null);
  }
  const showRequestedAttachment = useEffectEvent(() => {
    host.filePanel?.back();
    host.openPanel("files");
  });
  useEffect(() => {
    if (consumedAttachment !== -1) showRequestedAttachment();
  }, [consumedAttachment]);
  useEffect(() => {
    if (!visible) return;
    const dismiss = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      const target = event.target;
      if (target instanceof Element && target.closest('[role="menu"], [role="dialog"]')) return;
      event.preventDefault();
      host.close();
      toggle.current?.focus();
    };
    window.addEventListener("keydown", dismiss);
    return () => window.removeEventListener("keydown", dismiss);
  }, [visible, host.close]);
  const selected = useMemo(() => {
    if (output) return { ...output, key: JSON.stringify(output.access.textKey) };
    if (reading === null) return null;
    if (reading.kind === "attachment")
      return {
        key: reading.file.id,
        file: { name: reading.file.filename, mimeType: reading.file.mime_type },
        access: attachmentAccess(reading.file),
      };
    const file = reading.file;
    const access = workspaceFileAccess(reading.source, file.path);
    return {
      key: `${sourceIdentity}:${file.path}`,
      file: {
        name: file.path.split("/").filter(Boolean).pop() ?? file.path,
        path: file.path,
        size: file.size,
        modifiedAt: file.modified_at,
      },
      access:
        reading.source.kind === "local"
          ? access
          : {
              ...access,
              textKey: [...cloud.contentKey, "text", file.path],
              bytesKey: [...cloud.contentKey, "bytes", file.path],
            },
    };
  }, [reading, sourceIdentity, cloud.contentKey, output]);

  // Re-read when a turn ends rather than on a timer: the chat knows exactly when
  // the files could have changed, and a poll is wrong almost every time it fires.
  // Mounting and switching conversations already start the appropriate reads.
  const previous = useRef({ conversationId, revision });
  useEffect(() => {
    const changed =
      previous.current.conversationId === conversationId && previous.current.revision !== revision;
    previous.current = { conversationId, revision };
    if (changed) void refresh();
  }, [conversationId, revision, refresh]);

  // **Always drawn**, a new chat included, where the panel says what will land
  // in it. It used to wait
  // for the listing to report a workspace, and the reasoning was about flicker: a
  // workspace has no row until a turn flushes one, so the button appeared as the id
  // arrived, vanished when the listing said `none`, and came back when the turn
  // ended - three states in one turn for a panel whose job is to sit still.
  //
  // Hiding it fixed the flicker by making the panel unreachable exactly when
  // somebody wants it. A turn that writes a file and then parks for approval has
  // not flushed anything, so the strip was absent for the whole time the file was
  // the thing on screen; a page reload was the only way to get it back. The same
  // gap swallowed uploads, which are written into the workspace before the agent
  // has done anything at all.
  //
  // One icon answers "does this agent keep files" the moment somebody wonders. Flicker is solved where it belongs: the
  // count only appears once there is something to count, so the button itself never
  // changes shape.
  const items =
    !opened && !visible && localRoot === null && !beforeFirstMessage
      ? defaultItems
      : workspace?.items;

  // An attachment an agent *with* a workspace already holds is one file, not
  // two. `workspace_path` on the server names it from the first eight hex of the
  // file's id, so matching on that is exact rather than a guess about names - a
  // name match would collide the moment two people attach `report.csv`, which is
  // the case the id prefix exists to keep apart.
  //
  // Matched on the *last segment* rather than on a directory prefix: a listing
  // spells a path as the backend spells it - `./uploads/x` from a shell, `x`
  // from a glob, `/uploads/x` from a stored workspace - and a match anchored on
  // one of those showed the same file twice under the others (#1039).
  //
  // Every segment rather than only the last: an archive is unpacked into a folder
  // named the same way, `uploads/<eight hex>-repo/...`, so the folder is the copy.
  const { stored, fileCount, visibleBytes } = useMemo(() => {
    const stored = new Set<string>();
    let fileCount = 0;
    // bytes_total measures the quota, including reserved skill resources that
    // are never part of the listing. Only describe the files shown here.
    let visibleBytes = 0;
    for (const file of items ?? []) {
      if (!file.is_dir) {
        fileCount++;
        visibleBytes += file.size ?? 0;
      }
      for (const part of file.path.split("/")) {
        if (part[8] === "-") stored.add(part.slice(0, 8));
      }
    }
    return { stored, fileCount, visibleBytes };
  }, [items]);
  const unstored = attachments.filter(
    (file) => !stored.has(file.id.replaceAll("-", "").slice(0, 8)),
  );
  // Newest first, as the workspace's own files are: the last one sent is the one looked for.
  unstored.reverse();
  const sentNote = (file: ChatMessageFile) =>
    [
      file.sent?.by,
      file.sent?.at.toLocaleString(locale, {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      }),
    ]
      .filter(Boolean)
      .join(" · ");
  const count = fileCount + unstored.length;
  // A root entry alone has no row. Only the list view needs a sorted tree.
  const drawn = useMemo(
    () =>
      workspace?.items.some(
        (file) =>
          !(file.is_dir && file.path === "/workspace" && workspace.backend === "state") &&
          file.path.split("/").some((part) => part !== "" && part !== "."),
      ) ?? false,
    [workspace],
  );
  const empty =
    (view === "tiles" ? fileCount === 0 : !drawn) &&
    unstored.length === 0 &&
    listedApps.length === 0;
  const readIssue = error ?? workspace?.unreadable_reason ?? null;

  // Only for the server's workspace: the archive route is the conversation's, and a
  // folder on this computer is already a folder on this computer. Wherever the tree
  // is drawn, folders included: the server zips an empty folder as that folder.
  const tErrors = useTranslations("errors");
  const zipFolder =
    source?.kind === "conversation" && (workspace?.items.length ?? 0) > 0
      ? (folder: string) =>
          void downloadConversationFolder(source.id, folder).catch((err: unknown) =>
            // The server's refusal - a folder too large, one gone - says why in
            // its own words; anything else is the browser's, in English.
            toast.error(err instanceof ApiError ? getErrorMessage(err, tErrors) : t("zipFailed")),
          )
      : null;

  // Under an overview of everything else, files are listed once there are any: no line says
  // there are none, or that they are being read.
  const nothingToKeep =
    overview !== undefined &&
    (view === "tiles" ? fileCount === 0 : !drawn) &&
    readIssue === null &&
    !cloud.originUnavailable &&
    cloud.origins.length < 2;

  return (
    <>
      {buttonSlot &&
        createPortal(
          <button
            ref={toggle}
            type="button"
            data-tour="chat-workspace-open"
            disabled={beforeFirstMessage}
            aria-label={
              visible ? t("title") : count === 0 ? t("show") : t("showWithCount", { count })
            }
            aria-controls={panelId}
            aria-expanded={visible}
            title={
              beforeFirstMessage
                ? controls("afterFirstMessage")
                : visible
                  ? t("close")
                  : count === 0
                    ? t("show")
                    : t("showWithCount", { count })
            }
            onClick={() => {
              if (visible) host.close();
              else host.openPanel("files");
            }}
            className={cn(
              "pressable-icon text-muted-foreground hover:text-foreground hover:bg-accent/60 focus-visible:outline-ring relative inline-flex size-8 items-center justify-center rounded-lg transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-not-allowed disabled:opacity-35",
              visible && "bg-foreground/[0.06] text-foreground",
            )}
          >
            <PanelRight className="size-4" aria-hidden />
            {count > 0 && (
              <span className="bg-foreground text-background absolute -top-0.5 -right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-xs">
                {count}
              </span>
            )}
          </button>,
          buttonSlot,
        )}
      <ChatWorkspaceFrame
        panel="files"
        contained={overlay}
        label={overview === undefined ? undefined : panel("title")}
        title={title}
        header={selected === null}
        narrow={overview !== undefined && selected === null && !host.room}
      >
        {opened ? (
          <>
            {selected !== null && (
              <WorkspaceFilePreview
                key={selected.key}
                file={selected.file}
                access={selected.access}
                navigation={
                  output
                    ? host.filePanel?.navigation
                    : reading?.kind === "attachment"
                      ? {
                          names: availableAttachments.map((file) => file.filename),
                          index: availableAttachments.findIndex(
                            (file) => file.id === reading.file.id,
                          ),
                          onSelect: selectAttachment,
                        }
                      : undefined
                }
                location={
                  output || !reading
                    ? undefined
                    : reading.kind === "workspace"
                      ? workspace?.owner_label
                      : sentNote(reading.file)
                }
                onClose={() => {
                  host.close();
                  toggle.current?.focus();
                }}
                onBack={() => {
                  host.filePanel?.back();
                  setReading(null);
                  closeAttachment();
                }}
              />
            )}
            <div
              hidden={selected !== null}
              data-tour="chat-workspace-tabs"
              className="min-h-0 flex-1 space-y-6 overflow-y-auto px-4 pt-4 pb-6"
            >
              {overview}
              {conversationId === null && (
                <p className="text-muted-foreground text-xs">{t("beforeStart")}</p>
              )}

              {listedApps.length > 0 && (
                <PanelSection title={panel("apps")}>
                  <PanelRows>
                    {listedApps.map((app) => (
                      <PanelRow
                        key={app.id}
                        mark={<AppIcon aria-hidden />}
                        name={app.published?.title || panel("writing")}
                        note={
                          app.published &&
                          tools("artifactVersion", { version: app.published.version })
                        }
                        onOpen={() => host.showApp(app.id)}
                      />
                    ))}
                  </PanelRows>
                </PanelSection>
              )}
              {!nothingToKeep && (
                <PanelSection
                  title={t("title")}
                  actions={
                    <>
                      <div className="text-muted-foreground flex min-w-0 items-center gap-1 text-xs">
                        {localRoot === null &&
                        (cloud.origins.length > 1 ||
                          (cloud.origins.length > 0 && cloud.originUnavailable)) ? (
                          <Select
                            value={
                              cloud.selectedOrigin ? workspaceOriginKey(cloud.selectedOrigin) : ""
                            }
                            onValueChange={(key) => {
                              setReading(null);
                              cloud.selectOrigin(key);
                            }}
                          >
                            <SelectTrigger
                              aria-label={t("fileLocation")}
                              className="text-muted-foreground hover:text-foreground hover:bg-foreground/5 h-7 min-h-7 w-fit min-w-0 gap-1 border-0 bg-transparent px-1 text-xs shadow-none dark:bg-transparent [&>span]:truncate"
                            >
                              <SelectValue placeholder={t("chooseLocation")} />
                            </SelectTrigger>
                            <SelectContent>
                              {cloud.origins.map((origin) => (
                                <SelectItem
                                  key={workspaceOriginKey(origin)}
                                  value={workspaceOriginKey(origin)}
                                >
                                  {t(
                                    origin.kind === "agent" ? "agentLocation" : "projectLocation",
                                    {
                                      name: origin.owner_label,
                                    },
                                  )}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        ) : (
                          workspace !== null &&
                          workspace.backend !== "none" && (
                            <span className="truncate">{workspace.owner_label}</span>
                          )
                        )}
                        {workspace?.backend === "state" && visibleBytes > 0 && (
                          <span className="shrink-0">
                            · {t("storedSuffix", { size: formatBytes(visibleBytes) })}
                          </span>
                        )}
                      </div>
                      {drawn && (
                        <IconButton
                          className="size-8 shrink-0"
                          aria-label={t(view === "tiles" ? "showList" : "showTiles")}
                          title={t(view === "tiles" ? "showList" : "showTiles")}
                          onClick={() => setView(view === "tiles" ? "list" : "tiles")}
                        >
                          {view === "tiles" ? <List /> : <LayoutGrid />}
                        </IconButton>
                      )}
                      {zipFolder && (
                        <IconButton
                          className="size-8 shrink-0"
                          aria-label={t("downloadAll")}
                          title={t("downloadAll")}
                          onClick={() => zipFolder("")}
                        >
                          <Download />
                        </IconButton>
                      )}
                    </>
                  }
                >
                  {isLoading && <p className="text-muted-foreground text-xs">{t("loading")}</p>}
                  {localRoot === null && cloud.originUnavailable && error === null && (
                    <div className="space-y-2 text-xs">
                      <p>{t("locationUnavailable")}</p>
                      <button
                        type="button"
                        className="underline underline-offset-4"
                        onClick={() => void refresh()}
                      >
                        {t("retry")}
                      </button>
                    </div>
                  )}
                  {localRoot === null && cloud.originsTruncated && (
                    <p className="text-muted-foreground text-xs">{t("locationsTruncated")}</p>
                  )}
                  {workspace?.truncated && (
                    <p className="text-muted-foreground text-xs">{t("filesTruncated")}</p>
                  )}
                  {readIssue !== null && (
                    <WorkspaceReadNotice
                      detail={readIssue}
                      code={error === null ? workspace?.unreadable_code : undefined}
                      onRetry={refresh}
                      cloud={localRoot === null}
                      failed={error !== null}
                    />
                  )}

                  {/* Two different answers, and they were one. "Nothing yet" is right for a
          workspace that is empty; for an agent that has none it describes a wait
          that will never end, since no turn is going to put a file there. */}
                  {workspace !== null &&
                    workspace.unreadable_reason == null &&
                    empty &&
                    (host.room ? (
                      <PanelEmpty icon={FolderOpen} title={t("roomEmptyTitle")}>
                        {t("roomEmpty")}
                      </PanelEmpty>
                    ) : (
                      <p className="text-muted-foreground px-1 text-xs">
                        {workspace.backend === "none" ? t("noWorkspace") : t("empty")}
                      </p>
                    ))}

                  {/* Full-width chips leave room for names in this narrow panel. */}
                  {fileCount > 0 && view === "tiles" && (
                    <WorkspaceTiles
                      key={sourceIdentity}
                      files={workspace?.items ?? []}
                      onOpen={(file) => {
                        closeAttachment();
                        if (source) setReading({ kind: "workspace", file, source });
                      }}
                    />
                  )}
                  {drawn && view === "list" && (
                    <WorkspaceTree
                      key={sourceIdentity}
                      files={workspace?.items ?? []}
                      onOpen={(file) => {
                        closeAttachment();
                        if (source) setReading({ kind: "workspace", file, source });
                      }}
                      onZipFolder={zipFolder}
                    />
                  )}
                </PanelSection>
              )}

              {/* What people attached and the agent has no copy of. Its own group, under its
          own heading, because where a file came from changes what it means: the agent
          wrote the ones above and can read them back, while these are only in the
          chat - so an agent with no workspace can be *shown* one and cannot open it.
          Opened through the shared preview panel, which is what the attachment chips
          on the messages already use, rather than the workspace viewer that would
          have nothing to read. */}
              {unstored.length > 0 && (
                <PanelSection title={t("attached")}>
                  <ul className="space-y-2">
                    {unstored.map((file) => (
                      <li key={file.id}>
                        <FileCard
                          compact
                          name={file.filename}
                          mimeType={file.mime_type}
                          // An attachment is behind the same authenticated address the
                          // viewer reads it from, so the card can draw the picture rather
                          // than a grey glyph standing in for one. Nothing is fetched here
                          // - the browser loads what an `img` points at, and a chat holds
                          // a handful of attachments rather than a listing. Only a
                          // render-safe type: a TIFF is an `image` kind no browser draws, so
                          // it gets its glyph rather than a broken thumbnail (#1591).
                          imageUrl={isRenderSafeImage(file.mime_type) ? getFileUrl(file.id) : null}
                          note={sentNote(file)}
                          onOpen={() => openAttachment(file)}
                          className="w-full"
                        />
                      </li>
                    ))}
                  </ul>
                </PanelSection>
              )}
            </div>
          </>
        ) : null}
      </ChatWorkspaceFrame>
    </>
  );
}

/** Where a file sits: its top folder, or "" at the workspace's root. */
function topFolder(path: string): string {
  const parts = path.split("/").filter(Boolean);
  return parts.length > 1 ? parts[0]! : "";
}

/**
 * The workspace's files as tiles, newest work first as the agent left it, with
 * a chip per top folder to narrow them. Every file, however deep, is one tile;
 * the list view keeps the folders.
 */
function WorkspaceTiles({
  files,
  onOpen,
}: {
  files: ConversationFile[];
  onOpen: (file: ConversationFile) => void;
}) {
  const t = useTranslations("chat.files");
  const tFiles = useTranslations("files");
  const locale = useLocale();
  const [folder, setFolder] = useState<string | null>(null);
  const stored = files.filter((file) => !file.is_dir);
  const folders = [...new Set(stored.map((file) => topFolder(file.path)))].filter(Boolean).sort();
  const shown = folder === null ? stored : stored.filter((file) => topFolder(file.path) === folder);
  const nameOf = (file: ConversationFile) =>
    file.path.split("/").filter(Boolean).pop() ?? file.path;
  return (
    <div className="@container/tiles space-y-3" data-workspace-tiles>
      {folders.length > 1 && (
        <div
          role="group"
          aria-label={t("fileLocation")}
          data-view-switch
          className="flex flex-wrap gap-2"
        >
          {[null, ...folders].map((one) => (
            <FilterChip key={one ?? ""} active={folder === one} onClick={() => setFolder(one)}>
              {one ?? t("allFolders")}
            </FilterChip>
          ))}
        </div>
      )}
      <ul className="grid grid-cols-2 gap-2 @min-[420px]/tiles:grid-cols-3">
        {shown.map((file) => {
          const name = nameOf(file);
          return (
            <li key={file.path}>
              <button
                type="button"
                title={file.path}
                onClick={() => onOpen(file)}
                className="hover:border-foreground/25 focus-visible:ring-ring flex w-full flex-col overflow-hidden rounded-xl border text-left transition-colors focus-visible:ring-2 focus-visible:outline-none"
              >
                <WorkspaceTilePeek file={file} name={name} />
                <span className="flex min-w-0 flex-col px-3 py-2">
                  <span className="truncate text-xs font-medium">{name}</span>
                  <span className="text-muted-foreground truncate text-xs">
                    {[
                      suffixOf(name).toUpperCase() || tFiles(`kinds.${resolveFileKind(name)}`),
                      file.size == null ? null : formatBytes(file.size),
                      file.modified_at &&
                        new Date(file.modified_at).toLocaleDateString(locale, {
                          day: "numeric",
                          month: "short",
                        }),
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** A tile's look at its file: the picture, the first lines, or its kind's glyph. */
function WorkspaceTilePeek({ file, name }: { file: ConversationFile; name: string }) {
  const thumbnail = resolveFileKind(name) === "image" ? file.thumbnail : null;
  return (
    <DocPeek className="h-20" paperClassName={thumbnail !== null ? "p-0" : undefined}>
      {thumbnail !== null ? (
        <span className="bg-muted relative block h-full w-full">
          <Image src={thumbnail} alt="" fill className="object-cover" unoptimized />
        </span>
      ) : file.preview ? (
        <TextPeek source={file.preview} format={suffixOf(name) === "md" ? "markdown" : "plain"} />
      ) : (
        <span className="flex h-full items-center justify-center">
          <FileIcon name={name} className="text-muted-foreground size-6" />
        </span>
      )}
    </DocPeek>
  );
}

function WorkspaceTree({
  files,
  onOpen,
  onZipFolder,
}: {
  files: ConversationFile[];
  onOpen: (file: ConversationFile) => void;
  /** Download one folder as a `.zip`, where the workspace has a route for it. */
  onZipFolder: ((path: string) => void) | null;
}) {
  const t = useTranslations("chat.files");
  const tFiles = useTranslations("files");
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const nodes = useMemo(() => treeOf(files), [files]);
  const open = new Set<string>();
  const visit = (items: WorkspaceTreeNode<ConversationFile>[]) => {
    for (const node of items)
      if (node.isDir) {
        if (!collapsed.has(node.path)) open.add(node.path);
        visit(node.children);
      }
  };
  visit(nodes);
  return (
    <PathTree
      nodes={nodes}
      label={t("title")}
      selectedPath={null}
      openPaths={open}
      onToggleFolder={(path) =>
        setCollapsed((previous) => {
          const next = new Set(previous);
          if (next.has(path)) next.delete(path);
          else next.add(path);
          return next;
        })
      }
      onSelect={(node) => {
        if (node.file) onOpen(node.file);
      }}
      renderFolderMeta={
        onZipFolder
          ? (node) => (
              <button
                type="button"
                aria-label={t("downloadFolder", { name: node.label })}
                title={t("downloadFolder", { name: node.label })}
                onClick={() => onZipFolder(node.path)}
                className="text-muted-foreground hover:text-foreground hover:bg-foreground/5 touch-hit mr-1 flex size-7 shrink-0 items-center justify-center rounded-md focus-visible:outline-offset-[-2px]"
              >
                <Download className="h-3.5 w-3.5" aria-hidden />
              </button>
            )
          : undefined
      }
      renderFile={(node) => (
        <>
          <FileIcon name={node.label} className="text-muted-foreground size-4 shrink-0" />
          <span className="min-w-0">
            <span className="block truncate text-xs font-medium">{node.label}</span>
            <span className="text-muted-foreground block text-xs">
              {[
                suffixOf(node.label).toUpperCase() ||
                  tFiles(`kinds.${resolveFileKind(node.label)}`),
                node.file?.size == null ? null : formatBytes(node.file.size),
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </span>
        </>
      )}
    />
  );
}

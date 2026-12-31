"use client";

import { SEGMENTED_CLASS, segment } from "@/components/dashboard/segmented";
import { Spinner } from "@/components/ui/spinner";
import {
  Fragment,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
  type DragEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import {
  AlertTriangle,
  ArrowLeft,
  ChevronRight,
  Download,
  Folder,
  FolderInput,
  Info,
  Search,
  Trash2,
} from "lucide-react";

import {
  ProjectEntryActions,
  PROJECT_PATH_DRAG,
} from "@/components/projects/project-entry-actions";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { FileContent, FileIcon, PathTree } from "@/components/files";
import { toast } from "sonner";
import { readProjectDrop, type ProjectUpload } from "@/lib/project-drop";
import {
  Badge,
  BlankPeek,
  Button,
  Checkbox,
  DocPeek,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  Input,
  Skeleton,
} from "@/components/ui";
import { treeOf, type WorkspaceTreeNode } from "@/lib/workspace-tree";
import { hasSourceView, readsAsText, resolveFileKind } from "@/lib/file-kinds";
import { useWorkspaceFiles } from "@/hooks";
import { useWorkspaceFullscreen } from "@/hooks/use-workspace-fullscreen";
import { cn, formatBytes } from "@/lib/utils";
import { workspaceFileAccess, type FileSource } from "@/lib/workspace-files";
import type { WorkspaceFile, WorkspaceFiles } from "@/lib/sandbox-workspaces-api";
import { useTranslations } from "next-intl";
import dynamic from "next/dynamic";
import { FULLSCREEN_SAFE } from "@/lib/safe-area";

const WorkspaceGraph = dynamic(() =>
  import("./workspace-graph").then((module) => module.WorkspaceGraph),
);

/** Reserve the action column so revealing controls never shifts or truncates the name. */
const FILE_ACTIONS_CLASS =
  "pointer-events-none flex w-16 touch:w-24 shrink-0 items-center justify-end gap-1 opacity-0 transition-opacity duration-[var(--duration-fast)] group-hover/file:pointer-events-auto group-hover/file:opacity-100 group-focus-within/file:pointer-events-auto group-focus-within/file:opacity-100 touch:pointer-events-auto touch:opacity-100";
const PROJECT_FILE_ACTIONS = "max-sm:w-auto touch:max-sm:w-auto";
const FILE_NAME = "min-w-0 flex-1 truncate text-sm";
const PROJECT_FILE_NAME = "max-sm:line-clamp-2 max-sm:wrap-anywhere max-sm:whitespace-normal";

interface WorkspaceExplorerProps {
  workspaceId: string;
}

export type FolderState = [Set<string> | null, Dispatch<SetStateAction<Set<string> | null>>];

interface FileExplorerProps {
  folders?: FolderState;
  source: FileSource;
  files: WorkspaceFiles | null;
  isLoading: boolean;
  error: string | null;
  /** Controls above the panes - a project's upload and new-folder buttons. */
  toolbar?: ReactNode;
  /** The page's heading, when the controls stand there instead of over the panes. */
  actionsSlot?: HTMLElement | null;
  /** Offered on every file and folder when given; a workspace an agent keeps has none. */
  onRemove?: (path: string) => void;
  /** Everything ticked at once. */
  onRemoveMany?: (paths: string[]) => void;
  onMove?: (source: string, destination: string) => Promise<void>;
  onUpload?: (files: ProjectUpload[], folder: string) => void;
  renderEditor?: (path: string) => ReactNode;
}

/** The path's segments, without the empties a leading slash produces. */
function segments(path: string): string[] {
  return path.split("/").filter(Boolean);
}

function moveDestination(origin: string, folder: string): string | null {
  const from = segments(origin).join("/");
  const destination = [...segments(folder), segments(origin).at(-1)].filter(Boolean).join("/");
  return !from || destination === from || destination.startsWith(from + "/") ? null : destination;
}

/**
 * One entry of the tree, with whatever sits inside it.
 *
 * `PathTreeNode` plus the listing's own row: `label` and `path` are what the
 * shared tree reads, `file` is what this surface's rows render - a size and a
 * download, which a skill's file has neither of.
 */
type TreeNode = WorkspaceTreeNode<WorkspaceFile>;
export { treeOf } from "@/lib/workspace-tree";

/** How many files a tree holds, for deciding whether to open all of it. */
function countFiles(nodes: TreeNode[]): number {
  return nodes.reduce((total, node) => total + (node.isDir ? countFiles(node.children) : 1), 0);
}

/**
 * Every folder in a tree small enough to show whole.
 *
 * A workspace nests three deep at most and usually holds a handful of files, so a
 * tree that starts closed hides the only thing on the page - which is what the
 * drill-down did: `uploads` was one click away from being the only visible row.
 * Past the ceiling the top level alone opens, because a thousand rows rendered at
 * once is a different failure.
 */
const OPEN_ALL_UP_TO = 200;

function initiallyOpen(nodes: TreeNode[], project: boolean): Set<string> {
  const open = new Set<string>();
  const walk = (items: TreeNode[], deep: boolean) => {
    for (const node of items) {
      if (!node.isDir) continue;
      // Chat attachments can fill the project tree before a reader opens any files.
      if (project && node.path === "uploads") continue;
      open.add(node.path);
      if (deep) walk(node.children, deep);
    }
  };
  walk(nodes, countFiles(nodes) <= OPEN_ALL_UP_TO);
  return open;
}

/**
 * The files of one workspace, folder by folder.
 *
 * A page rather than a row that expands, because a workspace with a `skills/`
 * directory and a couple of reports is a tree, and a flat list of every path inside
 * a table cell is not something anybody can navigate.
 *
 * Search is over the whole tree and not the current folder: "where is that CSV" is
 * the question somebody opens this to answer, and making them walk the folders to
 * ask it would be the same failure the flat list has in the other direction. It
 * matches on the path, so a folder name narrows to its contents for free.
 *
 * **Two panes, the shape the skills editor uses.** Opening a file used to raise the
 * shared dialog over the tree, which is right for a file reached from anywhere and
 * wrong here: reading a workspace means reading several files in turn, and a modal
 * closes the list every time. The tree stays on the left and the file renders
 * beside it, so moving between two files is one click rather than three (#1039).
 * `FileViewer` is still what the flat "all files" list opens - there, one file
 * *is* the whole errand.
 */
export function WorkspaceExplorer({ workspaceId }: WorkspaceExplorerProps) {
  const listing = useWorkspaceFiles(workspaceId);
  const source = useMemo<FileSource>(() => ({ kind: "workspace", id: workspaceId }), [workspaceId]);
  return <FileExplorer source={source} {...listing} />;
}

/**
 * The tree-and-reader any set of workspace files is browsed in - one agent's
 * workspace on Documents, a project's container on its page.
 */
export function FileExplorer({
  source,
  files,
  isLoading,
  error,
  toolbar,
  actionsSlot = null,
  onRemove,
  onRemoveMany,
  onMove,
  onUpload,
  renderEditor,
  folders: folderState,
}: FileExplorerProps) {
  const t = useTranslations("sandboxes.workspaces");
  const tc = useTranslations("common");
  const ts = useTranslations("states");
  const tg = useTranslations("wikiGraph");
  const tf = useTranslations("files");
  const tm = useTranslations("projects.fileManager");
  const phone = usePhoneLayout();
  const [graphView, setGraphView] = useState(false);
  const {
    ref: readerRef,
    expanded: readerExpanded,
    toggle: toggleReader,
  } = useWorkspaceFullscreen();
  // Which folders are open, by path. A set rather than a prefix: the tree shows
  // every level at once, so "where am I" is not a single place any more.
  const [query, setQuery] = useState("");
  // A path rather than the row: the listing is refetched, and a held row would go
  // on rendering a file that has been overwritten since.
  const [selected, setSelected] = useState<string | null>(null);
  // The folder the reading pane lists while no file is open, "" for the top,
  // once somebody clicks the top of the tree: a pane saying "pick a file" beside
  // the folder they had just clicked showed nothing of what they asked to see.
  const [folder, setFolder] = useState<string | null>(null);
  const [asSource, setAsSource] = useState(false);
  // Every file opens on its preview. Held across a selection, having looked at
  // one page's markup opened every file after it as markup too.
  const choose = (path: string) => {
    setSelected(path);
    setAsSource(false);
    if (!readerExpanded && window.matchMedia("(max-width: 767px)").matches) toggleReader();
  };
  // Above the search, not inside the tree: searching replaces the tree with a
  // flat list, so folds kept in the tree would be discarded and reset every time
  // the box was cleared. `null` until the reader touches a folder, so the first
  // render already shows what `initiallyOpen` wants rather than opening it a
  // frame later.
  const localFolders = useState<Set<string> | null>(null);
  const [open, setOpen] = folderState ?? localFolders;

  // Memoised, because it is the dependency of the two memos below: `?? []` builds a
  // fresh array on every render, which would recompute both of them every time.
  const all = useMemo(() => files?.items ?? [], [files]);
  const searching = query.trim() !== "";
  const matches = useMemo(
    () =>
      all
        .filter(
          (file) => !file.is_dir && file.path.toLowerCase().includes(query.trim().toLowerCase()),
        )
        .sort((left, right) => left.path.localeCompare(right.path)),
    [all, query],
  );
  const tree = useMemo(() => treeOf(all), [all]);
  const opened = useMemo(
    () => open ?? (phone ? new Set<string>() : initiallyOpen(tree, source.kind === "project")),
    [open, phone, tree, source.kind],
  );
  const [dropTarget, setDropTarget] = useState<string | null>(null);
  const draggedPath = useRef<string | null>(null);
  const [checked, setChecked] = useState(new Set<string>());
  const pending = useRef(new Set<string>());
  const [moving, setMoving] = useState(new Set<string>());
  const paths = matches.map((file) => file.path);
  const selection = paths.filter((path) => checked.has(path));
  const sourcesFor = (path: string) => (checked.has(path) ? selection : [path]);
  const renderCheckbox = (path: string) => (
    <Checkbox
      aria-label={tf("selectNamed", { name: path })}
      checked={checked.has(path)}
      disabled={moving.has(path)}
      onCheckedChange={(value) =>
        setChecked((previous) => {
          const next = new Set(previous);
          if (value) next.add(path);
          else next.delete(path);
          return next;
        })
      }
    />
  );
  useEffect(() => {
    if (!dropTarget || opened.has(dropTarget)) return;
    const timer = setTimeout(() => setOpen(new Set([...opened, dropTarget])), 600);
    return () => clearTimeout(timer);
  }, [dropTarget, opened, setOpen]);

  const leaveTarget = (event: DragEvent<HTMLElement>) => {
    if (event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget))
      return;
    if (event.relatedTarget === null) {
      const rect = event.currentTarget.getBoundingClientRect();
      if (
        event.clientX >= rect.left &&
        event.clientX < rect.right &&
        event.clientY >= rect.top &&
        event.clientY < rect.bottom
      )
        return;
    }
    setDropTarget(null);
  };
  const hoverTarget = (event: DragEvent<HTMLElement>, folder: string) => {
    if (!event.dataTransfer) return;
    const internal = onMove && event.dataTransfer.types.includes(PROJECT_PATH_DRAG);
    const external = onUpload && event.dataTransfer.types.includes("Files");
    if (!internal && !external) return;
    const origin = draggedPath.current;
    if (
      internal &&
      origin &&
      sourcesFor(origin).every((path) => moveDestination(path, folder) === null)
    ) {
      event.stopPropagation();
      event.dataTransfer.dropEffect = "none";
      setDropTarget(null);
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    event.dataTransfer.dropEffect = external ? "copy" : "move";
    setDropTarget(folder);
  };
  const folders: string[] = [];
  const walkFolders = (nodes: TreeNode[]) => {
    for (const node of nodes)
      if (node.isDir) {
        folders.push(node.path);
        walkFolders(node.children);
      }
  };
  walkFolders(tree);
  async function moveEntry(origin: string, destination: string) {
    if (!onMove || pending.current.has(origin)) return;
    pending.current.add(origin);
    setMoving(new Set(pending.current));
    try {
      await onMove(origin, destination);
      const from = segments(origin).join("/");
      const remap = (path: string) => {
        const current = segments(path).join("/");
        return current === from || current.startsWith(from + "/")
          ? destination + current.slice(from.length)
          : path;
      };
      // A newer preview or folder toggle wins while this request is in flight.
      setSelected((current) => current && remap(current));
      setFolder((current) => current && remap(current));
      setChecked((previous) => new Set([...previous].filter((path) => remap(path) === path)));
      setOpen((previous) => {
        const next = new Set(Array.from(previous ?? opened, remap));
        const parts = segments(destination);
        for (let i = 1; i < parts.length; i++) next.add(parts.slice(0, i).join("/"));
        return next;
      });
    } finally {
      pending.current.delete(origin);
      setMoving(new Set(pending.current));
    }
  }

  function moveTo(origins: string[], folder: string) {
    for (const origin of origins) {
      const destination = moveDestination(origin, folder);
      if (destination === null) continue;
      // The project's mutation scope serializes writes. Each failure leaves its
      // source checked so the reader can choose another destination for it.
      void moveEntry(origin, destination).catch(() => {
        /* Mutation owns the error toast. */
      });
    }
  }

  const dropIn = (event: DragEvent<HTMLElement>, folder: string) => {
    if (!event.dataTransfer) return;
    if (onUpload && event.dataTransfer.types.includes("Files")) {
      event.preventDefault();
      event.stopPropagation();
      setDropTarget(null);
      void readProjectDrop(
        event.dataTransfer,
        (files) => onUpload(files, folder),
        () => toast.error(tm("folderReadFailed")),
      );
      return;
    }
    if (!onMove || !event.dataTransfer.types.includes(PROJECT_PATH_DRAG)) return;
    event.preventDefault();
    event.stopPropagation();
    setDropTarget(null);
    const origin = event.dataTransfer.getData(PROJECT_PATH_DRAG);
    moveTo(sourcesFor(origin), folder);
  };
  const renderEntryActions = (path: string, isDir: boolean) =>
    moving.has(path) ? (
      <Spinner className="size-4" aria-hidden />
    ) : onMove ? (
      <ProjectEntryActions
        path={path}
        folders={folders}
        onMove={moveEntry}
        onRemove={onRemove}
        onDownload={
          isDir || source.kind !== "project"
            ? undefined
            : () => void workspaceFileAccess(source, path).download()
        }
      />
    ) : null;

  const chosen =
    selected === null
      ? null
      : (all.find((file) => segments(file.path).join("/") === segments(selected).join("/")) ??
        null);
  if (readerExpanded && (chosen === null || (!isLoading && error !== null))) toggleReader();

  if (!isLoading && error !== null)
    return (
      <div className="text-destructive-ink flex items-start gap-2 text-sm">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
        <p>{error}</p>
      </div>
    );

  const kind = chosen === null ? null : resolveFileKind(chosen.path);
  const graphSwitch = (
    <div
      role="group"
      aria-label={tg("views")}
      className={SEGMENTED_CLASS}
      data-tour="workspace-graph"
      data-view-switch
    >
      {([false, true] as const).map((graph) => (
        <button
          key={String(graph)}
          type="button"
          aria-pressed={graphView === graph}
          className={segment(graphView === graph)}
          onClick={() => setGraphView(graph)}
        >
          {tg(graph ? "graphView" : "listView")}
        </button>
      ))}
    </div>
  );

  return (
    // A column that fills what the page gives it: the two panes were 300 px tall
    // under 600 px of empty page, because `min-h-[24rem]` was the only height in
    // the chain and nothing above it passed one down.
    <div className="flex min-h-0 flex-1 flex-col gap-4" aria-busy={isLoading}>
      {isLoading && (
        <span role="status" className="sr-only">
          {ts("loading")}
        </span>
      )}
      {/* Whose files these are and what holds them, on the page rather than only in
          the table that linked here. Under `agent` scope one workspace is shared by
          everybody who talks to that agent, so somebody opens this and finds a file
          they never created - and a tree of paths with no statement of who can see
          them is the wrong thing to hand somebody auditing it. */}
      {isLoading ? (
        <Skeleton className="h-8 w-64 max-w-full" />
      ) : (
        files !== null && (
          <div className="text-muted-foreground flex flex-wrap items-center gap-2 text-xs empty:hidden">
            {actionsSlot === null && toolbar}
            {moving.size > 0 && (
              <span role="status" className="inline-flex items-center gap-1">
                <Spinner className="size-3" aria-hidden />
                {tm("moving", { count: moving.size })}
              </span>
            )}
            {(actionsSlot === null || phone) && graphSwitch}
            {source.kind !== "project" && (
              <>
                <Badge variant="outline">
                  {files.backend === "state" ? t("stored") : t("container")}
                </Badge>
                <span>{files.owner_label}</span>
              </>
            )}
            {source.kind !== "project" && files.backend === "state" && files.bytes_total > 0 && (
              <span>{t("bytesStored", { size: formatBytes(files.bytes_total) })}</span>
            )}
          </div>
        )
      )}

      {actionsSlot !== null &&
        files !== null &&
        createPortal(
          <>
            {!phone && graphSwitch}
            {toolbar}
          </>,
          actionsSlot,
        )}

      {files?.unreadable_reason != null && (
        <div className="text-muted-foreground flex items-start gap-2 text-xs">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
          <p>{files.unreadable_reason}</p>
        </div>
      )}

      {/* Said, because the alternative is a tree that looks like the whole
          workspace. An agent that ran an install or cloned a repository has more
          than this listing walks, and a count of what is on screen would then be
          the wrong answer to "what is it keeping". */}
      {files?.truncated === true && (
        <div className="text-muted-foreground flex items-start gap-2 text-xs">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
          <p>{t("listingTruncated")}</p>
        </div>
      )}

      {/* The tree beside the file rather than a dialog over it. Stacked below `lg`,
          where two columns would each be too narrow to read a path in. */}
      {/* `min-h-0` on both the grid and its children, or a flex child's default
          minimum is its content and the panes grow the page instead of scrolling. */}
      {graphView ? (
        <WorkspaceGraph key={JSON.stringify(source)} source={source} renderEditor={renderEditor} />
      ) : (
        <div
          role="presentation"
          onDragOver={(event) => hoverTarget(event, "")}
          onDragLeave={(event) => {
            if (dropTarget === "" || event.target === event.currentTarget) leaveTarget(event);
          }}
          onDrop={(event) => dropIn(event, "")}
          className="grid min-h-0 flex-1 gap-4 lg:grid-cols-[20rem_1fr]"
        >
          <div
            className={cn(
              "border-border bg-card flex min-h-0 min-w-0 flex-col gap-1 overflow-y-auto rounded-xl border px-2 pb-2",
              chosen !== null && "hidden lg:flex",
            )}
          >
            <div className="bg-card border-border sticky top-0 z-10 shrink-0 space-y-1 border-b pt-2 pb-1">
              <div className="relative">
                <Search
                  className="text-muted-foreground absolute top-1/2 left-2 h-3.5 w-3.5 -translate-y-1/2"
                  aria-hidden
                />
                <Input
                  disabled={isLoading}
                  value={query}
                  aria-label={t("searchLabel")}
                  placeholder={t("searchPlaceholder")}
                  onChange={(event) => {
                    setQuery(event.target.value);
                    setChecked(new Set());
                  }}
                  className="border-border bg-background/50 touch:min-h-11 h-8 rounded-lg pl-7 text-base md:text-sm"
                />
              </div>

              {(onMove || onUpload) && (
                <div
                  role="group"
                  aria-label={tc("filesRoot")}
                  className={cn(
                    "text-muted-foreground flex min-h-8 items-center gap-2 rounded-md ps-2 pe-1 text-xs",
                    dropTarget === "" && "bg-accent text-foreground ring-border ring-1",
                  )}
                >
                  {onMove && paths.length > 0 && (
                    <Checkbox
                      aria-label={tf("selectAll")}
                      title={tf("selectAll")}
                      checked={
                        selection.length === paths.length ||
                        (selection.length > 0 && "indeterminate")
                      }
                      onCheckedChange={(value) => setChecked(new Set(value ? paths : []))}
                    />
                  )}
                  {selection.length === 0 || dropTarget === "" ? (
                    <button
                      type="button"
                      onClick={() => {
                        setSelected(null);
                        setFolder("");
                      }}
                      className="hover:text-foreground touch:min-h-11 flex min-h-8 min-w-0 flex-1 items-center gap-2 rounded-md pe-1 text-start font-medium"
                    >
                      <span className="truncate">{tc("filesRoot")}</span>
                      {paths.length > 0 && (
                        <span aria-hidden className="ms-auto font-normal tabular-nums">
                          {paths.length}
                        </span>
                      )}
                    </button>
                  ) : (
                    <>
                      <span role="status" className="min-w-0 truncate font-medium tabular-nums">
                        {tf("selectedCount", { count: selection.length })}
                      </span>
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button
                            size="sm"
                            variant="outline"
                            className="ms-auto h-7 min-w-0 gap-2 px-2 text-xs"
                            disabled={selection.every((path) => moving.has(path))}
                          >
                            <FolderInput aria-hidden className="size-3.5" />
                            <span className="truncate">{tm("move")}</span>
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent
                          data-phone-actions
                          align="end"
                          className="max-h-72 max-w-72 overflow-y-auto"
                        >
                          {["", ...folders].map((target) => (
                            <DropdownMenuItem
                              key={target}
                              disabled={selection.every(
                                (path) =>
                                  moving.has(path) || moveDestination(path, target) === null,
                              )}
                              onSelect={() => moveTo(selection, target)}
                            >
                              <Folder className="size-4 shrink-0" aria-hidden />
                              <span className="truncate" title={target}>
                                {target || tm("root")}
                              </span>
                            </DropdownMenuItem>
                          ))}
                        </DropdownMenuContent>
                      </DropdownMenu>
                      {onRemoveMany && (
                        <Button
                          size="icon-sm"
                          variant="ghost"
                          aria-label={tc("delete")}
                          title={tc("delete")}
                          onClick={() => onRemoveMany(selection)}
                        >
                          <Trash2 aria-hidden />
                        </Button>
                      )}
                    </>
                  )}
                </div>
              )}
            </div>
            {isLoading ? (
              <div className="space-y-1" aria-hidden>
                {[0, 1, 2, 3].map((row) => (
                  <Skeleton key={row} className="h-8 w-full" />
                ))}
              </div>
            ) : searching ? (
              matches.length === 0 ? (
                <p className="text-muted-foreground py-6 text-center text-xs">
                  {t("noMatches", { query: query.trim() })}
                </p>
              ) : (
                <FileList
                  source={source}
                  files={matches}
                  renderLeading={onMove ? renderCheckbox : undefined}
                  selected={selected}
                  onSelect={choose}
                  onRemove={onRemove}
                  renderActions={
                    onMove ? (file) => renderEntryActions(file.path, false) : undefined
                  }
                  showFullPath
                />
              )
            ) : tree.length === 0 ? (
              <p className="text-muted-foreground py-6 text-center text-xs">
                {files?.unreadable_reason == null ? t("folderEmpty") : t("nothingListed")}
              </p>
            ) : (
              /* A tree, open where the reader left it. The drill-down it replaces
               showed one level and a breadcrumb, so a workspace whose only folder
               was `uploads` opened on a list of one row and hid every file it
               held - and moving between two folders meant walking up and back
               down. */
              <PathTree
                nodes={tree}
                rowInteractions={
                  onMove || onUpload
                    ? (node) => ({
                        draggable: Boolean(onMove) && !moving.has(node.path),
                        onDragStart: (event) => {
                          event.stopPropagation();
                          draggedPath.current = node.path;
                          event.dataTransfer.effectAllowed = "move";
                          event.dataTransfer.setData(PROJECT_PATH_DRAG, node.path);
                        },
                        onDragEnd: () => {
                          draggedPath.current = null;
                          setDropTarget(null);
                        },
                        onDragOver: (event) =>
                          hoverTarget(
                            event,
                            node.isDir ? node.path : segments(node.path).slice(0, -1).join("/"),
                          ),
                        onDragLeave: leaveTarget,
                        onDrop: (event) =>
                          dropIn(
                            event,
                            node.isDir ? node.path : segments(node.path).slice(0, -1).join("/"),
                          ),
                        style:
                          dropTarget === node.path
                            ? {
                                backgroundColor: "var(--color-accent)",
                                boxShadow: "inset 0 0 0 1px var(--color-border)",
                                borderRadius: "0.5rem",
                              }
                            : undefined,
                      })
                    : undefined
                }
                label={t("folders")}
                selectedPath={selected}
                onSelect={(node) => choose(node.path)}
                openPaths={opened}
                onToggleFolder={(path) =>
                  setOpen(() => {
                    const next = new Set(opened);
                    if (!next.delete(path)) next.add(path);
                    return next;
                  })
                }
                renderFileLeading={onMove ? (node) => renderCheckbox(node.path) : undefined}
                renderFile={(node) => (
                  <>
                    <FileIcon name={node.label} className="text-muted-foreground size-4 shrink-0" />
                    <span className={cn(FILE_NAME, source.kind === "project" && PROJECT_FILE_NAME)}>
                      {node.label}
                    </span>
                  </>
                )}
                /* Outside the button that opens the file: the download does not
                 need it opened first, and the name is then all a reader hears
                 rather than the name and a size. */
                renderFileMeta={(node) => (
                  <div
                    className={cn(
                      FILE_ACTIONS_CLASS,
                      source.kind === "project" ? PROJECT_FILE_ACTIONS : "touch:w-40 w-32",
                    )}
                  >
                    <span className="text-muted-foreground shrink-0 text-xs">
                      {source.kind !== "project" &&
                        (node.file?.size == null ? "—" : formatBytes(node.file.size))}
                    </span>
                    <button
                      type="button"
                      aria-label={tc("downloadNamed", { name: node.path })}
                      onClick={() => void workspaceFileAccess(source, node.path).download()}
                      className={cn(
                        "text-muted-foreground hover:text-foreground hover:bg-foreground/5 touch-hit flex size-7 shrink-0 items-center justify-center rounded-md focus-visible:outline-offset-[-2px]",
                        source.kind === "project" && (onMove ? "max-sm:hidden" : "touch:size-11"),
                      )}
                    >
                      <Download className="h-3.5 w-3.5" aria-hidden />
                    </button>
                    {onMove
                      ? renderEntryActions(node.path, false)
                      : onRemove && <RemoveButton path={node.path} onRemove={onRemove} />}
                  </div>
                )}
                renderFolderMeta={(node) =>
                  onMove ? (
                    <div className={cn(FILE_ACTIONS_CLASS, PROJECT_FILE_ACTIONS)}>
                      {renderEntryActions(node.path, true)}
                    </div>
                  ) : onRemove ? (
                    <RemoveButton path={node.path} onRemove={onRemove} />
                  ) : null
                }
              />
            )}
          </div>

          <div
            ref={readerRef}
            role={readerExpanded ? "dialog" : undefined}
            aria-modal={readerExpanded || undefined}
            aria-label={readerExpanded ? chosen?.path : undefined}
            className={cn(
              "border-border bg-card flex min-h-0 min-w-0 flex-col overflow-hidden rounded-xl border",
              chosen === null && "hidden lg:flex",
              readerExpanded && "fixed inset-0 z-40 rounded-none",
              readerExpanded && FULLSCREEN_SAFE,
            )}
          >
            {isLoading ? (
              <div className="m-auto space-y-4 p-6" aria-hidden>
                <Skeleton className="h-24 w-32 rounded-xl" />
                <Skeleton className="h-5 w-32" />
              </div>
            ) : chosen === null && folder !== null ? (
              <FolderContents
                path={childrenOf(tree, folder) === null ? "" : folder}
                nodes={childrenOf(tree, folder) ?? tree}
                rootLabel={source.kind === "project" ? tc("filesRoot") : t("allFiles")}
                onOpenFolder={(path) => {
                  setFolder(path);
                  // Opened in the tree as well, so the two panes agree on where the reader is.
                  setOpen(
                    new Set([
                      ...opened,
                      ...segments(path).map((_, index) =>
                        segments(path)
                          .slice(0, index + 1)
                          .join("/"),
                      ),
                    ]),
                  );
                }}
                onOpenFile={choose}
              />
            ) : chosen === null || kind === null ? (
              // An empty page on the desk, waiting - the same paper the file cards
              // draw, so the pane reads as "a document goes here".
              <div className="m-auto flex flex-col items-center gap-4 p-6 text-center">
                <DocPeek className="h-24 w-32 rounded-xl" size="compact">
                  <BlankPeek />
                </DocPeek>
                <p className="text-muted-foreground text-sm">{t("pickAFile")}</p>
              </div>
            ) : (
              <>
                <div className="border-border flex flex-wrap items-center gap-2 border-b px-3 py-2">
                  <div className="flex min-w-0 flex-1 basis-full items-center gap-2 sm:basis-0">
                    <Button
                      variant="ghost"
                      size="icon"
                      className="touch:size-11 lg:hidden"
                      aria-label={t("folders")}
                      onClick={() => {
                        if (readerExpanded) toggleReader();
                        setSelected(null);
                      }}
                    >
                      <ArrowLeft className="size-4" aria-hidden />
                    </Button>
                    <FileIcon
                      name={chosen.path}
                      className="text-muted-foreground h-4 w-4 shrink-0"
                    />
                    <span
                      className="min-w-0 flex-1 truncate text-sm font-medium max-sm:line-clamp-2 max-sm:wrap-anywhere max-sm:whitespace-normal"
                      title={chosen.path}
                    >
                      {chosen.path}
                    </span>
                  </div>
                  <span className="text-muted-foreground shrink-0 text-xs">
                    {source.kind !== "project" &&
                      (chosen.size == null ? "—" : formatBytes(chosen.size))}
                  </span>
                  {/* Every format with two renderings, which `hasSourceView` is the
                    one answer to - HTML, CSV and JSON all have tags, delimiters or
                    unformatted text worth reading, and limiting this to markdown
                    took that away from the surface that replaced `FileViewer`. */}
                  {readsAsText(kind) && renderEditor?.(chosen.path)}
                  {hasSourceView(kind) && (
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-pressed={asSource}
                      data-view-switch="toggle"
                      onClick={() => setAsSource(!asSource)}
                    >
                      {asSource ? t("preview") : t("source")}
                    </Button>
                  )}
                </div>
                {/* Keyed on the path, so moving between two files remounts the reader
                  rather than showing the previous one's bytes while the next load is
                  in flight. */}
                {/* Text fills the pane edge to edge, as an editor's does: padded, it
                  was a second box inside this one. A picture or a PDF keeps a
                  margin to sit in. */}
                <div className={cn("min-h-0 flex-1 overflow-auto", !readsAsText(kind) && "p-3")}>
                  <FileContent
                    key={chosen.path}
                    access={workspaceFileAccess(source, chosen.path)}
                    kind={kind}
                    name={chosen.path.split("/").filter(Boolean).pop() ?? chosen.path}
                    asSource={asSource}
                    bare
                  />
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

interface FileListProps {
  source: FileSource;
  files: WorkspaceFile[];
  selected: string | null;
  onSelect: (path: string) => void;
  onRemove?: (path: string) => void;
  showFullPath?: boolean;
  renderLeading?: (path: string) => ReactNode;
  renderActions?: (file: WorkspaceFile) => ReactNode;
}

/** Remove a file or a folder, named by its path so a reader hears which. */
function RemoveButton({ path, onRemove }: { path: string; onRemove: (path: string) => void }) {
  const tc = useTranslations("common");
  return (
    <button
      type="button"
      aria-label={tc("removeNamed", { name: path })}
      onClick={() => onRemove(path)}
      className="text-muted-foreground hover:text-foreground hover:bg-accent touch-hit flex size-7 shrink-0 items-center justify-center rounded-md focus-visible:outline-offset-[-2px]"
    >
      <Trash2 className="h-3.5 w-3.5" aria-hidden />
    </button>
  );
}

/**
 * The files at one level, as rows, the chosen one marked.
 *
 * Downloading is on the row rather than beside the reader, and that is the point:
 * selecting a file reads it, and a 50 MB archive is a file somebody wants a copy of
 * without paying to load it first.
 */

/** What a folder of the tree holds, or `null` once it is gone (moved or removed). */
function childrenOf(nodes: TreeNode[], path: string): TreeNode[] | null {
  let level = nodes;
  for (const name of segments(path)) {
    const next = level.find((node) => node.isDir && node.label === name);
    if (next === undefined) return null;
    level = next.children;
  }
  return level;
}

/**
 * One folder's contents in the reading pane, with the way back up above them:
 * what a click on a folder, or on the top of the tree, is asking to see.
 */
function FolderContents({
  path,
  nodes,
  rootLabel,
  onOpenFolder,
  onOpenFile,
}: {
  path: string;
  nodes: TreeNode[];
  rootLabel: string;
  onOpenFolder: (path: string) => void;
  onOpenFile: (path: string) => void;
}) {
  const t = useTranslations("sandboxes.workspaces");
  const crumbs = segments(path);
  const crumb =
    "hover:text-foreground min-w-0 truncate rounded-md px-1 py-0.5 aria-[current=location]:text-foreground aria-[current=location]:font-medium";
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="border-border text-muted-foreground flex min-w-0 items-center gap-0.5 border-b px-3 py-3 text-sm">
        <button
          type="button"
          className={crumb}
          aria-current={crumbs.length === 0 ? "location" : undefined}
          onClick={() => onOpenFolder("")}
        >
          {rootLabel}
        </button>
        {crumbs.map((name, index) => (
          <Fragment key={crumbs.slice(0, index + 1).join("/")}>
            <ChevronRight className="size-3.5 shrink-0" aria-hidden />
            <button
              type="button"
              className={crumb}
              aria-current={index === crumbs.length - 1 ? "location" : undefined}
              onClick={() => onOpenFolder(crumbs.slice(0, index + 1).join("/"))}
            >
              {name}
            </button>
          </Fragment>
        ))}
      </div>
      {nodes.length === 0 ? (
        <p className="text-muted-foreground m-auto p-6 text-sm">{t("folderEmpty")}</p>
      ) : (
        <ul className="grid min-h-0 flex-1 auto-rows-min grid-cols-[repeat(auto-fill,minmax(8.5rem,1fr))] gap-1 overflow-y-auto p-3">
          {nodes.map((node) => (
            <li key={node.path}>
              <button
                type="button"
                onClick={() => (node.isDir ? onOpenFolder(node.path) : onOpenFile(node.path))}
                className="hover:bg-accent/60 flex w-full flex-col items-center gap-2 rounded-xl px-2 py-3 text-center"
              >
                {node.isDir ? (
                  <Folder className="text-muted-foreground size-9" strokeWidth={1.4} aria-hidden />
                ) : (
                  <FileIcon name={node.label} className="text-muted-foreground size-9" />
                )}
                <span className="line-clamp-2 w-full text-xs break-all">{node.label}</span>
                {node.isDir && " "}
                {node.isDir && (
                  <span className="text-muted-foreground text-xs tabular-nums">
                    {t("fileCount", { count: countFiles(node.children) })}
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function FileList({
  source,
  files,
  selected,
  onSelect,
  onRemove,
  showFullPath,
  renderLeading,
  renderActions,
}: FileListProps) {
  const tc = useTranslations("common");
  return (
    <ul className="space-y-0.5">
      {files.map((file) => (
        <li
          key={file.path}
          className={cn(
            "group/file relative flex items-center rounded-md",
            file.path === selected ? "bg-accent" : "hover:bg-accent/60",
          )}
        >
          {renderLeading?.(file.path)}
          <button
            type="button"
            onClick={() => onSelect(file.path)}
            aria-current={file.path === selected}
            className={cn(
              "touch:min-h-11 flex min-h-9 min-w-0 flex-1 items-center gap-2 rounded-lg px-2 py-2 text-left",
              "focus-visible:outline-offset-[-2px]",
            )}
            title={file.path}
          >
            <FileIcon name={file.path} className="text-muted-foreground size-4 shrink-0" />
            {/* The button is named by the file and nothing else: a size inside it
                becomes part of what a screen reader announces and part of what a
                test has to match. */}
            <span
              className={cn(
                FILE_NAME,
                source.kind === "project" && PROJECT_FILE_NAME,
                showFullPath && "font-mono text-xs",
              )}
            >
              {showFullPath ? file.path : (file.path.split("/").pop() ?? file.path)}
            </span>
          </button>
          <div
            className={cn(
              FILE_ACTIONS_CLASS,
              source.kind === "project" ? PROJECT_FILE_ACTIONS : "touch:w-40 w-32",
            )}
          >
            <span className="text-muted-foreground shrink-0 text-xs">
              {source.kind !== "project" && (file.size == null ? "—" : formatBytes(file.size))}
            </span>
            <button
              type="button"
              aria-label={tc("downloadNamed", { name: file.path })}
              onClick={() => void workspaceFileAccess(source, file.path).download()}
              className={cn(
                "text-muted-foreground hover:text-foreground hover:bg-foreground/5 touch-hit flex size-7 shrink-0 items-center justify-center rounded-md focus-visible:outline-offset-[-2px]",
                source.kind === "project" && (renderActions ? "max-sm:hidden" : "touch:size-11"),
              )}
            >
              <Download className="h-3.5 w-3.5" />
            </button>
            {renderActions
              ? renderActions(file)
              : onRemove && <RemoveButton path={file.path} onRemove={onRemove} />}
          </div>
        </li>
      ))}
    </ul>
  );
}

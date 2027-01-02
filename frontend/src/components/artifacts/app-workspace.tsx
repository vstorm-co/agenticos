"use client";
import { AppMode } from "./app-mode";
import { EditorCommentAction } from "./comment-action";
import { FileApp } from "./app-file";

import dynamic from "next/dynamic";
import { useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  Check,
  Code2,
  Database,
  Eye,
  Ellipsis,
  History,
  MessageSquare,
  Share2,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import {
  Avatar,
  AvatarImage,
  AvatarFallback,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  IconButton,
  Spinner,
} from "@/components/ui";
import { SharingPanel } from "@/components/sharing/sharing-panel";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { type Draft, useAppWorkspace } from "@/hooks/use-app-workspace";
import { useConsoleRouter } from "@/hooks/use-console-router";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";
import { useCreateAppDraft } from "@/hooks/use-create-app-draft";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { ArtifactDetail } from "@/types/artifact";
import { AccessBadge } from "./artifact-viewer-bar";
import { AppHistory } from "./app-history";
import { useAppDiscussion, useDiscussionActions } from "./app-discussion";
import { AppReview } from "./app-review";
import { CommentBubble } from "./comment-thread";
import type { AppAgent } from "./html-element-panel";
import { LinkData, ValueList, useAppValues } from "./app-values";
import { parseDeck } from "./slide-format";

const DocumentEditor = dynamic(() => import("./document-editor").then((m) => m.DocumentEditor), {
  ssr: false,
});
const SlideEditor = dynamic(() => import("./slide-editor").then((m) => m.SlideEditor), {
  ssr: false,
});
const HtmlEditor = dynamic(() => import("./html-editor").then((m) => m.HtmlEditor), { ssr: false });

type Panel = "share" | "history" | "publish" | "link";
interface Props {
  app: Pick<
    ArtifactDetail,
    "id" | "title" | "can_edit" | "current_version" | "public_url" | "visibility"
  >;
  /** Who made it, asked for a change to one element; absent when it cannot be reached. */
  agent?: AppAgent | null;
  showDiscussion: boolean;
  onPublished: () => void;
  /** Back to the page itself; absent while nothing of it is published. */
  onView?: () => void;
  initialQuote: string;
  threadId: string | null;
  backHref: string;
  draftLink?: boolean;
}
export function AppWorkspace({
  app,
  agent,
  showDiscussion,
  onPublished,
  onView,
  initialQuote,
  threadId,
  backHref,
  draftLink,
}: Props) {
  const t = useTranslations("appWorkspace");
  const controls = useTranslations("artifacts");
  const phone = usePhoneLayout();
  const errors = useTranslations("errors");
  const router = useConsoleRouter();
  const create = useCreateAppDraft();
  const { can } = usePermissions();
  const [panel, setPanel] = useState<Panel | null>(null);
  const [raw, setRaw] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [compose, setCompose] = useState(0);
  const host = useRef<HTMLDivElement>(null);
  function sourceMode() {
    setRaw(!raw);
    setPreviewing(false);
  }
  function comment(text: string) {
    setQuote(text);
    setPrivateReview(true);
    setSelectedThread(null);
    setCompose((n) => n + 1);
    setReview(true);
  }
  const [review, setReview] = useState(showDiscussion);
  const [selectedThread, setSelectedThread] = useState(threadId);
  const [quote, setQuote] = useState(initialQuote);
  const [privateReview, setPrivateReview] = useState(
    !!draftLink || !app.current_version || !showDiscussion,
  );
  const [snapshot, setSnapshot] = useState<{
    revision: number | null;
    base: string | null;
    source: string;
    rendered: string | null;
    values: Map<string, string>;
  } | null>(null);
  const insertField = useRef<((token: string) => void) | null>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const {
    draft,
    text,
    editors,
    working,
    failure,
    offline,
    dirty,
    refresh,
    setText,
    publish,
    savedRevision,
    cursorRef,
    retry,
  } = useAppWorkspace(app.id, onPublished);
  const markdown = draft?.media_type === "text/markdown";
  const slides = useMemo(() => (markdown ? null : parseDeck(text)), [text, markdown]);
  const data = useAppValues(
    slides || markdown ? text : "",
    slides,
    draft?.published && draft.base_version_id && !dirty
      ? { id: app.id, version: draft.base_version_id }
      : undefined,
  );
  const linked = !!data.links.length;
  const invalid = !!(failure || draft?.outdated);
  const unavailable = invalid || offline;
  /** The working copy says what the published page says, so there is nothing to publish. */
  const settled = !!(linked ? data.unchanged : draft?.published && !dirty);
  const locked = unavailable || !text.trim() || (linked && data.rendered === null) || settled;
  const published = app.current_version?.id ?? null;
  const version = privateReview ? null : published;
  const { discussion } = useAppDiscussion(app.id, version, !!draft && !raw);
  const threads = useMemo(
    () =>
      discussion && discussion.access !== "hidden"
        ? discussion.comments.filter((c) => !c.parent_id && !c.resolved && !!c.quote)
        : [],
    [discussion],
  );
  const work = { draft: draft ?? undefined, refresh, savedRevision };
  const { mutateAsync: discuss } = useDiscussionActions(app.id, null, work);
  async function ask(body: string, quote: string) {
    setPrivateReview(true);
    try {
      return await discuss({
        type: "post",
        note: {
          body,
          quote,
          replacement: null,
          parent_id: null,
          agent_id: agent?.id ?? null,
          mentions: [],
        },
      });
    } catch {
      // The mutation has already said why.
      return null;
    }
  }
  // Opening the dialog is safe during an autosave. Pin the saved revision only
  // if the exact snapshot and base version survived that write.
  if (
    panel === "publish" &&
    snapshot?.revision === null &&
    draft &&
    !dirty &&
    !working &&
    snapshot.source === text &&
    draft.base_version_id === snapshot.base
  ) {
    setSnapshot({ ...snapshot, revision: draft.revision });
  }
  const changed =
    snapshot &&
    (snapshot.source !== text ||
      snapshot.base !== draft?.base_version_id ||
      (snapshot.revision !== null && snapshot.revision !== draft?.revision));
  function leave() {
    router.push(backHref);
  }
  async function copy(source: Draft) {
    try {
      const created = await create.mutateAsync({
        title: app.title,
        content: text,
        media_type: source.media_type,
        ...(text.includes("app-file:") ? { copy_files_from: app.id } : {}),
      });
      router.push(ROUTES.ARTIFACT_DETAIL(created.id));
    } catch (error) {
      toast.error(getErrorMessage(error, errors));
    }
  }
  function insert(token: string) {
    if (insertField.current && !raw) insertField.current(token);
    else {
      const start = field.current?.selectionStart ?? text.length;
      const end = field.current?.selectionEnd ?? start;
      setText(text.slice(0, start) + token + text.slice(end));
    }
    setPanel(null);
  }
  const props = {
    previewing,
    value: text,
    onChange: setText,
    onSelectText: (selection: string) => {
      setQuote(selection);
      if (selection) setPrivateReview(true);
    },
    resolveText: linked ? data.resolve : undefined,
  };
  const status = offline ? "offline" : working || dirty ? "saving" : "saved";
  const showSource = raw;
  const mode = draft && (
    <AppMode
      preview={previewing}
      change={(next) => {
        // With nothing changed, what it would show is the page itself.
        if (next && settled && !working && onView) {
          onView();
          return;
        }
        setRaw(false);
        setPreviewing(next);
      }}
    />
  );
  const publishing = !(draft && settled && !dirty) && (
    <Button
      className="max-md:h-10 max-md:rounded-full max-md:px-3"
      size="sm"
      disabled={!draft || locked}
      onClick={() => {
        if (draft) {
          setSnapshot({
            revision: dirty ? null : draft.revision,
            base: draft.base_version_id,
            source: text,
            rendered: data.rendered,
            values: data.values,
          });
          setPanel("publish");
        }
      }}
    >
      {t(phone ? "publishShort" : "publish")}
    </Button>
  );
  const saved = (
    <div role="status" className="text-muted-foreground flex shrink-0 items-center gap-1 text-xs">
      {/* Nothing to publish is nothing to tell: the page is what it says. */}
      {draft && !invalid && !(settled && status === "saved") && (
        <>
          {status === "saved" && <Check className="size-3 max-md:hidden" aria-hidden />}
          {/* No room for it beside the title on a phone, where only a save under way is news. */}
          <span className={cn("whitespace-nowrap", status === "saved" && "max-md:sr-only")}>
            {t(status)}
          </span>
        </>
      )}
    </div>
  );
  return (
    <FileApp value={app.id}>
      <div className="bg-background relative flex min-h-0 min-w-0 flex-1 flex-col">
        <header className="flex shrink-0 items-center gap-1 px-2 py-1.5 max-md:min-h-15 max-md:border-b md:min-h-12 md:gap-2 md:px-3">
          <IconButton
            className="max-md:size-11 max-md:rounded-full"
            aria-label={t("back")}
            onClick={() => useUnsavedChangesStore.getState().leave(leave)}
            disabled={working && !dirty}
          >
            <ArrowLeft />
          </IconButton>
          <div className="flex min-w-0 flex-1 gap-x-3 max-md:flex-col md:basis-0 md:items-center">
            <h1 className="min-w-0 truncate text-sm font-semibold">{app.title}</h1>
            {phone ? saved : <AccessBadge artifact={app} />}
          </div>
          {mode}
          <div className="flex items-center gap-1 md:flex-1 md:basis-0 md:justify-end">
            {!phone && saved}
            <div className="flex -space-x-1.5 max-md:hidden">
              {editors.slice(0, 5).map((u, index) => (
                <Avatar
                  key={u.id}
                  title={u.name}
                  className={"ring-background size-7 ring-2" + (index > 1 ? " hidden md:flex" : "")}
                >
                  {u.avatar_url && <AvatarImage alt={u.name} src={u.avatar_url} />}
                  <AvatarFallback className="text-xs">
                    {u.name.slice(0, 2).toUpperCase()}
                  </AvatarFallback>
                </Avatar>
              ))}
              {editors.length > 5 && <span className="ps-2 text-xs">+{editors.length - 5}</span>}
            </div>
            {/* Before the rest, so what stays keeps its place when this comes and goes. */}
            {!phone && publishing}
            <Button
              size="sm"
              variant="ghost"
              className="aria-pressed:bg-accent max-md:size-11 max-md:rounded-full max-md:p-0"
              disabled={!draft}
              aria-label={t("comments")}
              aria-pressed={review}
              onClick={() => setReview(!review)}
            >
              <MessageSquare aria-hidden />
              <span className="max-md:hidden">{t("comments")}</span>
              {threads.length > 0 && (
                <span className="text-muted-foreground tabular-nums" aria-hidden>
                  {threads.length}
                </span>
              )}
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <IconButton
                  className="rounded-full max-md:size-11"
                  aria-label={controls("viewerControls")}
                  disabled={!draft}
                >
                  <Ellipsis />
                </IconButton>
              </DropdownMenuTrigger>
              <DropdownMenuContent data-phone-actions={phone || undefined} align="end">
                <DropdownMenuItem onSelect={() => setPanel("share")}>
                  <Share2 /> {t("share")}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setPanel("history")}>
                  <History /> {t("history")}
                </DropdownMenuItem>
                {(markdown || slides) && (
                  <DropdownMenuItem disabled={previewing} onSelect={() => setPanel("link")}>
                    <Database /> {t("link")}
                  </DropdownMenuItem>
                )}
                <DropdownMenuItem onSelect={sourceMode}>
                  {showSource ? <Eye /> : <Code2 />}
                  {t(showSource ? "visual" : "source")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            {phone && publishing}
          </div>
        </header>
        {invalid && (
          <div
            role="alert"
            className="bg-muted flex flex-wrap items-center gap-2 px-4 py-2 text-sm"
          >
            <span className="flex-1">{failure || t("conflict")}</span>
            {!draft?.outdated && (
              <Button variant="outline" size="sm" onClick={retry}>
                {t("retry")}
              </Button>
            )}
            {draft && can(Perm.artifactsCreate) && (
              <Button size="sm" onClick={() => void copy(draft)} disabled={create.isPending}>
                {t("copy")}
              </Button>
            )}
          </div>
        )}
        {linked && !data.pending && !data.rendered && (
          <div role="alert" className="bg-muted px-4 py-2 text-sm">
            {t("unavailable")}
          </div>
        )}
        <div className="relative flex min-h-0 flex-1">
          {!draft ? (
            !failure && (
              <div className="m-auto">
                <Spinner />
              </div>
            )
          ) : (
            <div
              ref={host}
              data-app-file-target
              className="relative flex min-h-0 min-w-0 flex-1 flex-col md:px-2 md:pb-2"
            >
              {showSource ? (
                <textarea
                  ref={field}
                  className="min-h-0 w-full flex-1 resize-none overflow-auto bg-transparent p-6 font-mono text-base leading-6 outline-none md:text-sm"
                  spellCheck={false}
                  aria-label={t("source")}
                  value={text}
                  onChange={(event) => setText(event.target.value)}
                  onSelect={(event) => {
                    const { selectionStart: start, selectionEnd: end } = event.currentTarget;
                    cursorRef.current = end;
                    if (end > start)
                      props.onSelectText(text.slice(start, Math.min(end, start + 8000)));
                  }}
                />
              ) : markdown ? (
                <DocumentEditor
                  {...props}
                  editors={editors}
                  threads={threads}
                  selectedThread={review ? selectedThread : null}
                  onOpenThread={(id) => {
                    setSelectedThread(id);
                    setReview(true);
                  }}
                  exportSource={linked ? data.rendered : text}
                  insertField={insertField}
                  onCursor={(position) => {
                    cursorRef.current = position;
                  }}
                />
              ) : slides ? (
                <SlideEditor {...props} parsed={slides} />
              ) : (
                <HtmlEditor
                  {...props}
                  agent={agent}
                  onAsk={ask}
                  threads={review ? [] : threads}
                  renderThread={(threadId, at, close) => (
                    <CommentBubble
                      id={app.id}
                      version={version}
                      threadId={threadId}
                      at={at}
                      onClose={close}
                      disabled={unavailable || (working && !dirty)}
                      {...work}
                    />
                  )}
                />
              )}
              <EditorCommentAction host={host} open={comment} />
            </div>
          )}
          {review && draft && (
            <div className="contents">
              <AppReview
                key={privateReview ? "draft" : published}
                id={app.id}
                version={version}
                disabled={unavailable || (working && !dirty)}
                {...work}
                threadId={selectedThread}
                compose={compose}
                toggle={
                  published
                    ? () => {
                        setSelectedThread(null);
                        setPrivateReview(!privateReview);
                        setQuote("");
                      }
                    : undefined
                }
                quote={quote}
                clearQuote={() => setQuote("")}
                close={() => {
                  setReview(false);
                  setSelectedThread(null);
                }}
              />
            </div>
          )}
        </div>
        {panel && draft && (
          <Dialog
            open
            onOpenChange={(open) => {
              if (!open && !(panel === "publish" && working)) setPanel(null);
            }}
          >
            <DialogContent
              mobilePresentation="sheet"
              className="max-h-[88dvh] overflow-y-auto sm:max-w-xl"
            >
              <DialogHeader>
                <DialogTitle>{t(panel)}</DialogTitle>
                <DialogDescription
                  className={panel === "share" || panel === "publish" ? "" : "sr-only"}
                >
                  {panel === "share"
                    ? t("shareHint")
                    : panel === "publish"
                      ? t("publishHint")
                      : app.title}
                </DialogDescription>
              </DialogHeader>
              {panel === "share" && (
                <SharingPanel
                  resourceType="artifact"
                  resourceId={app.id}
                  canManage={app.can_edit}
                />
              )}
              {panel === "history" && draft && <AppHistory id={app.id} revision={draft.revision} />}
              {panel === "link" && (
                <LinkData
                  current={data}
                  slide={!!slides}
                  insert={insert}
                  freeze={() => {
                    if (data.rendered !== null) {
                      setText(data.rendered);
                      setPanel(null);
                    }
                  }}
                />
              )}
              {panel === "publish" && snapshot && (
                <>
                  {snapshot.values.size > 0 && (
                    <>
                      <p className="text-sm">{t("publishData")}</p>
                      <ValueList values={snapshot.values} />
                    </>
                  )}
                  {changed && <p role="alert">{t("conflict")}</p>}
                  <div className="flex justify-end gap-2">
                    <Button variant="outline" disabled={working} onClick={() => setPanel(null)}>
                      {t("cancel")}
                    </Button>
                    <Button
                      disabled={
                        !!locked || dirty || working || !!changed || snapshot.revision === null
                      }
                      loading={working}
                      onClick={() => void publish(snapshot.rendered ?? undefined)}
                    >
                      {t("publish")}
                    </Button>
                  </div>
                </>
              )}
            </DialogContent>
          </Dialog>
        )}
      </div>
    </FileApp>
  );
}

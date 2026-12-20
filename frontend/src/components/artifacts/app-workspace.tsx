"use client";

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
import type { ArtifactDetail } from "@/types/artifact";
import { AppHistory } from "./app-history";
import { AppReview } from "./app-review";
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
    "id" | "title" | "can_edit" | "may_grant_edit_data" | "current_version"
  >;
  showDiscussion: boolean;
  onClose: () => void;
  onPublished: () => void;
  initialQuote: string;
  threadId: string | null;
  backHref: string;
  draftLink?: boolean;
}
export function AppWorkspace({
  app,
  showDiscussion,
  onClose,
  onPublished,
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
  const [review, setReview] = useState(showDiscussion);
  const [quote, setQuote] = useState(initialQuote);
  const [privateReview, setPrivateReview] = useState(
    !!draftLink || !app.current_version || !showDiscussion,
  );
  const [snapshot, setSnapshot] = useState<{
    revision: number;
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
    cursorRef,
    retry,
  } = useAppWorkspace(app.id, onPublished);
  const markdown = draft?.media_type === "text/markdown";
  const slides = useMemo(() => (markdown ? null : parseDeck(text)), [text, markdown]);
  const data = useAppValues(slides || markdown ? text : "", slides);
  const linked = !!data.links.length;
  const invalid = !!(failure || draft?.outdated);
  const blocked = working || dirty || invalid || offline;
  const locked = blocked || !text.trim() || (linked ? data.rendered === null : draft?.published);
  function leave() {
    if (app.current_version) onClose();
    else router.push(backHref);
  }
  async function copy(source: Draft) {
    try {
      const created = await create.mutateAsync({
        title: app.title,
        content: text,
        media_type: source.media_type,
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
  const published = app.current_version?.id ?? null;
  return (
    <div className="bg-background relative flex min-h-0 min-w-0 flex-1 flex-col">
      <header className="flex shrink-0 items-center gap-1 border-b px-2 py-1.5 md:flex-wrap md:gap-2 md:px-3 md:py-2">
        <IconButton
          className="max-md:size-11 max-md:rounded-full"
          aria-label={t("back")}
          onClick={() => useUnsavedChangesStore.getState().leave(leave)}
          disabled={working}
        >
          <ArrowLeft />
        </IconButton>
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-sm font-semibold">{app.title}</h1>
          <div role="status" className="text-muted-foreground flex items-center gap-1 text-xs">
            <span className="hidden sm:inline">{t("workingCopy")}</span>
            {draft && !invalid && (
              <>
                {status === "saved" ? <Check className="size-3" /> : <span>·</span>}
                {t(status)}
              </>
            )}
          </div>
        </div>
        <div className="flex -space-x-1.5 max-md:empty:hidden">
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
        {phone ? (
          <>
            <IconButton
              className="aria-pressed:bg-accent size-11 rounded-full"
              disabled={!draft}
              aria-label={t("comments")}
              aria-pressed={review}
              onClick={() => setReview(!review)}
            >
              <MessageSquare />
            </IconButton>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <IconButton
                  className="size-11 rounded-full"
                  aria-label={controls("viewerControls")}
                  disabled={!draft}
                >
                  <Ellipsis />
                </IconButton>
              </DropdownMenuTrigger>
              <DropdownMenuContent data-phone-actions align="end">
                <DropdownMenuItem onSelect={() => setRaw(!raw)}>
                  {showSource ? <Eye /> : <Code2 />}
                  {t(showSource ? "visual" : "source")}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setPanel("history")}>
                  <History /> {t("history")}
                </DropdownMenuItem>
                {(markdown || slides) && (
                  <DropdownMenuItem onSelect={() => setPanel("link")}>
                    <Database /> {t("link")}
                  </DropdownMenuItem>
                )}
                <DropdownMenuItem onSelect={() => setPanel("share")}>
                  <Share2 /> {t("share")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        ) : (
          <div className="flex items-center gap-1">
            <IconButton
              disabled={!draft}
              aria-label={t("history")}
              onClick={() => setPanel("history")}
            >
              <History />
            </IconButton>
            {(markdown || slides) && (
              <IconButton aria-label={t("link")} onClick={() => setPanel("link")}>
                <Database />
              </IconButton>
            )}
            <IconButton
              disabled={!draft}
              aria-label={t("comments")}
              aria-pressed={review}
              onClick={() => setReview(!review)}
            >
              <MessageSquare />
            </IconButton>
            <IconButton aria-label={t("share")} onClick={() => setPanel("share")}>
              <Share2 />
            </IconButton>
            <Button variant="ghost" size="sm" onClick={() => setRaw(!raw)}>
              {showSource ? <Eye /> : <Code2 />}
              {t(showSource ? "visual" : "source")}
            </Button>
          </div>
        )}
        <Button
          className="max-md:h-10 max-md:rounded-full max-md:px-3"
          size="sm"
          disabled={!draft || locked}
          onClick={() => {
            if (draft) {
              setSnapshot({
                revision: draft.revision,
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
      </header>
      {invalid && (
        <div role="alert" className="bg-muted flex flex-wrap items-center gap-2 px-4 py-2 text-sm">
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
          <div className="flex min-h-0 min-w-0 flex-1 flex-col">
            {showSource ? (
              <textarea
                ref={field}
                className="min-h-0 w-full flex-1 resize-none overflow-auto bg-transparent p-5 font-mono text-base leading-6 outline-none md:text-sm"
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
                exportSource={linked ? data.rendered : text}
                insertField={insertField}
                onCursor={(position) => {
                  cursorRef.current = position;
                }}
              />
            ) : slides ? (
              <SlideEditor {...props} parsed={slides} />
            ) : (
              <HtmlEditor {...props} />
            )}
          </div>
        )}
        {review && draft && (
          <div className="contents">
            <AppReview
              key={privateReview ? "draft" : published}
              id={app.id}
              version={privateReview ? null : published}
              draft={draft}
              refresh={refresh}
              disabled={blocked}
              threadId={threadId}
              toggle={
                published
                  ? () => {
                      setPrivateReview(!privateReview);
                      setQuote("");
                    }
                  : undefined
              }
              quote={quote}
              clearQuote={() => setQuote("")}
              close={() => setReview(false)}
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
                mayGrantEditData={app.may_grant_edit_data}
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
                {snapshot.source !== text && <p role="alert">{t("conflict")}</p>}
                <div className="flex justify-end gap-2">
                  <Button variant="outline" disabled={working} onClick={() => setPanel(null)}>
                    {t("cancel")}
                  </Button>
                  <Button
                    disabled={
                      locked || snapshot.source !== text || snapshot.revision !== draft?.revision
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
  );
}

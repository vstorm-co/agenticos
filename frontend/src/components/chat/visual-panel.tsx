"use client";

import { toolLookupName } from "@/lib/tool-identity";

import {
  AppWindow,
  ArrowUp,
  Code2,
  CornerDownRight,
  Copy,
  PanelRightOpen,
  Pencil,
  RotateCw,
  Shapes,
  Wrench,
} from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { toast } from "sonner";

import { Button, IconButton } from "@/components/ui";
import { PreviewSkeleton } from "@/components/ui/preview-skeleton";
import { partialArgs, type PartialField } from "@/lib/partial-args";
import { cn } from "@/lib/utils";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";
import {
  DEFAULT_HEIGHT,
  drewVisual,
  REVISE,
  framedElsewhere,
  inlineImages,
  isVisualTool,
  resolveVisual,
  streamedDrawing,
  svgAspect,
  type VisualKind,
} from "@/lib/visuals";
import { getVisualImage, putVisualThumbnail } from "@/lib/visuals-api";
import {
  addVisualImages,
  resetVisualState,
  useSavedVisualsStore,
  useVisualImagesStore,
  useVisualStreamStore,
} from "@/stores/visual-stream-store";
import type { ChatMessage, ToolCall } from "@/types";
import { copySvgImage, svgPng, visualToastOptions } from "./visual-actions";
import { VisualDownload } from "./visual-download";
import { ViewportVisualFrame } from "./viewport-visual-frame";
import { VisualSaveDialog } from "./visual-save-dialog";
import { VisualZoom } from "./visual-zoom";
import { VisualWorkspace } from "./visual-workspace";
import { ChatWorkspaceBoundary, useVisualWorkspace } from "./chat-workspace-context";

type KnownCalls = ReadonlyMap<string, ToolCall>;

interface ConversationVisualsValue {
  /** Every visual call in the conversation on screen, which a revision is rebuilt from. */
  known: KnownCalls;
  /** The conversation, for saving a visual from it; null on a surface that cannot. */
  conversationId: string | null;
  /** Tell the running turn how one of its drawings rendered. */
  onReport?: (callId: string, errors: string[]) => void;
  /** Put a message in the composer, for the person to finish and send. */
  onCompose?: (text: string) => void;
  /**
   * Send a message as the person, the way the composer does - for a follow-up a
   * drawing asked for and the person confirmed. Absent where nobody can send:
   * a shared thread, the widget. Without it a drawing offers no follow-ups.
   */
  onSend?: (text: string) => void;
  /** A room has no default recipient. Only the drawing's own agent may answer. */
  roomSendFor?: (call: ToolCall) => ((text: string) => void) | undefined;
}

const ConversationVisuals = createContext<ConversationVisualsValue>({
  known: new Map(),
  conversationId: null,
});

export function ConversationVisualsProvider({
  messages,
  conversationId,
  onReport,
  onCompose,
  onSend,
  roomSendFor,
  children,
}: {
  messages: readonly ChatMessage[];
  conversationId: string | null;
  onReport?: (callId: string, errors: string[]) => void;
  onCompose?: (text: string) => void;
  onSend?: (text: string) => void;
  roomSendFor?: ConversationVisualsValue["roomSendFor"];
  children: React.ReactNode;
}) {
  const known = useMemo(() => {
    const calls = new Map<string, ToolCall>();
    for (const message of messages) {
      for (const call of message.toolCalls ?? []) {
        if (isVisualTool(toolLookupName(call))) calls.set(call.id, call);
      }
    }
    return calls;
  }, [messages]);
  const value = useMemo(
    () => ({ known, conversationId, onReport, onCompose, onSend, roomSendFor }),
    [known, conversationId, onReport, onCompose, onSend, roomSendFor],
  );
  // Another thread on screen: the visual stores are keyed by the provider's call
  // id, which that thread may reuse. Not on a new thread learning its id
  // mid-turn, which would drop the pictures of the drawing being made.
  const shownFor = useRef(conversationId);
  useEffect(() => {
    if (shownFor.current !== null && conversationId !== shownFor.current) resetVisualState();
    shownFor.current = conversationId;
  }, [conversationId]);
  return (
    <ConversationVisuals.Provider value={value}>
      <ChatWorkspaceBoundary conversationId={conversationId}>{children}</ChatWorkspaceBoundary>
    </ConversationVisuals.Provider>
  );
}

/** The conversation on screen, for a part of a turn that reads from it; null where none can. */
export function useConversationOnScreen(): string | null {
  return useContext(ConversationVisuals).conversationId;
}

/**
 * Whether a call still stands to show a revision: not failed, and not finished
 * by a refusal that drew nothing.
 */
function mayShow(call: ToolCall): boolean {
  if (call.status === "error") return false;
  return !(call.status === "completed" && call.result !== undefined && !drewVisual(call.result));
}

/**
 * The ids of drawings a later call of the same turn revises, which the revision
 * stands in for: the agent fixing what its drawing reported is one picture to
 * the reader, not two.
 */
function useRevisedInTurn(calls: ToolCall[]): ReadonlySet<string> {
  const streamed = useVisualStreamStore((state) => state.args);
  return useMemo(() => {
    const revised = new Set<string>();
    for (const call of calls) {
      if (toolLookupName(call) !== REVISE || !mayShow(call)) continue;
      const fields = fieldsOf(streamed[call.id]);
      const base =
        call.args.visual_id ?? (fields.visual_id?.complete ? fields.visual_id.value : undefined);
      if (typeof base === "string") revised.add(base);
    }
    return revised;
  }, [calls, streamed]);
}

/** A turn's drawings, each a panel under the message where the turn made it. */
export function TurnVisuals({ calls }: { calls: ToolCall[] }) {
  const revised = useRevisedInTurn(calls);
  const shown = calls.filter((call) => !revised.has(call.id));
  if (shown.length === 0) return null;
  return (
    // More air around a drawing than between two lines of a turn: it is the
    // largest thing in the answer, and text set 8px under it read as its caption.
    <ChatWorkspaceBoundary>
      <div className="flex w-full min-w-0 flex-col gap-6 py-2.5">
        {shown.map((call) => (
          <VisualPanel key={call.id} call={call} />
        ))}
      </div>
    </ChatWorkspaceBoundary>
  );
}

interface Shown {
  title: string;
  kind: VisualKind;
  content: string;
  height: number;
  done: boolean;
  /** The ids this visual is built from, itself first - for the app it was saved as. */
  lineage: string[];
  /** Each picture the visual uses, by name, and the call that brought it. */
  images: Record<string, string>;
}

function fieldsOf(
  streamed: string | Record<string, unknown> | undefined,
): Record<string, PartialField> {
  if (streamed === undefined) return {};
  if (typeof streamed === "string") return partialArgs(streamed);
  return Object.fromEntries(
    Object.entries(streamed).map(([key, value]) => [key, { value, complete: true }]),
  );
}

function lineageOf(call: ToolCall, known: KnownCalls): string[] {
  const ids: string[] = [];
  let current: ToolCall | undefined = call;
  while (current !== undefined && ids.length < 50) {
    ids.push(current.id);
    const base: unknown = toolLookupName(current) === REVISE ? current.args.visual_id : undefined;
    current = typeof base === "string" ? known.get(base) : undefined;
  }
  return ids;
}

/**
 * What a call shows now: the finished visual once its arguments are in, and
 * before that whatever of it has streamed - for a revision, the visual it is
 * revising, until its edits are complete.
 */
function useShown(call: ToolCall, known: KnownCalls): Shown | null | "missing" {
  const streamed = useVisualStreamStore((state) => state.args[call.id]);
  return useMemo(() => {
    const arrived = Object.keys(call.args).length > 0;
    const revision = toolLookupName(call) === REVISE;
    if (arrived) {
      const visual = resolveVisual(call, known);
      if (visual === null) return revision ? "missing" : null;
      return {
        ...visual,
        done: call.status === "running" || call.status === "completed",
        lineage: lineageOf(call, known),
      };
    }
    const fields = fieldsOf(streamed);
    if (revision) {
      const id = fields.visual_id?.complete ? fields.visual_id.value : undefined;
      const base = typeof id === "string" ? known.get(id) : undefined;
      const visual = base ? resolveVisual(base, known) : null;
      return visual ? { ...visual, done: false, lineage: [] } : null;
    }
    const drawing = streamedDrawing(fields);
    if (drawing.kind === null) return null;
    return {
      title: drawing.title,
      kind: drawing.kind,
      content: drawing.content,
      height: drawing.height ?? DEFAULT_HEIGHT,
      done: false,
      lineage: [],
      images: {},
    };
  }, [call, known, streamed]);
}

const NO_IMAGES: Record<string, string> = {};

/** Whether a page can change frames under it within its life: it cannot. */
const subscribeToNothing = () => () => {};

/** How wide a dashboard thumbnail is drawn. */
const THUMBNAIL_WIDTH = 640;

/**
 * Keep a thumbnail of a drawing this console just rendered, for its dashboard tile.
 *
 * Best effort by design: a drawing with no thumbnail is shown on the dashboard
 * by its kind's icon, so a refusal here costs a picture, not the drawing.
 */
function keepThumbnail(conversationId: string, visualId: string, svg: string): void {
  void svgPng(svg, THUMBNAIL_WIDTH)
    .then((png) => putVisualThumbnail(conversationId, visualId, png))
    .catch(() => undefined);
}

/** How many times a picture is asked for before the drawing is shown without it. */
const IMAGE_ATTEMPTS = 3;

/**
 * The pictures a finished visual uses, as `data:` URIs, and whether it may be drawn.
 *
 * A drawing made in this turn has its pictures already - the socket sent them
 * before the call was rendered. One read back from the transcript asks the image
 * route for each. A picture that cannot be had after a few attempts is left out
 * rather than holding the drawing back for ever.
 */
function useVisualImages(
  conversationId: string | null,
  wanted: Record<string, string>,
  done: boolean,
): { uris: Record<string, string>; ready: boolean } {
  const stored = useVisualImagesStore((state) => state.images);
  const [gaveUp, setGaveUp] = useState(false);
  const uris: Record<string, string> = {};
  const missing: [string, string][] = [];
  for (const [name, owner] of Object.entries(wanted)) {
    const uri = stored[owner]?.[name];
    if (uri !== undefined) uris[name] = uri;
    else missing.push([name, owner]);
  }
  // A string, so the effect below runs when the set of missing pictures changes
  // rather than on every render's fresh array.
  const key = JSON.stringify(missing);
  useEffect(() => {
    const pending = JSON.parse(key) as [string, string][];
    if (!done || conversationId === null || pending.length === 0) return;
    let cancelled = false;
    void (async () => {
      for (const [name, owner] of pending) {
        for (let attempt = 0; attempt < IMAGE_ATTEMPTS && !cancelled; attempt += 1) {
          try {
            addVisualImages(owner, { [name]: await getVisualImage(conversationId, owner, name) });
            break;
          } catch {
            await new Promise((resolve) => setTimeout(resolve, 1000));
          }
        }
      }
      if (!cancelled) setGaveUp(true);
    })();
    return () => {
      cancelled = true;
    };
  }, [conversationId, key, done]);
  return { uris, ready: missing.length === 0 || gaveUp };
}

/** How many of a drawing's errors the panel lists; the first few say what broke. */
const SHOWN_ERRORS = 3;

/**
 * Select the operation from the saved visual's lineage. Keeping this component
 * separate avoids loading permissions for signed-out readers of shared threads.
 */
function SaveToApps({ update, onSave }: { update: boolean; onSave: () => void }) {
  const t = useTranslations("chat.visuals");
  const mayPublish = usePermissions().can(update ? Perm.artifactsEdit : Perm.artifactsCreate);
  if (!mayPublish) return null;
  const label = update ? t("updateApp") : t("saveToApps");
  return (
    <IconButton aria-label={label} title={label} onClick={onSave}>
      <AppWindow className="size-3.5" />
    </IconButton>
  );
}

function VisualPanel({ call }: { call: ToolCall }) {
  const t = useTranslations("chat.visuals");
  const {
    known,
    conversationId,
    onReport,
    onCompose,
    onSend: send,
    roomSendFor,
  } = useContext(ConversationVisuals);
  const onSend = roomSendFor ? roomSendFor(call) : send;
  const shown = useShown(call, known);
  const nested = useSyncExternalStore(subscribeToNothing, framedElsewhere, () => false);
  const pictures = useVisualImages(
    conversationId,
    shown !== null && shown !== "missing" ? shown.images : NO_IMAGES,
    shown !== null && shown !== "missing" && shown.done,
  );
  const saved = useSavedVisualsStore((state) => state.saved);
  const [code, setCode] = useState(false);
  const workspace = useVisualWorkspace(call.id);
  const workspaceRef = useRef<HTMLDivElement | null>(null);
  const [zoom, setZoom] = useState(1);
  const [fullZoom, setFullZoom] = useState(1);
  const [saving, setSaving] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);
  const [stalled, setStalled] = useState(false);
  const [frameKey, setFrameKey] = useState(0);
  const [followUp, setFollowUp] = useState<string | null>(null);
  // Read when the frame says it has rendered, which can be the same tick as the
  // last error - so a ref, not the state that has not re-rendered yet.
  const errorsSeen = useRef<string[]>([]);
  const reported = useRef(false);
  const thumbnailed = useRef(false);

  // Failed, or finished without drawing - the tool refused it - is no visual,
  // whatever the arguments held; a result still on its way is not a refusal yet.
  if (!mayShow(call)) return null;
  const streaming =
    call.status === "pending" || (shown !== null && shown !== "missing" && !shown.done);
  if (shown === null) {
    return streaming ? <DrawingPlaceholder label={t("drawing")} /> : null;
  }
  if (shown === "missing") {
    return (
      <div className="text-muted-foreground bg-foreground/[0.04] max-w-2xl rounded-2xl px-3 py-2 text-sm">
        {t("baseMissing")}
      </div>
    );
  }
  if (nested) return <VisualCard title={shown.title} kind={shown.kind} content={shown.content} />;
  const unfinished = call.status === "unfinished";
  // Held back until its pictures are here: once its scripts run, a drawing is
  // not written again, and one drawn without them would stay without them.
  const done = shown.done && !unfinished && pictures.ready;
  const content = inlineImages(shown.content, pictures.uris);
  const app = shown.lineage.map((id) => saved[id]).find((entry) => entry !== undefined);
  const savedHere = saved[call.id];
  const label = unfinished
    ? t("unfinished")
    : !shown.done
      ? toolLookupName(call) === REVISE
        ? t("revising")
        : t("drawing")
      : null;

  const reload = () => {
    setStalled(false);
    setErrors([]);
    errorsSeen.current = [];
    setFrameKey((key) => key + 1);
  };
  const onError = (message: string) => {
    if (errorsSeen.current.includes(message)) return;
    errorsSeen.current = [...errorsSeen.current, message];
    setErrors(errorsSeen.current.slice(0, SHOWN_ERRORS));
  };
  // Once, and only while the call is still waiting: a drawing reloaded from the
  // transcript has nobody left to tell.
  const onRendered = () => {
    if (reported.current || call.status !== "running") return;
    reported.current = true;
    onReport?.(call.id, errorsSeen.current);
  };
  // Once, from the session that watched it being drawn: a drawing read back
  // later already has one, or never will from here.
  const onSvg = (markup: string) => {
    if (thumbnailed.current || call.status !== "running" || conversationId === null) return;
    if (shown.kind === "html") return;
    thumbnailed.current = true;
    keepThumbnail(conversationId, call.id, shown.kind === "svg" ? content : markup);
  };
  // The first request stands until the person sends or dismisses it: a drawing
  // that could swap the text a moment before the click on Send would be choosing
  // what the person says.
  const offerFollowUp = onSend
    ? (text: string) => setFollowUp((current) => current ?? text)
    : undefined;
  const copyImage = async () => {
    try {
      await copySvgImage(content);
      toast.success(t("imageCopied"), visualToastOptions(workspaceRef.current));
    } catch {
      toast.error(t("copyImageFailed"), visualToastOptions(workspaceRef.current));
    }
  };

  const actions = (
    <>
      <IconButton
        aria-label={code ? t("showVisual") : t("showCode")}
        title={code ? t("showVisual") : t("showCode")}
        onClick={() => setCode((value) => !value)}
      >
        {code ? <Shapes className="size-3.5" /> : <Code2 className="size-3.5" />}
      </IconButton>
      {done && shown.kind === "svg" && (
        <IconButton aria-label={t("copyImage")} title={t("copyImage")} onClick={copyImage}>
          <Copy className="size-3.5" />
        </IconButton>
      )}
      {done && (
        <VisualDownload
          title={shown.title}
          kind={shown.kind}
          content={content}
          workspaceRef={workspaceRef}
        />
      )}
      {done && conversationId !== null && (
        <SaveToApps update={app !== undefined} onSave={() => setSaving(true)} />
      )}
      <IconButton
        data-tour="chat-visual-workspace"
        aria-label={t("openWorkspace")}
        title={t("openWorkspace")}
        onClick={() => workspace.show()}
      >
        <PanelRightOpen className="size-3.5" />
      </IconButton>
    </>
  );

  // Under the drawing, never over it: a drawing has buttons of its own, and a
  // row floating on its corner covered them. Shown while the pointer is on the
  // drawing, a button in it has keyboard focus or one of its menus is open; its
  // room is kept, so nothing moves when it appears. Beside the chat the same
  // actions sit in the panel's header.
  const bar = (
    <div className="text-muted-foreground hidden shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-hover/visual:opacity-100 has-[:focus-visible]:opacity-100 has-[[data-state=open]]:opacity-100 md:flex">
      {savedHere && (
        <Link
          href={savedHere.url}
          className="text-foreground hover:bg-foreground/10 shrink-0 rounded-full px-2 py-0.5 text-xs font-medium"
        >
          {t("savedBadge", { version: savedHere.version })}
        </Link>
      )}
      {errors.length > 0 && onCompose && !streaming && (
        // What the drawing reported already went to the turn that drew it;
        // this hands it to the composer for a person who wants it fixed.
        <IconButton
          aria-label={t("fixIt")}
          title={`${t("renderError")}: ${errors[0]}`}
          onClick={() =>
            onCompose(
              t("fixItPrompt", { title: shown.title, id: call.id, errors: errors.join("\n") }),
            )
          }
        >
          <Wrench className="text-destructive size-3.5" />
        </IconButton>
      )}
      {actions}
      {!code && (
        <>
          <span aria-hidden className="bg-border mx-1 h-4 w-px" />
          <VisualZoom zoom={zoom} onZoom={setZoom} />
        </>
      )}
    </div>
  );

  return (
    // No card around it (#2302): a drawing is part of the answer, so it sits in
    // the transcript the way a paragraph does, its actions in a row under it.
    // At most a column's width: a drawing set across the whole conversation
    // dwarfs the answer it illustrates. Opened beside the chat it takes the room
    // it needs.
    <div
      data-tour="chat-visual"
      role="figure"
      aria-label={shown.title}
      className="group/visual relative w-full max-w-2xl min-w-0"
    >
      <VisualWorkspace
        layerRef={workspaceRef}
        visualId={call.id}
        title={shown.title}
        content={shown.content}
        code={code}
        onCodeChange={setCode}
        actions={
          <>
            {!code && <VisualZoom zoom={fullZoom} onZoom={setFullZoom} />}
            {done && (
              <VisualDownload
                title={shown.title}
                kind={shown.kind}
                content={content}
                workspaceRef={workspaceRef}
              />
            )}
            {done && conversationId !== null && (
              <SaveToApps update={app !== undefined} onSave={() => setSaving(true)} />
            )}
          </>
        }
        dialogs={
          saving &&
          conversationId !== null && (
            <VisualSaveDialog
              open
              onOpenChange={setSaving}
              conversationId={conversationId}
              visualId={call.id}
              title={shown.title}
              updates={app?.name ?? null}
              workspaceRef={workspaceRef}
            />
          )
        }
      >
        {stalled ? (
          <div className="bg-foreground/[0.04] text-muted-foreground relative flex flex-col items-center gap-2 rounded-xl px-3 py-10 text-sm">
            {t("stalled")}
            <button
              type="button"
              onClick={reload}
              className="text-foreground inline-flex items-center gap-1.5 text-xs font-medium"
            >
              <RotateCw className="size-3.5" aria-hidden />
              {t("reload")}
            </button>
          </div>
        ) : (
          <div
            className={cn(
              "relative rounded-xl transition-colors",
              workspace.open && "h-full",
              !done && "bg-foreground/[0.03]",
            )}
          >
            <ViewportVisualFrame
              active={workspace.open}
              watchdogPaused={code}
              key={frameKey}
              kind={shown.kind}
              title={shown.title}
              content={content}
              done={done}
              height={shown.height}
              aspect={shown.kind === "svg" ? svgAspect(shown.content) : null}
              zoom={workspace.open ? fullZoom : zoom}
              fill={workspace.open}
              onError={onError}
              onRendered={onRendered}
              onSvg={onSvg}
              onStall={() => setStalled(true)}
              onFollowUp={
                offerFollowUp &&
                ((text) => {
                  workspace.close();
                  offerFollowUp(text);
                })
              }
            />
            {!workspace.open && (
              // A tap anywhere on the preview, on a phone; the toolbar's own
              // button is the one keyboards and screen readers reach.
              <button
                type="button"
                aria-hidden
                tabIndex={-1}
                onClick={() => workspace.show()}
                className="absolute inset-0 md:hidden"
              />
            )}
          </div>
        )}
      </VisualWorkspace>
      {(label !== null || !workspace.open) && (
        <div data-visual-bar className="mt-1 flex min-h-8 items-center gap-2">
          <p
            className={cn(
              "text-muted-foreground min-w-0 flex-1 truncate text-xs",
              label !== null && !shown.done && !unfinished && "shimmer-text",
            )}
          >
            {label}
          </p>
          {!workspace.open && bar}
        </div>
      )}
      {followUp !== null && onSend && (
        <FollowUpRequest
          text={followUp}
          onSend={() => {
            onSend(followUp);
            setFollowUp(null);
          }}
          onEdit={
            onCompose
              ? () => {
                  onCompose(followUp);
                  setFollowUp(null);
                }
              : undefined
          }
          onDismiss={() => setFollowUp(null)}
        />
      )}
    </div>
  );
}

/**
 * What a drawing asked to send, waiting for the person (#2302).
 *
 * The drawing's script runs and may have read hostile input, so a control in it
 * can only ask: the words are shown here, outside its frame, and go to the
 * conversation as the person's message only when they click Send - a click the
 * frame cannot make for them. Edit hands the words to the composer instead.
 */
export function FollowUpRequest({
  text,
  onSend,
  onEdit,
  onDismiss,
}: {
  text: string;
  onSend: () => void;
  onEdit?: () => void;
  onDismiss: () => void;
}) {
  const t = useTranslations("chat.visuals");
  return (
    <div
      role="group"
      aria-label={t("followUpLabel")}
      className="bg-foreground/[0.05] mt-2 rounded-2xl px-3 py-2.5"
    >
      <p className="text-muted-foreground flex items-center gap-1.5 text-xs">
        <CornerDownRight className="size-3.5 shrink-0" aria-hidden />
        {t("followUpAsks")}
      </p>
      {/* Every word of it, scrolling when it is long: what is sent is exactly
          what was shown, never a tail a clamp hid. */}
      <p
        data-testid="follow-up-text"
        className="text-foreground mt-1 max-h-48 scrollbar-thin overflow-y-auto text-sm break-words whitespace-pre-wrap"
      >
        {text}
      </p>
      <div className="mt-2 flex flex-wrap justify-end gap-1.5">
        <Button variant="ghost" size="sm" onClick={onDismiss}>
          {t("followUpDismiss")}
        </Button>
        {onEdit && (
          <Button variant="outline" size="sm" onClick={onEdit}>
            <Pencil aria-hidden />
            {t("followUpEdit")}
          </Button>
        )}
        <Button size="sm" onClick={onSend}>
          <ArrowUp aria-hidden />
          {t("followUpSend")}
        </Button>
      </div>
    </div>
  );
}

/**
 * A visual where its frame cannot be: its title, and an SVG as a picture.
 *
 * An SVG shown through `<img>` runs no script, so it is safe on any page; a page
 * or a diagram needs the frame, and is named rather than drawn.
 */
function VisualCard({
  title,
  kind,
  content,
}: {
  title: string;
  kind: VisualKind;
  content: string;
}) {
  const t = useTranslations("chat.visuals");
  return (
    <div className="border-border bg-background w-full max-w-2xl min-w-0 overflow-hidden rounded-2xl border">
      {kind === "svg" && (
        // A data URI the console made, which `next/image` has nothing to optimise.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(content)}`}
          alt={title}
          className="bg-background block max-h-[28rem] w-full object-contain"
        />
      )}
      <div className="flex min-w-0 items-center gap-2 px-3 py-2">
        <Shapes className="text-muted-foreground size-4 shrink-0" aria-hidden />
        <span className="text-foreground min-w-0 truncate text-sm font-medium">{title}</span>
        {kind !== "svg" && (
          <span className="text-muted-foreground ml-auto shrink-0 text-xs">
            {t("openInConsole")}
          </span>
        )}
      </div>
    </div>
  );
}

/**
 * The drawing before a line of it has arrived: the box it will be drawn in, at
 * the frame's own starting height, with the same outline and caption the frame
 * shows while it streams - so the frame takes its place without a jump.
 */
function DrawingPlaceholder({ label }: { label: string }) {
  return (
    <div data-drawing-placeholder className="motion-safe:animate-in motion-safe:fade-in-0">
      <div
        className="bg-foreground/[0.03] relative w-full overflow-hidden rounded-xl"
        style={{ height: DEFAULT_HEIGHT }}
      >
        <PreviewSkeleton live className="rounded-xl bg-transparent" />
      </div>
      <p className="shimmer-text text-muted-foreground mt-1.5 text-xs">{label}</p>
    </div>
  );
}

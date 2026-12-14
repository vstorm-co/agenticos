"use client";

import { NATIVE_CHOICE } from "@/components/ui/control-styles";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import {
  ExternalLink,
  Globe,
  Hand,
  ListChecks,
  Lock,
  MessageSquarePlus,
  MoreHorizontal,
  Monitor,
  PanelRightOpen,
  Undo2,
  X,
} from "lucide-react";
import { useTranslations } from "next-intl";

import type { BrowserCommand } from "@/hooks/use-live-browse";
import type { ConversationEnvironment } from "@/lib/conversation-environments-api";
import { isRunning, type Browse } from "@/lib/browse";
import { cn } from "@/lib/utils";
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuCheckboxItem,
} from "@/components/ui/dropdown-menu";
import { useChanged } from "@/hooks/use-changed";
import { useAuthStore } from "@/stores";
import { BrowserNavigation } from "./browser-navigation";
import { BrowserCommentLayer, type PageComment } from "./browser-comment";
import type { BrowseOutcome } from "@/types/chat";
import { OUTCOME_TONE, StepTimeline } from "./browser-view";
import type { EnvironmentTabs } from "@/lib/environment-stream";
import { BrowserPageTabs } from "./browser-page-tabs";
import { LiveViewport } from "./live-viewport";

/** What a person may do with the browser, as the window offers it. */
export interface BrowseControl {
  /** Whether this person may drive the browser at all - the server's answer. */
  canControl: boolean;
  /** Whether a sign-in they make while holding it may be kept for later browses (#2129). */
  canRemember?: boolean;
  send: (command: BrowserCommand) => void;
}

/** The host a browse is on, or null before it has a page. */
export function hostOf(url: string | null): string | null {
  if (!url) return null;
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

/** What follows the host in the address bar - the path and query - or "" at the root or for an address that is not a URL. */
function pathOf(url: string): string {
  try {
    const parsed = new URL(url);
    const rest = `${parsed.pathname}${parsed.search}`;
    return rest === "/" ? "" : rest;
  } catch {
    return "";
  }
}

/** One square control in the window's chrome. */
function ChromeButton({
  label,
  onClick,
  pressed,
  className,
  children,
}: {
  label: string;
  onClick: () => void;
  pressed?: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      aria-pressed={pressed}
      title={label}
      className={cn(
        "text-foreground/70 hover:text-foreground hover:bg-foreground/[0.08] flex size-8 shrink-0 items-center justify-center rounded-lg transition-colors",
        pressed && "text-foreground bg-foreground/[0.08]",
        className,
      )}
    >
      {children}
    </button>
  );
}

/**
 * Who holds the browser and how to change that, for this person.
 *
 * `asked` covers the gap between pressing Take over and the browser answering:
 * the agent finishes the step in flight first, and a button that stayed live
 * through that would be pressed again.
 */
function useHold(browse: Browse, control: BrowseControl | null, active: boolean) {
  const user = useAuthStore((state) => state.user);
  const [asked, setAsked] = useState(false);
  if (useChanged(active) && !active) setAsked(false);
  // By id: two viewers can share a name, and each would read the other's hold
  // as their own and get the page's live controls.
  const holding = Boolean(browse.heldById) && browse.heldById === user?.id;
  return {
    holding,
    someoneElse: Boolean(browse.heldBy) && !holding,
    waiting: asked && !browse.heldBy && !browse.controlError && isRunning(browse),
    takeOver: () => {
      setAsked(true);
      control?.send({ type: "take_over" });
    },
    giveBack: (remember: boolean) => {
      setAsked(false);
      control?.send({ type: "give_back", remember });
    },
  };
}

/**
 * The agent's pointer, where it is about to press - as a desktop agent shows it.
 *
 * Positioned in fractions of the picture, so it lands on the same element at
 * whatever size the picture is drawn. It glides from the last place it pressed
 * to the next, labelled the way a collaborator's cursor is, and each step draws
 * a ring that opens and fades, keyed on the step so a second press on the same
 * spot still shows. The ring holds its last frame - invisible - rather than
 * snapping back: without that it stayed on the page as a blue disc.
 */
export function AgentCursor({ pointer }: { pointer: { x: number; y: number; step: number } }) {
  const t = useTranslations("chat");
  return (
    <span
      aria-hidden
      data-testid="agent-cursor"
      className="pointer-events-none absolute inset-0 z-10 motion-safe:transition-transform motion-safe:duration-300 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)]"
      style={{ transform: `translate(${pointer.x * 100}%, ${pointer.y * 100}%)` }}
    >
      <span
        key={pointer.step}
        className="absolute -top-5 -left-5 size-10 rounded-full border-2 border-sky-500 opacity-0 motion-safe:animate-[agent-click_650ms_ease-out_1_forwards]"
      />
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        className="relative -translate-x-[2px] -translate-y-[1px] drop-shadow-[0_0_4px_rgba(14,165,233,0.5)]"
      >
        <path
          d="M4 2.5 L4 19.5 L8.6 15.2 L11.6 21.5 L14.4 20.2 L11.5 14.1 L17.8 14.1 Z"
          fill="#fff"
          stroke="#38bdf8"
          strokeWidth="1.8"
          strokeLinejoin="round"
        />
      </svg>
      <span className="border-border/60 bg-background/90 text-foreground absolute top-4 left-3 rounded-full border px-1.5 py-0.5 text-[10px] font-medium whitespace-nowrap shadow-sm">
        {t("browserAgentCursor")}
      </span>
    </span>
  );
}

/** A completed session's outcome, kept in the chrome rather than over the page. */
function OutcomeBadge({ outcome }: { outcome: BrowseOutcome }) {
  const t = useTranslations("chat");
  return (
    <span
      className={cn(
        "bg-foreground/[0.04] mr-1 rounded-md px-2 py-1 text-[11px] font-medium",
        OUTCOME_TONE[outcome],
      )}
      data-testid="browse-outcome"
    >
      {t(`browserOutcome.${outcome}`)}
    </span>
  );
}

/** How long the window must keep a size before the page is laid out again. */
const FIT_SETTLE_MS = 250;

/**
 * Asks the browser to lay the page out at the size of the window showing it.
 *
 * What makes this a browser rather than a thumbnail: the site's own layout runs
 * for this window, and the picture comes back at its size and density, drawn
 * 1:1. Sent only by someone who may drive the browse - the size is the tab's,
 * shared by everyone watching - and after the window has kept a size for a
 * moment, so dragging the panel's edge does not lay the page out sixty times.
 * The browser applies it between steps.
 */
function useFitPage(control: BrowseControl | null, pageIdentity: string | null) {
  const ref = useRef<HTMLDivElement>(null);
  const [asked, setAsked] = useState<{ width: number; height: number } | null>(null);
  const send = control?.send;
  useEffect(() => {
    const element = ref.current;
    if (!element || !send) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let last = "";
    const fit = () => {
      // BrowserCommand rejects larger sizes; waiting for a rejected fit would
      // hide the first frame until the viewer timeout on large monitors.
      const width = Math.min(1600, Math.max(320, Math.round(element.clientWidth)));
      const height = Math.min(2000, Math.max(320, Math.round(element.clientHeight)));
      const scale: 1 | 2 = window.devicePixelRatio >= 1.5 ? 2 : 1;
      const size = `${width}x${height}@${scale}`;
      if (size === last) return;
      last = size;
      setAsked({ width: width * scale, height: height * scale });
      send({ type: "resize", width, height, scale });
    };
    const observer = new ResizeObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(fit, FIT_SETTLE_MS);
    });
    observer.observe(element);
    fit();
    return () => {
      clearTimeout(timer);
      observer.disconnect();
    };
  }, [send, pageIdentity]);
  return { ref, asked };
}

/** How long a window waits for a picture of its own size before showing what it has. */
const FIRST_FIT_MS = 6000;

/**
 * Whether the picture can be shown: once a frame has arrived at both dimensions
 * this window asked for, or once waiting for one has taken too long.
 *
 * The browser opens the tab at a default size and the window's own arrives a
 * moment later, applied between the agent's steps - so the first frames are a
 * wider page shrunk into the column, small type that snaps to the real layout
 * when the right size lands. Holding the picture back until then is the
 * difference between a browser opening and a thumbnail being swapped. Latched:
 * once shown, a later frame of another size (the window resized) shows too.
 */
function useFitted(
  image: string | null,
  asked: { width: number; height: number } | null,
  waiting: boolean,
): boolean {
  const [fitted, setFitted] = useState(false);
  useEffect(() => {
    if (!waiting || fitted) return;
    const timer = setTimeout(() => setFitted(true), FIRST_FIT_MS);
    return () => clearTimeout(timer);
  }, [waiting, fitted]);
  useEffect(() => {
    if (!waiting || fitted || asked === null || !image) return;
    const probe = new Image();
    probe.onload = () => {
      // Within a couple of pixels: a scrollbar or rounding is not a wrong size.
      if (
        Math.abs(probe.naturalWidth - asked.width) <= 2 &&
        Math.abs(probe.naturalHeight - asked.height) <= 2
      )
        setFitted(true);
    };
    probe.src = image;
  }, [image, asked, waiting, fitted]);
  return fitted || !waiting;
}

/**
 * The agent's browser, drawn as a browser: a tab, an address bar, the page.
 *
 * The one view of a browse. The chat draws it under the agent's message (and
 * beside the chat when somebody opens it in the panel), and the link a channel posts opens it
 * on a page of its own - so what somebody watches,
 * and where they take over, is the same window wherever they arrived from. The
 * page has the room; activity stays in the conversation and the full list of
 * steps is available from the browser menu.
 *
 * `control` is null where nobody can drive this browse from here: a finished
 * one, or one whose run is not known yet.
 */
export function BrowserWindow({
  browse,
  surface = "browser",
  controlState,
  tabs,
  onActivateTab,
  selectingTab = false,
  control,
  onClose,
  onOpenPanel,
  newTabHref,
  waitForFit = false,
  onComment,
  menuItems,
  active = true,
}: {
  browse: Browse;
  surface?: "browser" | "desktop";
  /** Fresh physical control state for a retained environment, distinct from this socket’s own ACK. */
  controlState?: ConversationEnvironment["control"];
  tabs?: EnvironmentTabs | null;
  onActivateTab?: (id: string) => void;
  selectingTab?: boolean;
  control: BrowseControl | null;
  onClose?: () => void;
  /** Move this browse from under the message into the chat's side panel. */
  onOpenPanel?: () => void;
  /** Where the same browse opens on a page of its own, where that is somewhere else. */
  newTabHref?: string;
  /** Hold the picture back until a frame of this window's size arrives - see `useFitted`. */
  waitForFit?: boolean;
  /** Where a comment on a spot of the page goes - the chat's composer; none, no button. */
  onComment?: (comment: PageComment) => void;
  menuItems?: ReactNode;
  /** The frame owns visibility; hiding it dismisses portalled controls. */
  active?: boolean;
}) {
  const t = useTranslations("chat");
  const tb = useTranslations("browse");
  const ta = useTranslations("meetings.account");
  const tc = useTranslations("common");
  const tabId = useId();
  const menuLabel = menuItems === undefined ? t("browserMenu") : t("environmentView.options");
  const heading = surface === "desktop" ? t("environmentView.desktopTitle") : t("browserHeading");
  const [menuOpen, setMenuOpen] = useState(false);
  if (useChanged(active) && !active) setMenuOpen(false);
  const [showSteps, setShowSteps] = useState(false);
  const [remember, setRemember] = useState(false);
  const [commenting, setCommenting] = useState(false);
  const hold = useHold(browse, control, active);
  const running = isRunning(browse);
  const host = hostOf(browse.url);
  const secure = browse.url?.startsWith("https:") ?? false;
  const forMeetings = browse.runId?.startsWith("sign-in-meet-") === true;
  const canSave = !forMeetings || (secure && host === "meet.google.com");
  const handBack = forMeetings
    ? remember && canSave
      ? ta("connect")
      : tc("cancel")
    : tb("giveBack");
  const canDrive = active && running && control !== null && control.canControl;
  const showNavigation = browse.navigable && (canDrive || menuItems !== undefined);
  const canFit =
    canDrive &&
    surface === "browser" &&
    (controlState === undefined || controlState === "none" || hold.holding);
  const { ref: pageRef, asked } = useFitPage(canFit ? control : null, tabs?.active_tab_id ?? null);
  const fitted = useFitted(browse.image, asked, waitForFit && canFit);
  const controlLabel =
    hold.holding && canDrive
      ? tb("youControl")
      : controlState === "human" || hold.someoneElse
        ? tb("otherViewerControls")
        : controlState === "agent" || (controlState === undefined && running)
          ? tb("agentControls")
          : null;
  // Pointing at the page and driving it are two gestures on one picture; while
  // somebody holds the tab, a click is theirs to send to it.
  const canComment = onComment !== undefined && browse.image !== null && fitted && !hold.holding;

  return (
    <section
      aria-label={heading}
      className="bg-background @container/browser-window flex h-full min-h-0 min-w-0 flex-col"
    >
      {tabs && tabs.tabs.length > 0 && onActivateTab && (
        <BrowserPageTabs
          tabs={tabs}
          disabled={selectingTab || !canDrive || (controlState !== "none" && !hold.holding)}
          onActivate={onActivateTab}
          id={tabId}
          panelId={`${tabId}-page`}
        />
      )}
      <div className="bg-muted/25 border-border flex shrink-0 flex-wrap items-center gap-1.5 border-b p-1.5 @min-[640px]/browser-window:flex-nowrap">
        <div className="flex min-w-0 flex-1 items-center">
          {showNavigation ? (
            <BrowserNavigation
              url={browse.url}
              holding={hold.holding && canDrive}
              send={control?.send}
            />
          ) : (
            <div
              className="bg-muted/80 flex h-9 min-w-0 flex-1 items-center justify-center gap-2 rounded-full px-3 text-xs"
              title={browse.url ?? undefined}
            >
              {surface === "desktop" ? (
                <Monitor className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
              ) : secure ? (
                <Lock className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
              ) : (
                <Globe className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
              )}
              <h2 className="sr-only">{browse.title || host || heading}</h2>
              <span className="min-w-0 flex-1 truncate">
                {host ? (
                  <>
                    <span className="text-foreground font-medium">{host}</span>
                    <span className="text-muted-foreground">{pathOf(browse.url ?? "")}</span>
                  </>
                ) : (
                  <span className="text-muted-foreground">
                    {surface === "desktop" ? browse.title || heading : t("browserStarting")}
                  </span>
                )}
              </span>
              {running && (
                <span className="flex shrink-0 items-center gap-1.5 text-xs font-medium text-emerald-700 dark:text-emerald-400">
                  <span className="size-1.5 rounded-full bg-emerald-500" aria-hidden />
                  {t("browserLive")}
                </span>
              )}
            </div>
          )}
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          {browse.outcome && <OutcomeBadge outcome={browse.outcome} />}
          {canComment && (
            <ChromeButton
              label={t("browserComment")}
              onClick={() => setCommenting((on) => !on)}
              pressed={commenting}
            >
              <MessageSquarePlus className="size-4" />
            </ChromeButton>
          )}
          <DropdownMenu open={active && menuOpen} onOpenChange={setMenuOpen}>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                aria-label={menuLabel}
                title={menuLabel}
                className="text-muted-foreground hover:bg-muted hover:text-foreground touch-hit flex size-8 shrink-0 items-center justify-center rounded-full"
              >
                <MoreHorizontal className="size-4" aria-hidden />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {menuItems}
              <DropdownMenuCheckboxItem checked={showSteps} onCheckedChange={setShowSteps}>
                <ListChecks className="mr-2 size-4" aria-hidden />
                {t("browserShowSteps", { count: browse.steps.length })}
              </DropdownMenuCheckboxItem>
              {newTabHref && (
                <DropdownMenuItem asChild>
                  <a href={newTabHref} target="_blank" rel="noreferrer">
                    <ExternalLink className="size-4" aria-hidden />
                    {t("browserOpenNewTab")}
                  </a>
                </DropdownMenuItem>
              )}
              {onOpenPanel && (
                <DropdownMenuItem onSelect={onOpenPanel}>
                  <PanelRightOpen className="size-4" aria-hidden />
                  {t("browserOpenPanel")}
                </DropdownMenuItem>
              )}
              {onClose && (
                <DropdownMenuItem onSelect={onClose}>
                  <X className="size-4" aria-hidden />
                  {t("browserClose")}
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>

      {showNavigation && <h2 className="sr-only">{browse.title || host || heading}</h2>}
      {browse.controlError && (
        <p role="alert" className="text-destructive border-b px-3 py-2 text-sm">
          {browse.controlError}
        </p>
      )}
      {/* While holding: keep the sign-in made here for later browses, offered
          only to the person the run acts for - the server says who that is. */}
      {hold.holding && forMeetings && !canSave && (
        <p className="border-b px-3 py-2 text-sm">{ta("steps")}</p>
      )}
      {hold.holding && control?.canRemember && host && canSave && (
        <label className="border-border flex cursor-pointer items-center gap-2 border-b px-3 py-2 text-sm">
          <input
            type="checkbox"
            checked={remember}
            onChange={(event) => setRemember(event.target.checked)}
            className={cn(NATIVE_CHOICE, "size-4")}
          />
          <span>{forMeetings ? ta("remember") : tb("rememberSignIn", { site: host })}</span>
        </label>
      )}
      {browse.kept && !hold.holding && (
        <p className="text-muted-foreground border-border border-b px-3 py-1.5 text-xs">
          {forMeetings ? ta("connected") : tb("signInKept", { site: browse.kept })}
        </p>
      )}
      {browse.needs && running && (
        <div className="border-border bg-warning/15 border-b px-3 py-2 text-sm">
          <span className="text-warning-ink font-medium">{tb("needsYou")}</span>{" "}
          {/* Model-written - rendered as text. */}
          <span className="text-foreground/80">{browse.needs}</span>
        </div>
      )}
      {browse.heldBy && !hold.holding && running && (
        <p className="text-muted-foreground border-border border-b px-3 py-1.5 text-xs">
          {tb("heldBy", { name: browse.heldBy })}
        </p>
      )}

      {/* The page, edge to edge, the way a browser draws one: the window has
          asked for the page to be laid out at its own size (see `useFitPage`),
          so the picture fills it 1:1 rather than being a laptop screen shrunk
          into a column. Activity does not cover the page. */}
      <div
        ref={pageRef}
        id={`${tabId}-page`}
        role={tabs?.tabs.length ? "tabpanel" : undefined}
        aria-labelledby={
          tabs?.active_tab_id
            ? `${tabId}-${tabs.tabs.findIndex((tab) => tab.id === tabs.active_tab_id)}`
            : undefined
        }
        className="bg-background relative min-h-0 flex-1 overflow-hidden"
      >
        <div className="h-full scrollbar-thin overflow-y-auto">
          {browse.image && fitted ? (
            // The comment picker sits beside the remote screen rather than inside
            // it: a form within `role="application"` is one a screen reader
            // cannot reach.
            <div className="relative">
              <LiveViewport
                browse={browse}
                surface={surface}
                holding={hold.holding && canDrive}
                onCommand={(command) => control?.send(command)}
                flush
                overlay={
                  running && browse.pointer && !hold.holding ? (
                    <AgentCursor pointer={browse.pointer} />
                  ) : null
                }
              />
              {commenting && canComment && onComment && (
                <BrowserCommentLayer
                  image={browse.image}
                  url={browse.url}
                  onComment={onComment}
                  onDone={() => setCommenting(false)}
                />
              )}
            </div>
          ) : (
            <div
              role="status"
              className="text-muted-foreground flex h-full flex-col items-center justify-center gap-3 p-5 text-center text-xs"
            >
              <span className="bg-muted/50 border-border/60 flex size-10 items-center justify-center rounded-xl border">
                <Globe className="size-5 opacity-50" aria-hidden />
              </span>
              <span className="max-w-64 leading-relaxed">
                {running ? t("browserWaitingForFrame") : t("browserNoPreview")}
              </span>
            </div>
          )}
        </div>
      </div>

      {/* Who drives, and the hand-over, under the page: a bar the eye finds at
          the foot of the surface rather than one more icon in its toolbar. */}
      {(controlLabel !== null || canDrive) && (
        <div
          data-control-bar
          className="bg-foreground text-background m-2 flex min-h-11 shrink-0 items-center gap-2 rounded-xl py-1.5 pr-1.5 pl-3"
        >
          <span role="status" className="min-w-0 flex-1 truncate text-xs font-medium">
            {controlLabel}
          </span>
          {canDrive &&
            (hold.holding ? (
              <button
                type="button"
                aria-label={handBack}
                title={handBack}
                onClick={() => {
                  hold.giveBack(remember && canSave);
                  // Consent to keep a sign-in is for this hand-back only; the next
                  // take-over asks again rather than inheriting a tick.
                  setRemember(false);
                }}
                aria-pressed
                className="bg-background text-foreground hover:bg-background/90 touch-hit inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-xs font-medium"
              >
                <Undo2 className="size-3.5" aria-hidden />
                {handBack}
              </button>
            ) : hold.someoneElse || controlState === "human" ? null : (
              <button
                type="button"
                aria-label={hold.waiting ? tb("takingOver") : tb("takeOver")}
                onClick={hold.takeOver}
                disabled={hold.waiting}
                title={hold.waiting ? tb("takingOverShort") : tb("takeOverHint")}
                aria-pressed={false}
                className="bg-background text-foreground hover:bg-background/90 touch-hit inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-xs font-medium disabled:opacity-60"
              >
                <Hand className="size-3.5" aria-hidden />
                {hold.waiting ? tb("takingOverShort") : tb("takeOver")}
              </button>
            ))}
        </div>
      )}

      {showSteps && (
        <div className="bg-background border-border max-h-[40%] min-h-0 scrollbar-thin space-y-3 overflow-y-auto border-t p-4">
          {browse.goal && (
            <p className="text-foreground/80 text-sm leading-relaxed">
              <span className="text-muted-foreground font-medium">{t("browserGoal")} · </span>
              {browse.goal}
            </p>
          )}
          {browse.detail && (
            <p className="text-muted-foreground text-xs leading-relaxed">{browse.detail}</p>
          )}
          {browse.steps.length > 0 ? (
            <StepTimeline browse={browse} />
          ) : (
            <p className="text-muted-foreground text-sm">{t("browserNoSteps")}</p>
          )}
        </div>
      )}
    </section>
  );
}

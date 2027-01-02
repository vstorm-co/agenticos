import { z } from "zod";
import { toolLookupName } from "@/lib/tool-identity";
import type { BrowseOutcome, BrowserFrame, ToolCall } from "@/types/chat";

/**
 * One step the browser took, as the panel lists it.
 *
 * `reason` is what makes a step worth reading rather than a log line: the model
 * says what each action is for, so a person watching can tell a browse heading
 * the wrong way from one taking the long way round.
 */
export interface BrowseStep {
  step: number;
  operation: string;
  target: string | null;
  reason: string | null;
  url: string | null;
}

/**
 * The tools that drive a desktop rather than a browser. Each run that uses one
 * draws the desktop in a window named after its first call - a screenshot, or
 * an action approved in a run of its own - so any of them can carry a window.
 */
export const DESKTOP_TOOLS: ReadonlySet<string> = new Set(["computer_screenshot", "computer_act"]);

/** One `browse_web` call, assembled from its frames. */
export interface Browse {
  callId: string;
  environmentId?: string | null;
  /** The run it belongs to, which addresses its live view; null before it is known. */
  runId?: string | null;
  /**
   * What the browser asked a person to do, while it waits for one (#2128) -
   * cleared once somebody takes it over.
   */
  needs?: string | null;
  /** Who holds the browser right now, while a person does - their name, for showing. */
  heldBy?: string | null;
  /** The same person by id: names are not unique, so this is what says it is you. */
  heldById?: string | null;
  goal: string;
  maxSteps: number | null;
  url: string | null;
  title: string | null;
  steps: BrowseStep[];
  /**
   * The most recent viewport, and nothing older.
   *
   * One image, not a film strip. A browse sends one JPEG per step and a long one
   * would hold thirty of them in memory for a panel that shows the newest -
   * which is the whole of what a live preview is.
   */
  image: string | null;
  /**
   * Which step `image` belongs to.
   *
   * Frames share a socket with the turn's text and a picture can arrive after the
   * step that followed it. Without this the panel would draw the previous page
   * under the current caption - worse than drawing nothing, because it looks
   * right.
   */
  imageStep: number;
  tabId?: string | null;
  nativeId?: string | null;
  resumable?: boolean;
  navigable?: boolean;
  localDesktop?: boolean;
  captureError?: string | null;
  controlError?: string | null;
  outcome: BrowseOutcome | null;
  detail: string | null;
  /** The site a person kept their sign-in to when they handed the browser back (#2129). */
  kept?: string | null;
  /**
   * Where the agent is about to press, as fractions of the viewport - the
   * cursor a person watches move across the page - and the step it belongs to,
   * so each press draws its own click. Absent until the agent points at
   * something, and cleared while a person holds the browser or once it is over.
   */
  pointer?: { x: number; y: number; step: number } | null;
}

function opened(frame: BrowserFrame): Browse {
  const environment = z.uuid().safeParse(frame.environment_id);
  return {
    environmentId: environment.success ? environment.data : null,
    runId: frame.run_id ?? null,
    needs: null,
    heldBy: null,
    heldById: null,
    callId: frame.call_id,
    goal: frame.goal ?? "",
    maxSteps: frame.max_steps ?? null,
    url: frame.url ?? null,
    title: frame.title ?? null,
    steps: [],
    image: null,
    imageStep: -1,
    tabId: frame.tab_id ?? null,
    nativeId: frame.native_id ?? null,
    resumable: frame.resumable === true,
    navigable: frame.navigable === true,
    localDesktop: frame.local_desktop === true,
    controlError: null,
    captureError: null,
    outcome: null,
    detail: null,
  };
}

function applyTo(browse: Browse, frame: BrowserFrame): Browse {
  switch (frame.kind) {
    case "browser_opened":
      return { ...browse, ...opened(frame), steps: browse.steps };
    case "browser_frame":
      // Older than what is on screen: a picture that overtook its own step.
      if (frame.step < browse.imageStep) return browse;
      return {
        ...browse,
        image: frame.detail != null ? null : (frame.image ?? browse.image),
        imageStep: frame.image || frame.detail != null ? frame.step : browse.imageStep,
        captureError: frame.detail ?? (frame.image ? null : browse.captureError),
        url: frame.url ?? browse.url,
        title: frame.title ?? browse.title,
      };
    case "browser_step": {
      const step: BrowseStep = {
        step: frame.step,
        operation: frame.operation ?? "",
        target: frame.target ?? null,
        reason: frame.reason ?? null,
        url: frame.url ?? null,
      };
      // Replaced rather than appended when the step number repeats: a resumed or
      // re-sent frame must not put the same step in the list twice.
      const steps = browse.steps.filter((existing) => existing.step !== frame.step);
      return {
        ...browse,
        steps: [...steps, step].sort((a, b) => a.step - b.step),
        url: frame.url ?? browse.url,
        title: frame.title ?? browse.title,
      };
    }
    case "browser_control_error":
      return { ...browse, controlError: frame.detail ?? null };
    case "browser_needs_person":
      return { ...browse, needs: frame.detail ?? null };
    case "browser_pointer":
      return {
        ...browse,
        pointer:
          frame.x == null || frame.y == null ? null : { x: frame.x, y: frame.y, step: frame.step },
      };
    case "browser_held":
      return {
        ...browse,
        needs: null,
        controlError: null,
        heldBy: frame.by ?? null,
        heldById: frame.by_user_id ?? null,
        pointer: null,
      };
    case "browser_released":
      // A give-back that kept the sign-in says which site (#2129).
      return {
        ...browse,
        heldBy: null,
        heldById: null,
        kept: frame.detail ?? browse.kept ?? null,
      };
    case "browser_finished":
      return {
        ...browse,
        needs: null,
        heldBy: null,
        heldById: null,
        pointer: null,
        outcome: frame.outcome ?? null,
        detail: frame.detail ?? null,
        url: frame.url ?? browse.url,
        title: frame.title ?? browse.title,
      };
  }
}

/**
 * Fold one frame into the browses on screen.
 *
 * Keyed on `call_id`, not on the run: one turn can browse twice, and a panel
 * keyed on the turn would draw the second browse's steps into the first one's
 * list.
 *
 * **A browse is created by `browser_opened` and by nothing else.** The first
 * version of this took any frame for an unknown id, on the reasoning that a
 * socket which reconnected mid-browse should still show what it could. That was
 * the wrong trade once the turn boundaries started clearing `browses`: a
 * background delegation from the previous turn emits a step after `doSend` or a
 * conversation switch has cleared them, and a reducer that reconstructs on any
 * frame puts that browse - and its screenshot of somebody else's page - back
 * under the new transcript. A late frame for a browse this turn never opened is
 * dropped.
 */
export function applyBrowserFrame(current: Browse[], frame: BrowserFrame): Browse[] {
  const existing = current.find((browse) => browse.callId === frame.call_id);
  if (!existing) {
    return frame.kind === "browser_opened" ? [...current, applyTo(opened(frame), frame)] : current;
  }
  return current.map((browse) =>
    browse.callId === frame.call_id ? applyTo(browse, frame) : browse,
  );
}

/** Whether a browse is still going, which is what the panel draws a pulse for. */
export function isRunning(browse: Browse): boolean {
  return browse.outcome === null;
}

/** One browse by its `call_id`, or `null` where the turn no longer holds it. */
export function browseById(browses: Browse[], callId: string | null): Browse | null {
  if (callId === null) return null;
  return browses.find((browse) => browse.callId === callId) ?? null;
}

/** Preserve the cached final image while the chat remains authoritative about completion. */
export function withLivePreview(streamed: Browse, live: Browse | null): Browse {
  if (!live || live.callId !== streamed.callId) return streamed;
  if (isRunning(streamed)) return live;
  return {
    ...streamed,
    image: live.image ?? streamed.image,
    imageStep: live.image ? live.imageStep : streamed.imageStep,
  };
}

/**
 * Live preview to fold into the chat's desktop, or `null` to keep the chat copy.
 *
 * An empty snapshot can miss a picture published before the socket subscribed.
 * A capture failure on that socket is not empty: the chat may never have seen
 * the frame, and dropping it leaves stale pixels or Preparing.
 */
export function liveDesktopPreview(streamed: Browse, live: Browse | null): Browse | null {
  if (live?.captureError) {
    // A failure snapshot can omit the hold the chat already recorded. Keep it,
    // or Give back disappears while the control socket is still healthy.
    if (live.heldById || !streamed.heldById) return live;
    return { ...live, heldBy: streamed.heldBy ?? null, heldById: streamed.heldById };
  }
  if (streamed.image != null && live?.image == null) return null;
  return live;
}

/**
 * The paired computer could not be reached, from a capture or from admission
 * before any desktop frame existed.
 */
export function localDesktopDisconnect(detail: string | null | undefined): string | null {
  if (detail == null || detail === "") return null;
  if (
    // i18n-exempt: backend admission sentence, matched and shown as received
    detail.includes("Your computer is not connected") ||
    // i18n-exempt: backend capture timeout sentence, matched and shown as received
    detail.includes("Your computer did not answer in time")
  )
    return detail;
  return null;
}

/** Latest view for each actual tab, bounded independently of the number of actions. */
export function latestBrowserTabs(browses: Browse[]): Browse[] {
  const tabs = new Map<string, Browse>();
  for (const browse of browses) {
    if (!browse.navigable && !browse.nativeId) continue;
    const id = browse.tabId ?? browse.callId;
    tabs.delete(id);
    tabs.set(id, browse);
  }
  return Array.from(tabs.values()).slice(-8);
}

/**
 * The newest desktop preview, local or managed.
 *
 * A later managed run replaces the local screen. Keeping only the local one
 * would restore stale pixels on the next message.
 */
function latestDesktopPreview(browses: readonly Browse[]): Browse | null {
  return (
    browses.findLast(
      (browse) =>
        !browse.navigable &&
        !browse.nativeId &&
        (browse.localDesktop === true || Boolean(browse.environmentId)),
    ) ?? null
  );
}

/**
 * Previews that should survive a follow-up message.
 *
 * Browser tabs already stayed. A desktop is run-scoped, so dropping it hid the
 * screen the person was watching until the next screenshot arrived.
 */
export function retainedChatBrowses(browses: Browse[]): Browse[] {
  const tabs = latestBrowserTabs(browses);
  const desktop = latestDesktopPreview(browses);
  return desktop ? [...tabs, desktop] : tabs;
}

/** Read page identity from the direct tools' stored report, accepting only web links. */
export function recordedBrowserPage(call: Pick<ToolCall, "args" | "result">): {
  url: string | null;
  title: string | null;
} {
  const report =
    typeof call.result === "string"
      ? /^PAGE: (.+) - (https?:\/\/\S+)\s*$/m.exec(call.result)
      : null;
  const candidate = report?.[2] ?? call.args.start_url ?? call.args.url;
  if (typeof candidate !== "string") return { url: null, title: null };
  try {
    const url = new URL(candidate);
    if (url.protocol !== "https:" && url.protocol !== "http:") return { url: null, title: null };
    const title = report?.[1];
    return { url: url.href, title: title && title !== "(untitled)" ? title.slice(0, 300) : null };
  } catch {
    return { url: null, title: null };
  }
}

/** Tools sharing a browser session; individual actions never represent a new tab. */
export const BROWSER_TOOLS: ReadonlySet<string> = new Set([
  "browse_web",
  "browser_open",
  "browser_new_tab",
  "browser_tabs",
  "browser_switch_tab",
  "browser_close_tab",
  "browser_read",
  "browser_click",
  "browser_type",
  "browser_select",
  "browser_scroll",
  "browser_back",
]);

export interface TurnBrowseVisit {
  id: string;
  call: ToolCall;
  browse: Browse | null;
}

/** One transcript card per actual tab, retaining its latest successful page read. */
export function turnBrowseVisits(calls: ToolCall[], browses: Browse[]): TurnBrowseVisit[] {
  const live = new Map(browses.map((browse) => [browse.callId, browse]));
  const visits = new Map<string, TurnBrowseVisit>();
  const desktopLive = calls.some(
    (call) => DESKTOP_TOOLS.has(toolLookupName(call)) && live.has(call.id),
  );
  let active = "main";
  for (const call of calls) {
    const browse = live.get(call.id) ?? null;
    if (DESKTOP_TOOLS.has(toolLookupName(call))) {
      if (browse) visits.set(`desktop:${call.id}`, { id: call.id, call, browse });
      else if (!desktopLive && !visits.has("desktop"))
        visits.set("desktop", { id: call.id, call, browse });
      continue;
    }
    if (!BROWSER_TOOLS.has(toolLookupName(call))) continue;
    if (toolLookupName(call) === "browser_tabs" || toolLookupName(call) === "browser_close_tab") {
      const selected =
        typeof call.result === "string" ? /^\* (\S+):/m.exec(call.result)?.[1] : null;
      if (selected) active = selected;
      continue;
    }
    const page = recordedBrowserPage(call);
    if (toolLookupName(call) === "browser_switch_tab") {
      if (!browse && !page.url) continue;
      if (typeof call.args.tab_id === "string") active = call.args.tab_id;
    }
    if (toolLookupName(call) === "browser_new_tab") {
      const tab = typeof call.result === "string" ? /^TAB: (\S+)/m.exec(call.result)?.[1] : null;
      if (!browse && (!tab || !recordedBrowserPage({ args: {}, result: call.result }).url))
        continue;
      active = tab ?? call.id;
    }
    const liveTab = browse?.tabId ?? browse?.nativeId;
    if (liveTab) active = liveTab;
    const key = `tab:${active}`;
    const previous = visits.get(key);
    visits.set(key, {
      id: previous?.id ?? call.id,
      call: page.url || !previous ? call : previous.call,
      browse: browse ?? previous?.browse ?? null,
    });
  }
  return Array.from(visits.values());
}

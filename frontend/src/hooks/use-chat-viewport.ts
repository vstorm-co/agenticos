"use client";

import { useCallback, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { prefersReducedMotion } from "@/lib/motion";
import { carryMessage } from "@/lib/send-motion";
import { PHONE_QUERY } from "./use-phone-layout";
import type { ChatMessage } from "@/types";
import { useChatReadingStore } from "@/stores/chat-reading-store";

interface ViewportOptions {
  mainChat?: boolean;
  conversationId: string | null;
  messages: readonly ChatMessage[];
  sentTurnId: string | null | undefined;
  /**
   * Whether a sent message moves to the top with room under it for the answer.
   * A room says false (#3902): most of what is sent there is answered by nobody,
   * and the room is read at its newest message, as a messenger is.
   */
  anchorSent?: boolean;
  empty: boolean;
  scroller: RefObject<HTMLDivElement | null>;
  content: RefObject<HTMLDivElement | null>;
  spacer: RefObject<HTMLDivElement | null>;
  dock: RefObject<HTMLDivElement | null>;
}
/** Room left over a line the reader starts from, clear of a phone's floating bar. */
const READ_FROM_INSET = 88;
/** Every this many milliseconds a sent message has a third of its way left to go. */
const CARRY_MS = 120;
type Anchor = { element: HTMLElement; offset: number };
type Mode = "following" | "reading" | "sent";

/** Find the first visible turn without forcing layout of all the offscreen
 * Markdown. Only the turn crossing the top can have an earlier inner anchor. */
export function readingAnchor(transcript: HTMLElement, top: number, bottom: number): Anchor | null {
  const rows = transcript.querySelectorAll<HTMLElement>(
    "[data-message-id], [data-chat-anchor]:not([data-message-id] *)",
  );
  let low = 0;
  let high = rows.length;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (rows.item(middle).getBoundingClientRect().bottom <= top) low = middle + 1;
    else high = middle;
  }
  let containing: Anchor | null = null;
  for (let index = low; index < rows.length; index++) {
    const element = rows.item(index);
    const rect = element.getBoundingClientRect();
    if (rect.top >= bottom) break;
    if (rect.bottom <= top) continue;
    if (rect.top >= top - 1) return { element, offset: rect.top - top };
    containing = { element, offset: rect.top - top };
    for (const part of element.querySelectorAll<HTMLElement>("[data-chat-anchor]")) {
      const bounds = part.getBoundingClientRect();
      if (bounds.top >= bottom) break;
      if (bounds.bottom <= top) continue;
      const inner = { element: part, offset: bounds.top - top };
      if (bounds.top >= top - 1) return inner;
      containing = inner;
    }
  }
  return containing;
}

const INTERACTIVE =
  "a, button, summary, input, textarea, select, label, [role='button'], [contenteditable='true'], [data-chat-question], [data-question-pending]";

/** Whether a wheel turn moves something other than the transcript: a code block
 * or tool output that still has room that way, or a table going sideways. */
function wheelsElsewhere(event: WheelEvent, scroller: HTMLElement): boolean {
  if (Math.abs(event.deltaX) > Math.abs(event.deltaY)) return true;
  let element = event.target instanceof Element ? event.target : null;
  for (; element && element !== scroller; element = element.parentElement) {
    const room =
      event.deltaY < 0
        ? element.scrollTop
        : element.scrollHeight - element.clientHeight - element.scrollTop;
    if (room >= 1 && /auto|scroll/.test(getComputedStyle(element).overflowY)) return true;
  }
  return false;
}

/** One owner for following, intentional sends, reading anchors and dock resizing. */
export function useChatViewport(options: ViewportOptions) {
  // Whether the latest message is more than half a screen below what is in
  // view: the jump-to-latest button shows then, and only then.
  const [behind, setBehind] = useState(false);
  const [mountedScroller, setMountedScroller] = useState<HTMLDivElement | null>(null);
  const current = useRef(options);
  useLayoutEffect(() => {
    current.current = options;
  });
  // A suspended child can attach its DOM after this hook's first layout effect.
  // Ref attachment, rather than a conversation change, starts the controller.
  const bindScroller = useCallback((element: HTMLDivElement | null) => {
    current.current.scroller.current = element;
    setMountedScroller(element);
  }, []);
  const controller = useRef<{
    sent: (id: string) => void;
    latest: (sent?: boolean) => void;
    readFrom: (element: HTMLElement) => void;
  } | null>(null);
  const previousSent = useRef<string | null>(null);
  const readingSent = useRef<string | null>(null);
  const previousConversation = useRef(options.conversationId);

  useLayoutEffect(() => {
    const { scroller, content, spacer, dock } = current.current;
    const scrolling = scroller.current;
    const transcript = content.current;
    const space = spacer.current;
    const docking = dock.current;
    if (!mountedScroller || !scrolling || !transcript || !space || !docking) return;
    const initialSent = current.current.sentTurnId;
    const oldConversation = previousConversation.current;
    const conversation = current.current.conversationId;
    previousConversation.current = conversation;
    const preserveSent =
      oldConversation === conversation || (oldConversation === null && conversation !== null);
    const ownsSent =
      current.current.anchorSent !== false &&
      preserveSent &&
      initialSent &&
      current.current.messages.some(
        (message) =>
          message.role === "user" &&
          [message.id, message.clientMessageId, message.renderKey].includes(initialSent),
      );
    // A new conversation can receive its server id after the reader has already scrolled.
    const resumeReading = ownsSent && readingSent.current === initialSent;
    let mode: Mode = resumeReading ? "reading" : ownsSent ? "sent" : "following";
    let anchor: Anchor | null = null;
    let sentKey: string | null = ownsSent ? initialSent : null;
    let writtenTop: number | null = null;
    let lastTop = scrolling.scrollTop;
    let writtenExtent = scrolling.scrollHeight;
    let touchY: number | null = null;
    let preserveAnchor = false;
    let pointerActive = false;
    let nativeControlScroll = false;
    let releaseFrame: number | null = null;
    // What a press on plain text goes back to when it selected nothing.
    let pressedFrom: Mode | null = null;
    let questionPending = !!transcript.querySelector("[data-question-pending]");
    let hasTranscript = current.current.messages.length > 0;
    // A conversation opened while its last question is still being answered.
    let opening = !ownsSent;
    let pausedForQuestion = false;
    const opens = (id: string) => {
      const first = current.current.messages[0];
      return [first?.id, first?.clientMessageId, first?.renderKey].includes(id);
    };
    const viewportTop = () => scrolling.getBoundingClientRect().top;
    /** Where a sent message stands with its answer under it, and the room left there. */
    const placed = (key: string) => {
      const row = [...transcript.querySelectorAll<HTMLElement>("[data-message-id]")].find(
        (row) => row.dataset.chatMessageKey === key || row.dataset.messageId === key,
      );
      if (!row) return null;
      const offset = scrolling.scrollTop + row.getBoundingClientRect().top - viewportTop();
      // The first message stays where it stands, with the day above it in full.
      const inset = opens(key)
        ? offset
        : Number.parseFloat(getComputedStyle(scrolling).scrollPaddingTop) || 24;
      const contentBelow =
        transcript.getBoundingClientRect().bottom -
        row.getBoundingClientRect().top -
        space.offsetHeight;
      const reserve = scrolling.clientHeight - docking.offsetHeight - contentBelow - inset;
      return { top: offset - inset, reserve: Math.max(0, Math.round(reserve)) };
    };
    /** The question the end of the transcript belongs to, while it is being answered
     * or was sent from here, and while its answer still fits under it. */
    const openTurn = (liveOnly = false): string | null => {
      const { messages, anchorSent, sentTurnId } = current.current;
      if (anchorSent === false) return null;
      const last = messages.at(-1);
      const asked = messages.findLast((message) => message.role === "user");
      if (!last || !asked || asked.runFailed) return null;
      const keys = [asked.clientMessageId, asked.renderKey, asked.id];
      const live = last === asked || last.isStreaming === true;
      if (!live && (liveOnly || !(sentTurnId && keys.includes(sentTurnId)))) return null;
      const key = asked.clientMessageId ?? asked.renderKey ?? asked.id;
      return placed(key)?.reserve ? key : null;
    };
    const remember = () => {
      const top = viewportTop();
      const bottom = top + scrolling.clientHeight;
      anchor = readingAnchor(transcript, top, bottom);
    };
    const write = (top: number) => {
      writtenTop = Math.max(0, top);
      scrolling.scrollTop = writtenTop;
      lastTop = scrolling.scrollTop;
      writtenTop = lastTop;
      writtenExtent = scrolling.scrollHeight;
    };
    // Retarget one animation as lines arrive. Repeated smooth scrollTo calls
    // restart the browser's easing and never catch up to a fast stream.
    let travel: number | null = null;
    let destination = 0;
    let started = 0;
    let origin = 0;
    let duration = 0;
    let carried = false;
    // Set by a send, until its first measure starts the conversation moving.
    let launching = false;
    const stopTravel = () => {
      if (travel !== null) cancelAnimationFrame(travel);
      travel = null;
    };
    const advance = () => {
      travel = null;
      if (mode === "reading" || pointerActive || nativeControlScroll) return;
      const elapsed = Math.max(0, performance.now() - started);
      const left = carried
        ? Math.exp(-elapsed / CARRY_MS)
        : (1 - Math.min(1, elapsed / duration)) ** 4;
      const next = destination - (destination - origin) * left;
      write(next);
      if (left > 0 && destination - next > 1) travel = requestAnimationFrame(advance);
      else {
        write(destination);
        // The answer may have filled the room under the message by now.
        if (mode === "sent") resize();
        report();
      }
    };
    const phone = () => current.current.mainChat && window.matchMedia?.(PHONE_QUERY).matches;
    const follow = (target: number, jump: boolean, carry = false) => {
      if (travel !== null && Math.abs(target - destination) < 1 && !jump) return;
      stopTravel();
      destination = target;
      duration = jump ? 205 : 145;
      carried = carry;
      if (carry) carryMessage();
      origin = scrolling.scrollTop;
      started = performance.now();
      travel = requestAnimationFrame(advance);
    };
    const read = () => {
      stopTravel();
      mode = "reading";
      writtenExtent = scrolling.scrollHeight;
      remember();
    };
    const resize = (jump = false) => {
      // Native scrollIntoView may run before pointerdown. Moving the viewport
      // again before click changes the hit target between press and release.
      if (pointerActive || nativeControlScroll) return;
      const pending = !!transcript.querySelector("[data-question-pending]");
      // An incoming form can add a whole viewport at once. Keep the place the
      // person was reading rather than moving their draft out from under them.
      // An already-pending question on initial history load is not a live arrival.
      if (pending && !questionPending && hasTranscript) {
        pausedForQuestion = true;
        if (mode === "following") {
          write(lastTop);
          read();
        }
      }
      questionPending = pending;
      hasTranscript = current.current.messages.length > 0;
      // The scroller reserves equal gutters for non-overlay scrollbars. The
      // floating dock sits outside it and needs the same inline inset.
      const gutter = (scrolling.offsetWidth - scrolling.clientWidth) / 2;
      const height = docking.offsetHeight;
      // The keyboard can move the dock every frame. Update the scroller's
      // padding and fade together without rendering the conversation again.
      const inset = String(gutter) + "px";
      if (docking.style.getPropertyValue("--chat-scroll-gutter") !== inset)
        docking.style.setProperty("--chat-scroll-gutter", inset);
      const bottom = String(height) + "px";
      const dockChanged = scrolling.style.paddingBottom !== bottom;
      if (dockChanged) {
        scrolling.style.paddingBottom = bottom;
        scrolling.style.setProperty("--chat-dock-height", bottom);
      }
      if (current.current.empty) {
        stopTravel();
        space.style.height = "0px";
        write(0);
        return;
      }
      // Reading history releases automatic positioning, but the end of the
      // scroll range must still let the reader return to the same turn.
      if (opening && hasTranscript) {
        opening = false;
        if (mode === "following") sentKey = openTurn(true);
        if (sentKey) mode = "sent";
      }
      let reserve = 0;
      if (sentKey) {
        const place = placed(sentKey);
        if (place) {
          reserve = place.reserve;
          if (mode === "sent") {
            space.style.height = `${reserve}px`;
            const { top } = place;
            if (
              (launching || jump || travel !== null) &&
              top > scrolling.scrollTop + 1 &&
              !prefersReducedMotion()
            ) {
              // Sent from far above the end: only the last screen of the way is shown.
              if (launching) write(Math.max(scrolling.scrollTop, top - scrolling.clientHeight));
              const carry = launching;
              launching = false;
              if (travel === null) follow(top, jump, carry);
              else {
                // Something above the message changed size on the way: move with it,
                // so the message itself keeps the pace it had.
                const shift = top - destination;
                origin += shift;
                destination = top;
                if (Math.abs(shift) >= 1) write(scrolling.scrollTop + shift);
              }
              return;
            }
            launching = false;
            stopTravel();
            write(top);
            if (reserve === 0) sentKey = null;
            if (reserve === 0) {
              mode =
                pausedForQuestion || !useChatReadingStore.getState().followAnswers
                  ? "reading"
                  : "following";
              remember();
            }
            return;
          }
          if (reserve === 0) sentKey = null;
        } else {
          sentKey = null;
          mode = "reading";
        }
      }
      if (mode === "following") {
        space.style.height = "0px";
        if (scrolling.hasAttribute("data-keyboard-underlay")) {
          // Shrinking the visible area must not pull the transcript up
          // with the floating editor. Leave the new scroll range usable.
          const extent = scrolling.scrollHeight;
          if (!dockChanged && extent !== writtenExtent) report();
          stopTravel();
          writtenExtent = extent;
        } else {
          const extent = scrolling.scrollHeight;
          const bottom = extent - scrolling.clientHeight;
          const live = current.current.messages.at(-1)?.isStreaming;
          if (
            (jump || travel !== null || (phone() && live && !dockChanged && !questionPending)) &&
            bottom > scrolling.scrollTop + 1 &&
            !prefersReducedMotion()
          ) {
            // A scrollbar drag can precede the animation's first write. This
            // growth has already been measured, so the drag is reader intent.
            writtenExtent = extent;
            follow(bottom, jump, launching);
          } else {
            stopTravel();
            write(bottom);
          }
          launching = false;
        }
      } else if (anchor?.element.isConnected) {
        const desired =
          scrolling.scrollTop +
          anchor.element.getBoundingClientRect().top -
          viewportTop() -
          anchor.offset;
        // Collapsing a card must not clamp away the reader's existing position.
        const withoutReserve = scrolling.scrollHeight - space.offsetHeight - scrolling.clientHeight;
        const needed = Math.max(reserve, Math.ceil(desired - withoutReserve));
        // At a fractional device pixel ratio the browser snaps scrollTop and rounds
        // scrollHeight, so one anchor can ask for a pixel less, then a pixel more:
        // each change resizes the transcript and asks again, shaking the page until
        // the reader scrolls. A spacer one pixel too tall shows nothing.
        const kept = space.offsetHeight;
        space.style.height = `${needed === kept - 1 ? kept : needed}px`;
        write(desired);
        if (current.current.mainChat) report();
      } else {
        space.style.height = `${reserve}px`;
        writtenExtent = scrolling.scrollHeight;
        if (current.current.mainChat) report();
      }
    };
    const lockReadingAnchor = (target: Element, restore = true) => {
      // Pointer/click may arrive after the browser scrolls a focused control.
      // Keep an existing lock until a deliberate reader gesture releases it.
      // After "Show less" the preceding text may shrink by several screens.
      // Keep the control under the finger instead of reserving that empty space.
      stopTravel();
      const collapse = target.closest<HTMLElement>('[data-partial-toggle][aria-expanded="true"]');
      if (collapse) {
        mode = "reading";
        anchor = {
          element: collapse,
          offset: collapse.getBoundingClientRect().top - viewportTop(),
        };
      } else if (!preserveAnchor || !anchor?.element.isConnected) {
        read();
        const question = target.closest<HTMLElement>(
          "[data-chat-question], [data-question-pending]",
        );
        if (question)
          anchor = {
            element: question,
            offset: question.getBoundingClientRect().top - viewportTop(),
          };
      }
      preserveAnchor = true;
      if (restore) resize();
    };
    const cancelRelease = () => {
      if (releaseFrame !== null) cancelAnimationFrame(releaseFrame);
      releaseFrame = null;
    };
    const finishPointer = () => {
      // A cancelled press is a touch pan: the next, unrelated release must not follow again.
      pressedFrom = null;
      cancelRelease();
      pointerActive = false;
      nativeControlScroll = false;
      resize();
    };
    const onPointerUp = () => {
      if (pressedFrom !== null && (window.getSelection()?.isCollapsed ?? true)) {
        mode = pressedFrom;
        preserveAnchor = false;
      }
      pressedFrom = null;
      if (pointerActive) {
        cancelRelease();
        releaseFrame = requestAnimationFrame(finishPointer);
      }
    };
    /** Follow again once the reader is at `extent`'s end. A gesture asks this too:
     * going down at the end moves nothing, so no scroll event would say so. */
    const resumeAtEnd = (extent = scrolling.scrollHeight) => {
      if (extent - scrolling.clientHeight - scrolling.scrollTop > 8) return false;
      // At the end of a short turn keep its reserve until the reply fills it.
      sentKey ??= openTurn();
      mode = sentKey ? "sent" : "following";
      return true;
    };
    const onScroll = () => {
      const top = scrolling.scrollTop;
      if (writtenTop !== null && Math.abs(top - writtenTop) < 1) {
        writtenTop = null;
        return;
      }
      if (Math.abs(top - lastTop) < 1) return;
      // Layout can clamp scrollTop before ResizeObserver restores the reading anchor.
      // That synthetic scroll must not replace the anchor with the clamped position.
      if (preserveAnchor) {
        if (scrolling.scrollHeight === writtenExtent) nativeControlScroll = true;
        else resize();
        return;
      }
      // Only a shorter transcript can clamp. A longer one is a streaming answer,
      // and dropping its scroll events would pull the reader back every frame.
      if (scrolling.scrollHeight < writtenExtent) return;
      // The end as last positioned: lines may have arrived since the reader moved.
      if (top > lastTop) resumeAtEnd(writtenExtent);
      else if (top < lastTop - 1) mode = "reading";
      lastTop = top;
      remember();
    };
    const report = () => {
      const below =
        scrolling.scrollHeight - space.offsetHeight - scrolling.clientHeight - scrolling.scrollTop;
      const away = below > scrolling.clientHeight / 2;
      setBehind((previous) => (previous === away ? previous : away));
    };
    const onWheel = (event: WheelEvent) => {
      if (wheelsElsewhere(event, scrolling)) return;
      pressedFrom = null;
      cancelRelease();
      nativeControlScroll = false;
      pointerActive = false;
      preserveAnchor = false;
      if (event.deltaY < 0) read();
      else if (event.deltaY > 0 && !resumeAtEnd() && mode === "sent") read();
    };
    const onTouchStart = (event: TouchEvent) => {
      if (travel !== null) read();
      touchY = event.touches[0]?.clientY ?? null;
    };
    const onTouchMove = (event: TouchEvent) => {
      pressedFrom = null;
      cancelRelease();
      nativeControlScroll = false;
      pointerActive = false;
      preserveAnchor = false;
      const y = event.touches[0]?.clientY;
      if (touchY === null || y === undefined || y === touchY) return;
      if (y > touchY) read();
      else if (!resumeAtEnd() && mode === "sent") read();
    };
    const onKey = (event: KeyboardEvent) => {
      cancelRelease();
      nativeControlScroll = false;
      pointerActive = false;
      if (event.key === "Tab" && preserveAnchor) {
        preserveAnchor = false;
        read();
        return;
      }
      if (["ArrowDown", "PageDown", "End"].includes(event.key)) {
        preserveAnchor = false;
        if (!resumeAtEnd() && mode === "sent") read();
        return;
      }
      if (["ArrowUp", "PageUp", "Home"].includes(event.key)) {
        preserveAnchor = false;
        read();
      } else if (
        ["Enter", " "].includes(event.key) &&
        event.target instanceof Element &&
        event.target.closest("button, summary")
      ) {
        lockReadingAnchor(event.target);
      }
    };
    const onPointer = (event: MouseEvent) => {
      if (event.target === scrolling) {
        cancelRelease();
        nativeControlScroll = false;
        pointerActive = false;
        preserveAnchor = false;
        if (mode === "sent") read();
        return;
      }
      if (
        event.target instanceof Element &&
        ((event.type === "pointerdown" && transcript.contains(event.target)) ||
          event.target.closest("button, summary, input, textarea"))
      ) {
        if (event.type === "pointerdown") {
          pointerActive = true;
          pressedFrom = mode === "reading" || event.target.closest(INTERACTIVE) ? null : mode;
          lockReadingAnchor(event.target, false);
        } else {
          // Click's target is already fixed; restoring now cannot retarget it.
          lockReadingAnchor(event.target, false);
          finishPointer();
        }
      }
    };
    const observer = new ResizeObserver(() => resize());
    observer.observe(transcript);
    // The dock changes the scroller's padding. Watching its content box
    // would feed that write back into the same WebKit resize cycle.
    observer.observe(scrolling, { box: "border-box" });
    observer.observe(docking);
    scrolling.addEventListener("scroll", onScroll, { passive: true });
    scrolling.addEventListener("scroll", report, { passive: true });
    scrolling.addEventListener("wheel", onWheel, { passive: true });
    scrolling.addEventListener("touchstart", onTouchStart, { passive: true });
    scrolling.addEventListener("touchmove", onTouchMove, { passive: true });
    scrolling.addEventListener("keydown", onKey);
    scrolling.addEventListener("pointerdown", onPointer, true);
    transcript.addEventListener("click", onPointer, true);
    window.addEventListener("pointerup", onPointerUp, true);
    window.addEventListener("pointercancel", finishPointer, true);
    controller.current = {
      readFrom: (element) => {
        const above = element.getBoundingClientRect().top - viewportTop();
        // In view already, with everything after it: the newest message stays at the bottom.
        if (above >= 0) return;
        stopTravel();
        mode = "reading";
        write(scrolling.scrollTop + above - READ_FROM_INSET);
        remember();
        report();
      },
      sent: (id) => {
        stopTravel();
        cancelRelease();
        pointerActive = false;
        nativeControlScroll = false;
        preserveAnchor = false;
        sentKey = id;
        pausedForQuestion = false;
        launching = !opens(id);
        mode = "sent";
        resize();
      },
      // Back to the newest message, and following it again from there.
      latest: (sent = false) => {
        cancelRelease();
        launching = sent;
        scrolling.removeAttribute("data-keyboard-underlay");
        pointerActive = false;
        nativeControlScroll = false;
        preserveAnchor = false;
        pausedForQuestion = false;
        // The turn being answered goes back to where sending it put it: the
        // question at the top, the room under it. A longer one is read at its end.
        sentKey = sent ? null : openTurn();
        mode = sentKey ? "sent" : "following";
        resize(true);
        report();
      },
    };
    remember();
    resize();
    report();
    return () => {
      readingSent.current = mode === "reading" ? sentKey : null;
      stopTravel();
      observer.disconnect();
      scrolling.removeEventListener("scroll", onScroll);
      scrolling.removeEventListener("scroll", report);
      scrolling.removeEventListener("wheel", onWheel);
      scrolling.removeEventListener("touchstart", onTouchStart);
      scrolling.removeEventListener("touchmove", onTouchMove);
      scrolling.removeEventListener("keydown", onKey);
      scrolling.removeEventListener("pointerdown", onPointer, true);
      transcript.removeEventListener("click", onPointer, true);
      window.removeEventListener("pointerup", onPointerUp, true);
      window.removeEventListener("pointercancel", finishPointer, true);
      cancelRelease();
      controller.current = null;
    };
  }, [options.conversationId, mountedScroller]);

  useLayoutEffect(() => {
    if (!options.sentTurnId || previousSent.current === options.sentTurnId) return;
    const sentId = options.sentTurnId;
    const exists = options.messages.some(
      (message) =>
        message.role === "user" &&
        [message.id, message.clientMessageId, message.renderKey].includes(sentId),
    );
    if (exists) {
      previousSent.current = options.sentTurnId;
      if (options.anchorSent === false) controller.current?.latest(true);
      else controller.current?.sent(options.sentTurnId);
    }
  }, [options.messages, options.sentTurnId, options.anchorSent]);

  const jumpToLatest = useCallback(() => controller.current?.latest(), []);
  /** Start the reader at this line where it is above what they see. */
  const readFrom = useCallback((element: HTMLElement) => controller.current?.readFrom(element), []);
  return { bindScroller, behind, jumpToLatest, readFrom };
}

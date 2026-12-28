"use client";

import { useEffect, useEffectEvent, useRef, type RefObject } from "react";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { haptic } from "@/lib/mobile/haptics";

const HANDLE =
  '[data-sheet-grip], [data-slot="sheet-heading"], [data-slot="sheet-title"], [data-slot="dialog-title"]';
const CONTROL =
  'button, a, input, select, textarea, [contenteditable], [role="button"], [role="switch"], [role="combobox"]';
const SLOP = 6;
const FLICK = 0.6; // CSS pixels per millisecond

/** The heading is a large grab target. The sheet body keeps its native scroll,
 * including when the pointer first lands on a list or a form field. */
export function PhoneSheetGrip({
  overlay,
  onDismiss,
}: {
  overlay?: RefObject<HTMLDivElement | null>;
  onDismiss: () => void;
}) {
  const grip = useRef<HTMLSpanElement>(null);
  const phone = usePhoneLayout();
  const dismiss = useEffectEvent(onDismiss);

  useEffect(() => {
    const panel = grip.current?.parentElement;
    const backdrop = overlay?.current;
    if (!phone || !panel) return;
    const doc = panel.ownerDocument;
    const allowed = () =>
      panel.matches('[data-state="open"], dialog[open]') &&
      !panel.closest('[aria-hidden="true"], [inert]') &&
      !doc.querySelector("[data-coach-card]");

    let pull: {
      id: number;
      x: number;
      y: number;
      lastY: number;
      lastTime: number;
      velocity: number;
      height: number;
      threshold: number;
      ticked: boolean;
      moving: boolean;
      reduced: boolean;
    } | null = null;
    let frame = 0;
    const clearPosition = () => {
      panel.style.removeProperty("--sheet-offset");
      backdrop?.style.removeProperty("--sheet-dim");
    };
    const finish = (commit: boolean) => {
      const current = pull;
      pull = null;
      if (!current?.moving) return;
      panel.removeAttribute("data-sheet-pulling");
      backdrop?.removeAttribute("data-sheet-pulling");
      if (!commit || !allowed()) {
        clearPosition();
        return;
      }
      if (!current.ticked) haptic("selection");
      // A guarded form may decline the close. Only the exit animation
      // needs the final offset, and only while Radix keeps it mounted.
      frame = requestAnimationFrame(() => {
        if (panel.dataset.state !== "closed") clearPosition();
      });
      dismiss();
    };
    const start = (event: PointerEvent) => {
      if (pull) {
        finish(false);
        return;
      }
      if (
        event.defaultPrevented ||
        !event.isPrimary ||
        event.pointerType !== "touch" ||
        !(event.target instanceof Element) ||
        !event.target.closest(HANDLE) ||
        event.target.closest(CONTROL) ||
        !allowed()
      )
        return;
      const height = panel.offsetHeight;
      if (!height) return;
      cancelAnimationFrame(frame);
      clearPosition();
      pull = {
        id: event.pointerId,
        x: event.clientX,
        y: event.clientY,
        lastY: event.clientY,
        lastTime: event.timeStamp,
        velocity: 0,
        height,
        threshold: Math.min(150, Math.max(60, height * 0.28)),
        ticked: false,
        moving: false,
        reduced: doc.documentElement.dataset.motion === "reduce",
      };
    };
    const move = (event: PointerEvent) => {
      if (!pull || event.pointerId !== pull.id) return;
      const dy = event.clientY - pull.y;
      if (!pull.moving) {
        const dx = Math.abs(event.clientX - pull.x);
        if (Math.max(dx, Math.abs(dy)) < SLOP) return;
        if (dy <= dx || !allowed()) return finish(false);
        pull.moving = true;
        if (!pull.reduced) {
          panel.setAttribute("data-sheet-pulling", "");
          backdrop?.setAttribute("data-sheet-pulling", "");
        }
      }
      const elapsed = event.timeStamp - pull.lastTime;
      if (elapsed > 0) pull.velocity = (event.clientY - pull.lastY) / elapsed;
      pull.lastTime = event.timeStamp;
      pull.lastY = event.clientY;
      if (!pull.ticked && dy >= pull.threshold) {
        haptic("selection");
        pull.ticked = true;
      }
      if (pull.reduced) return;
      const offset = Math.max(0, Math.min(dy - SLOP, pull.height));
      panel.style.setProperty("--sheet-offset", offset + "px");
      backdrop?.style.setProperty("--sheet-dim", String(1 - offset / pull.height));
    };
    const end = (event: PointerEvent) => {
      if (!pull || event.pointerId !== pull.id) return;
      const speed = event.timeStamp - pull.lastTime <= 80 ? pull.velocity : 0;
      const distance = pull.lastY - pull.y;
      finish(
        event.type === "pointerup" &&
          speed > -FLICK &&
          (distance >= pull.threshold || (distance >= 32 && speed >= FLICK)),
      );
    };
    const cancel = () => finish(false);
    // Touch pointers have implicit capture. Pointer loss (pinch, navigation,
    // interrupted touch) must never be treated as a successful dismissal.
    panel.addEventListener("pointerdown", start);
    panel.addEventListener("pointermove", move);
    panel.addEventListener("pointerup", end);
    panel.addEventListener("pointercancel", end);
    panel.addEventListener("lostpointercapture", end);
    doc.addEventListener("visibilitychange", cancel);
    return () => {
      cancelAnimationFrame(frame);
      cancel();
      clearPosition();
      panel.removeEventListener("pointerdown", start);
      panel.removeEventListener("pointermove", move);
      panel.removeEventListener("pointerup", end);
      panel.removeEventListener("pointercancel", end);
      panel.removeEventListener("lostpointercapture", end);
      doc.removeEventListener("visibilitychange", cancel);
    };
  }, [phone, overlay]);

  return phone ? <span ref={grip} aria-hidden data-sheet-grip /> : null;
}

"use client";

import { Hand, Mic, MicOff, PhoneOff } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** The controls Space already means something to - pressing a button, typing in a field. */
const SPACE_OWNERS =
  "input,textarea,select,button,a,summary,[role=button],[role=switch],[role=checkbox]";

/**
 * Whether Space belongs to whatever has focus rather than to push to talk: a
 * field somebody is typing in, or a control Space presses. Hold to talk and the
 * push-to-talk toggle are the exceptions: Space on the first is what it is for,
 * and the second keeps focus after the click that turned push to talk on, so
 * Space there would otherwise turn it off again instead of talking.
 */
function ownsSpace(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const control = target.closest(SPACE_OWNERS);
  return control !== null && !control.hasAttribute("data-voice-hold");
}

interface VoiceControlsProps {
  muted: boolean;
  pushToTalk: boolean;
  /** Whether the microphone is held open right now, by the button or by Space. */
  holding: boolean;
  onMutedChange: (muted: boolean) => void;
  onPushToTalkChange: (on: boolean) => void;
  onPress: (down: boolean) => void;
  onEnd: () => void;
  /** On a dark ground - `/chat`'s pill - with the page's ink as the pressed state. */
  inverse?: boolean;
  /** `/chat`'s call bar: Mute and End say what they do where there is room. */
  labelled?: boolean;
}

const ICON = "h-9 w-9 shrink-0 touch-hit";

/**
 * The call bar's controls (#54): push to talk, then Mute - or, with push to
 * talk on, Hold to talk - then End. Hands-free is the default; push to talk is
 * a per-person preference (`useVoiceCallStore`) and works by holding the button
 * or Space, never while focus is in a text field. Only End ends a call.
 */
export function VoiceControls({
  muted,
  pushToTalk,
  holding,
  onMutedChange,
  onPushToTalkChange,
  onPress,
  onEnd,
  inverse = false,
  labelled = false,
}: VoiceControlsProps) {
  const t = useTranslations("chat.voice.controls");
  // Held by the pointer, and by Space: each lets go once, whatever happens in between.
  const held = useRef(false);
  const spaceHeld = useRef(false);

  useEffect(() => {
    if (!pushToTalk) return;
    const down = (event: KeyboardEvent) => {
      if (event.code !== "Space" || ownsSpace(event.target)) return;
      // Cancelled before the repeat check: a held key repeats, and each repeat
      // left alone scrolls the page.
      event.preventDefault();
      if (event.repeat) return;
      spaceHeld.current = true;
      onPress(true);
    };
    // Let go wherever focus went meanwhile - a release into a text field must
    // still close the microphone.
    const up = (event: KeyboardEvent) => {
      if (event.code !== "Space" || !spaceHeld.current) return;
      // A button is pressed on Space's keyup; this one was talking, not pressing.
      event.preventDefault();
      spaceHeld.current = false;
      onPress(false);
    };
    const letGo = () => {
      if (!spaceHeld.current && !held.current) return;
      spaceHeld.current = false;
      held.current = false;
      onPress(false);
    };
    // A window that loses focus with Space held never hears its keyup - Cmd-Tab,
    // a system dialog - and the microphone would stay open with no key down.
    const hidden = () => {
      if (document.visibilityState === "hidden") letGo();
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", letGo);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", letGo);
      document.removeEventListener("visibilitychange", hidden);
      // Push to talk switched off, or the call over, with the microphone held:
      // let go, so it does not stay open with nothing left to release it.
      letGo();
    };
  }, [pushToTalk, onPress]);

  // Pressed reads as the opposite ink: the page's on the pill, the pill's on the page.
  const on = inverse
    ? // Its own hover too: the ghost's lighter hover ink would vanish on white.
      "bg-background text-foreground hover:bg-background/90 hover:text-foreground"
    : "bg-foreground text-background hover:bg-foreground/90";
  const ghost = inverse ? "text-background hover:bg-background/15 hover:text-background" : "";
  const release = () => {
    if (!held.current) return;
    held.current = false;
    onPress(false);
  };

  return (
    <div className="flex shrink-0 items-center gap-0.5 @xl:gap-1.5">
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-pressed={pushToTalk}
        data-voice-hold
        aria-label={t("pushToTalk")}
        title={t("pushToTalk")}
        onClick={() => onPushToTalkChange(!pushToTalk)}
        className={cn(ICON, ghost, inverse && "rounded-full", pushToTalk && on)}
      >
        <Hand className="h-4 w-4" />
      </Button>
      {pushToTalk ? (
        <Button
          type="button"
          variant={inverse ? "ghost" : "outline"}
          aria-pressed={holding}
          data-voice-hold
          onPointerDown={() => {
            held.current = true;
            onPress(true);
          }}
          onPointerUp={release}
          onPointerLeave={release}
          onPointerCancel={release}
          onLostPointerCapture={release}
          className={cn(
            "touch-hit h-9 touch-none gap-2 px-3 select-none",
            inverse && "bg-background/10 rounded-full",
            ghost,
            holding && cn(on, "motion-safe:scale-[0.97]"),
          )}
        >
          <Mic className="h-4 w-4" aria-hidden />
          <span className="sr-only @xl:not-sr-only">{t("hold")}</span>
          <kbd
            aria-hidden
            className="hidden rounded border border-b-2 border-current/30 px-1 font-mono text-[10.5px] @xl:inline"
          >
            {/* i18n-exempt: the name printed on the key itself. */}
            Space
          </kbd>
        </Button>
      ) : (
        <Button
          type="button"
          variant={labelled ? "secondary" : "ghost"}
          size={labelled ? "sm" : "icon"}
          aria-pressed={muted}
          aria-label={muted ? t("unmute") : t("mute")}
          title={muted ? t("unmute") : t("mute")}
          onClick={() => onMutedChange(!muted)}
          className={cn(
            labelled ? "touch-hit h-10 gap-2 px-3 @xl:px-4" : ICON,
            ghost,
            inverse && "rounded-full",
            muted && on,
          )}
        >
          {muted ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
          {labelled && (
            <span aria-hidden className="hidden @xl:inline">
              {t(muted ? "unmute" : "mute")}
            </span>
          )}
        </Button>
      )}
      <Button
        type="button"
        variant="destructive"
        aria-label={t("end")}
        onClick={onEnd}
        className={cn(
          "touch-hit h-9 w-9 gap-1.5 px-0",
          labelled && "h-10 w-10",
          // The pill keeps End round and icon-only: its label is the call's.
          inverse ? "rounded-full" : "@xl:w-auto @xl:px-4",
        )}
      >
        <PhoneOff className="h-4 w-4" aria-hidden />
        {!inverse && <span className="hidden @xl:inline">{t("endShort")}</span>}
      </Button>
    </div>
  );
}

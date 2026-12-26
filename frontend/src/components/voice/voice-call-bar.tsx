"use client";

import { AnimatePresence, motion } from "motion/react";
import { ChevronsDown, ChevronsUp, Mic } from "lucide-react";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useTranslations } from "next-intl";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";

import { DictationStrip } from "@/components/chat/dictation-strip";
import { useAudioLevel } from "@/hooks/use-audio-level";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import type { VoiceSession } from "@/hooks/use-voice-session";
import { cn } from "@/lib/utils";
import { viewState } from "@/lib/voice/call-reducer";
import { waveVisual } from "@/lib/voice/waveform";
import { useVoiceCallStore, useVoiceGlowStore } from "@/stores";

import { PILL_SPRING } from "./floating-pill";
import { voiceCallHint, type VoiceEndingCopy } from "./voice-call-strip";
import { VoiceCallStatus } from "./voice-call-status";
import { VoiceControls } from "./voice-controls";
import { VoiceLevelMeter } from "./voice-level-meter";
import { VoiceWaveform } from "./voice-waveform";

/** Whether a call is on - connecting, live or reconnecting - so the bar stands in for the composer. */
export function callActive(session: VoiceSession): boolean {
  const { phase } = session.call;
  return phase === "connecting" || phase === "live" || phase === "reconnecting";
}

/** The page's clock, a tick a second while `running`: the call's timer and countdowns. */
export function useSecondClock(running: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const tick = () => setNow(Date.now());
    // At once, too: the clock held still while nothing was counting.
    const first = window.setTimeout(tick, 0);
    const timer = window.setInterval(tick, 1000);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
    };
  }, [running]);
  return now;
}

/** What the call's strip says right now, for whoever draws the strip under the call. */
export function useVoiceCallHint({
  session,
  canDecide,
  onShowApproval,
  endingCopy,
  active,
}: {
  session: VoiceSession;
  canDecide: boolean;
  onShowApproval: () => void;
  endingCopy?: VoiceEndingCopy;
  /** Whether a call is on; off, nothing is said and the clock does not tick. */
  active: boolean;
}) {
  const tVoice = useTranslations("chat.voice");
  const tView = useTranslations("chat.voice.view");
  const tTools = useTranslations("chat.tools");
  const now = useSecondClock(active);
  const pushToTalk = useVoiceCallStore((state) => state.pushToTalk);
  if (!active) return null;
  return voiceCallHint(
    {
      call: session.call,
      now,
      pushToTalk,
      tTools,
      tEnding: endingCopy ?? tVoice,
      onShowApproval: canDecide ? onShowApproval : null,
    },
    tView,
  );
}

/**
 * The call bar while a call is on (#54): what the call is doing and its time, a
 * waveform of both voices drawn from their real levels in the theme's ink, and
 * push to talk, Mute and End. Focus moves here when the call starts; Escape does
 * nothing, because only End ends a call.
 *
 * `pill` is the console's `/chat`: one dark pill floating above a composer that
 * does not change at all - the agent's face, what the call is doing, its time,
 * a small wave and the controls - and the composer draws the strip from
 * `useVoiceCallHint`. Otherwise - a hosted page - the bar is a panel of its own
 * with its glow and its strip.
 *
 * Under reduced motion there is no canvas and no glow: a stepped meter and the
 * label carry the state.
 */
export function VoiceCallBar({
  session,
  agentName,
  canDecide,
  onShowApproval,
  endingCopy,
  pill = false,
  subtle = false,
  avatar,
}: {
  session: VoiceSession;
  agentName: string;
  /** Whether the person on the call may decide an approval - otherwise nothing points at buttons they lack. */
  canDecide: boolean;
  onShowApproval: () => void;
  /** How a limit ending the call and its notices are put, when not the console's `chat.voice`. */
  endingCopy?: VoiceEndingCopy;
  pill?: boolean;
  subtle?: boolean;
  /** The agent's face, at the pill's start. */
  avatar?: ReactNode;
}) {
  const tView = useTranslations("chat.voice.view");
  const { call, pressToTalk, setMuted, end } = session;
  const labels = useTranslations("chat.answerMedia");
  const phone = usePhoneLayout();
  const [minimized, setMinimized] = useState(true);
  const expandable =
    pill &&
    subtle &&
    phone &&
    call.phase === "live" &&
    !call.approval &&
    !call.questions &&
    !call.approvalUnavailable;
  const large = expandable && !minimized;
  const now = useSecondClock(true);
  const { pushToTalk, setPushToTalk } = useVoiceCallStore();
  const glowStyle = useVoiceGlowStore((state) => state.style);
  const reduced = useReducedMotion();
  const input = useAudioLevel(session.localStream);
  const output = useAudioLevel(session.remoteStream);
  const [holding, setHolding] = useState(false);
  const press = useCallback(
    (down: boolean) => {
      setHolding(down);
      pressToTalk(down);
    },
    [pressToTalk],
  );

  const barRef = useRef<HTMLDivElement>(null);
  useEffect(() => barRef.current?.focus(), []);
  const audioRef = useRef<HTMLAudioElement>(null);
  useEffect(() => {
    (audioRef.current as HTMLAudioElement).srcObject = session.remoteStream;
  }, [session.remoteStream]);

  const view = viewState(call);
  const visual = waveVisual(view, !call.muted && (!pushToTalk || holding));
  const agentSide = visual === "agent";
  const callerSide = visual === "user" || visual === "interrupted";
  const caption = call.captions.at(-1);
  const phrase =
    caption &&
    ((agentSide && caption.role === "assistant") || (callerSide && caption.role === "user"))
      ? caption.text.trim().split(/\s+/).slice(-8)
      : [];
  const amplitude = reduced
    ? 0
    : Math.min(1, agentSide ? output : !call.muted && (!pushToTalk || holding) ? input : 0);
  const working = visual === "thinking" || visual === "tool" ? visual : undefined;
  const quiet = visual === "quiet" || visual === "connecting" || visual === "approval";
  const hint = useVoiceCallHint({
    session,
    canDecide,
    onShowApproval,
    endingCopy,
    active: !pill,
  });
  // Hold to talk replaces Mute, so turning it on unmutes: a held microphone
  // that stays closed would say "talking" to nobody.
  const changePushToTalk = useCallback(
    (on: boolean) => {
      if (on && call.muted) setMuted(false);
      setPushToTalk(on);
    },
    [call.muted, setMuted, setPushToTalk],
  );
  const who = agentSide ? agentName : call.muted ? tView("micOff") : tView("you");

  return (
    <div className="relative isolate">
      {/* The agent's voice. Never with controls: End is the only control a call has. */}
      {/* eslint-disable-next-line jsx-a11y/media-has-caption -- the captions are the call's own, drawn live in the conversation and announced by its polite region; a live WebRTC stream has no track file to attach. */}
      <audio ref={audioRef} autoPlay data-testid="voice-call-audio" />
      {!pill && !reduced && glowStyle !== "off" && (
        <div
          aria-hidden
          data-testid="voice-call-glow"
          className="voice-call-glow"
          data-side={agentSide && glowStyle === "vivid" ? "agent" : "caller"}
          data-working={working}
          data-quiet={quiet ? "" : undefined}
          style={{ "--voice-level": Math.max(input, output).toFixed(3) } as CSSProperties}
        />
      )}
      <AnimatePresence initial={false}>
        {large && (
          <motion.div
            aria-hidden="true"
            data-call-speaker={agentSide ? "agent" : callerSide ? "user" : "waiting"}
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: reduced ? 0 : 0.19, ease: "easeOut" }}
            className="overflow-hidden"
          >
            <div className="bg-card/95 mb-2 flex h-[min(29dvh,15rem)] flex-col items-center justify-center gap-5 rounded-3xl px-6 backdrop-blur-md">
              <div
                className={cn(
                  "grid size-16 place-items-center rounded-full transition-[background-color,transform] duration-150 motion-reduce:transition-none",
                  agentSide ? "bg-violet-400/20" : "bg-emerald-400/15",
                )}
                style={{ transform: `scale(${1 + amplitude * 0.23})` }}
              >
                <div
                  className={cn(
                    "grid size-14 place-items-center rounded-full ring-2 transition-shadow duration-200 motion-reduce:transition-none",
                    agentSide ? "ring-violet-400/70" : "ring-emerald-400/60",
                  )}
                >
                  {avatar ? <div className="scale-150">{avatar}</div> : <Mic />}
                </div>
              </div>
              <div className="line-clamp-3 max-w-full text-center text-lg leading-6 font-medium break-words">
                {phrase.length > 0 ? (
                  <>
                    <span className="text-muted-foreground">{phrase.slice(0, -3).join(" ")} </span>
                    <span>{phrase.slice(-3).join(" ")}</span>
                  </>
                ) : (
                  who
                )}
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
      {pill ? (
        <motion.div
          ref={barRef}
          // The pill eases to its new width as the state changes - Listening to
          // Speaking, a push-to-talk button appearing - rather than snapping.
          layout={!reduced}
          transition={reduced ? { duration: 0 } : { layout: PILL_SPRING }}
          role="group"
          aria-label={tView("bar")}
          data-chat-call-bar={subtle || undefined}
          tabIndex={-1}
          className={cn(
            subtle
              ? "bg-card text-foreground border-border flex w-full min-w-0 items-center gap-3 rounded-[1.25rem] border py-3 pr-3 pl-4 shadow-sm outline-none max-sm:gap-2 max-sm:p-2"
              : "bg-foreground text-background flex items-center gap-2 overflow-hidden rounded-full py-1.5 pr-1.5 pl-1.5 shadow-lg outline-none",
            call.approval !== null && "ring-warning ring-2",
          )}
        >
          {expandable ? (
            <button
              type="button"
              className="hover:bg-muted focus-visible:ring-ring relative grid size-11 shrink-0 place-items-center rounded-full outline-none focus-visible:ring-2"
              aria-expanded={large}
              aria-label={labels(large ? "minimize" : "expand")}
              onClick={() => setMinimized((v) => !v)}
            >
              {avatar}
              <span
                aria-hidden
                className="bg-card border-border absolute -right-0.5 -bottom-0.5 grid size-5 place-items-center rounded-full border"
              >
                {large ? <ChevronsDown size={12} /> : <ChevronsUp size={12} />}
              </span>
            </button>
          ) : (
            avatar && (
              <span className={cn("shrink-0 rounded-full", !subtle && "ring-background/20 ring-2")}>
                {avatar}
              </span>
            )
          )}
          <VoiceCallStatus
            call={call}
            now={now}
            agentName={agentName}
            pushToTalk={pushToTalk}
            holding={holding}
            endingCopy={endingCopy}
            compact
            titled={subtle}
          />
          {!reduced && (
            <span
              className={
                subtle ? "mx-1 hidden min-w-16 flex-1 @md:block" : "w-14 shrink-0 @md:w-20"
              }
            >
              <VoiceWaveform
                visual={visual}
                levels={{ input, output }}
                compact={!subtle}
                accent={subtle}
              />
            </span>
          )}
          <VoiceControls
            muted={call.muted}
            pushToTalk={pushToTalk}
            holding={holding}
            onMutedChange={setMuted}
            onPushToTalkChange={changePushToTalk}
            onPress={press}
            onEnd={end}
            inverse={!subtle}
            labelled={subtle}
          />
        </motion.div>
      ) : (
        <>
          <div
            ref={barRef}
            role="group"
            aria-label={tView("bar")}
            tabIndex={-1}
            className={cn(
              "panel relative rounded-[18px] py-2.5 pr-2 pl-3 transition-colors outline-none @xl:pr-2.5 @xl:pl-4",
              hint !== null && "rounded-b-none",
              call.approval !== null && "border-warning/55",
            )}
          >
            <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1 [grid-template-areas:'status_ctrls'_'vis_vis'] @xl:grid-cols-[minmax(170px,auto)_minmax(0,1fr)_auto] @xl:gap-x-3.5 @xl:[grid-template-areas:'status_vis_ctrls']">
              <div className="min-w-0 [grid-area:status]">
                <VoiceCallStatus
                  call={call}
                  now={now}
                  agentName={agentName}
                  pushToTalk={pushToTalk}
                  holding={holding}
                  endingCopy={endingCopy}
                />
              </div>
              <div className="flex min-w-0 items-center [grid-area:vis]">
                {reduced ? (
                  <div className="text-muted-foreground flex items-center gap-2 text-xs">
                    <VoiceLevelMeter
                      level={agentSide ? output : input}
                      label={who}
                      tone={agentSide ? "agent" : "caller"}
                    />
                    <span aria-hidden>{who}</span>
                  </div>
                ) : (
                  <VoiceWaveform visual={visual} levels={{ input, output }} />
                )}
              </div>
              <div className="[grid-area:ctrls]">
                <VoiceControls
                  muted={call.muted}
                  pushToTalk={pushToTalk}
                  holding={holding}
                  onMutedChange={setMuted}
                  onPushToTalkChange={changePushToTalk}
                  onPress={press}
                  onEnd={end}
                />
              </div>
            </div>
            {!reduced && (
              <div
                aria-hidden
                className="voice-call-edge"
                style={{ opacity: agentSide ? output * 0.9 : 0 }}
              />
            )}
          </div>
          <DictationStrip hint={hint} />
        </>
      )}
    </div>
  );
}

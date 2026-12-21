"use client";

import { useEffect, useMemo, useRef } from "react";

import { useMicrophone } from "@/components/ui/voice-glow";
import { useDictation } from "@/hooks/use-dictation";
import { useDictationStatus } from "@/hooks/use-dictation-status";
import { useOrganizationList } from "@/hooks/use-organizations";
import { dictate, type DictationSend } from "@/lib/dictation-api";
import { useShell } from "@/hooks/use-shell";
import { dictateOnIOS } from "@/lib/mobile/dictation";
import { useOrgStore } from "@/stores/org-store";

/**
 * The browser's voice processing, on for a recording that is transcribed: echo
 * cancellation, noise suppression and gain control are what a speech model
 * wants. The glow-only capture keeps them off so it sees the voice's real
 * dynamics.
 */
const DICTATION_CONSTRAINTS = {
  constraints: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
};
/** The organization's longest dictation when its settings have not loaded. */
const DEFAULT_DICTATION_SECONDS = 300;

/**
 * Dictation into a message for one agent: the chat's composer, and the desktop
 * app's quick ask (#2305).
 *
 * The engine and the format are the agent's: its Dictation switch sends the
 * recording to a provider when one resolves, and the backend says what to
 * record for it - WAV, unless the deployment accepts compressed audio and that
 * provider takes WebM. The browser's own recognition until it answers. The
 * organization sets the longest recording.
 */
export function useAgentDictation(agentId: string | null) {
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const { data: orgs } = useOrganizationList();
  const activeOrg = orgs?.find((org) => org.id === activeOrgId) ?? null;
  const limit = activeOrg?.dictation_max_seconds ?? DEFAULT_DICTATION_SECONDS;
  const shell = useShell();
  const { status, failed } = useDictationStatus(agentId);
  // Preserve an agent's published provider. In its absence WKWebView
  // exposes a Web Speech constructor but refuses recognition on iOS.
  const engine =
    status?.engine === "server" ? "server" : status && shell?.nativeDictation ? "ios" : "browser";
  const maxSeconds = engine === "ios" ? Math.min(limit, 60) : limit;
  // Opened by the microphone button; the glow around the box reads its level.
  // With the browser engine it is a second capture (see `VoiceGlow`); with the
  // server engine it is the one being recorded.
  const mic = useMicrophone(engine !== "browser" ? DICTATION_CONSTRAINTS : undefined);
  const send = useMemo<DictationSend | null>(
    () =>
      agentId === null
        ? null
        : engine === "ios"
          ? dictateOnIOS
          : (recording, seconds, signal, onProgress) =>
              dictate(agentId, recording, seconds, signal, onProgress),
    [agentId, engine],
  );
  const { state, actions } = useDictation({
    mic,
    send,
    maxSeconds,
    format: engine === "ios" ? "wav" : (status?.format ?? "wav"),
  });
  // A change of agent or transcription destination must not reroute
  // a recording already underway.
  const destination = `${agentId}:${engine}`;
  const previous = useRef(destination);
  const phase = state.phase;
  const cancel = actions.cancel;
  useEffect(() => {
    if (phase !== "idle" && (engine === "browser" || previous.current !== destination)) cancel();
    previous.current = destination;
  }, [destination, engine, phase, cancel]);
  return { status, failed, engine, mic, maxSeconds, state, actions } as const;
}

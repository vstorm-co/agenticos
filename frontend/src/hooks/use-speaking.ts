"use client";

import { useEffect, useState } from "react";

const LISTEN_MS = 150;
/** How far the sound swings from silence, of 128, before it is somebody talking. */
const LOUD = 6;

/** Whether there is a voice in this sound right now, for the ring around its speaker. */
export function useSpeaking(stream: MediaStream | null): boolean {
  const [speaking, setSpeaking] = useState(false);
  useEffect(() => {
    if (stream === null || typeof AudioContext === "undefined") return;
    const context = new AudioContext();
    const source = context.createMediaStreamSource(stream);
    const analyser = context.createAnalyser();
    analyser.fftSize = 512;
    // Not connected to the speakers: the sound is already played by its own element.
    source.connect(analyser);
    const samples = new Uint8Array(analyser.fftSize);
    const timer = setInterval(() => {
      analyser.getByteTimeDomainData(samples);
      setSpeaking(samples.some((sample) => Math.abs(sample - 128) > LOUD));
    }, LISTEN_MS);
    return () => {
      clearInterval(timer);
      source.disconnect();
      void context.close();
      setSpeaking(false);
    };
  }, [stream]);
  return speaking;
}

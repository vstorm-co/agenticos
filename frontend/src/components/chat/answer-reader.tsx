"use client";

import { codeBlocks } from "./composer-markdown";
import { Pause, Play, Volume2, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import {
  createContext,
  useCallback,
  useEffect,
  useRef,
  useState,
  useImperativeHandle,
  type RefObject,
} from "react";

export interface Reader {
  read(text: string): void;
}
export const ReaderContext = createContext<RefObject<Reader | null> | null>(null);

export function supportsReader() {
  return (
    typeof window !== "undefined" &&
    !!window.speechSynthesis &&
    typeof window.SpeechSynthesisUtterance === "function"
  );
}

// Never pass company chat to a remote voice. Pick a voice installed on the
// phone, and keep the speech controller scoped to the current conversation.
export function AnswerReader({ ref }: { ref: RefObject<Reader | null> }) {
  const t = useTranslations("chat.answerMedia");
  const locale = useLocale();
  const current = useRef<SpeechSynthesisUtterance | null>(null);
  const [status, setStatus] = useState<"reading" | "paused" | "failed" | "idle">("idle");
  const [caption, setCaption] = useState("");
  const cancel = useCallback(() => {
    if (!current.current) return;
    current.current = null;
    speechSynthesis.cancel();
    // cancel clears the queue, but pause persists across later answers.
    if (speechSynthesis.paused) speechSynthesis.resume();
  }, []);
  const stop = () => {
    cancel();
    setStatus("idle");
  };
  useEffect(() => cancel, [cancel]);
  useImperativeHandle(ref, () => ({
    read(text) {
      stop();
      const local = speechSynthesis.getVoices().filter((v) => v.localService);
      const voice =
        local.find((v) => v.lang.split(/[-_]/)[0] === locale.split("-")[0]) ??
        local.find((v) => v.default);
      if (!voice) {
        setStatus("failed");
        return;
      }
      // Keep example source and the slider's JSON out of spoken prose.
      let from = 0;
      const prose: string[] = [];
      for (const block of codeBlocks(text)) {
        prose.push(text.slice(from, block.start));
        from = block.end;
      }
      prose.push(text.slice(from));
      const words = (prose.join(" ").trim() || text)
        .replace(/^(?:[#]{1,6}|>)\s+/gm, "")
        .replace(/!?\[([^\]]+)\]\([^)]+\)/g, "$1")
        .replace(/[*`]+/g, "")
        .trim();
      if (!words) return;
      const utterance = new SpeechSynthesisUtterance(words);
      utterance.voice = voice;
      utterance.lang = voice.lang;
      utterance.onend = () => {
        if (current.current === utterance) {
          current.current = null;
          setStatus("idle");
        }
      };
      utterance.onerror = () => {
        if (current.current === utterance) {
          current.current = null;
          setStatus("failed");
        }
      };
      current.current = utterance;
      setCaption(words.slice(0, 100));
      setStatus("reading");
      speechSynthesis.speak(utterance);
    },
  }));
  if (status === "idle") return null;
  const paused = status === "paused";
  return (
    <div
      role="group"
      aria-label={t("read")}
      className="bg-card text-foreground border-border pointer-events-auto mx-auto mb-2 flex w-full max-w-[760px] items-center gap-2 rounded-2xl border px-2 py-1 shadow-sm"
    >
      {status === "failed" ? (
        <span role="alert" className="flex-1 px-2 text-sm">
          {t("unavailable")}
        </span>
      ) : (
        <>
          <Volume2 className="text-muted-foreground ml-2 size-4 shrink-0" aria-hidden />
          <span className="flex-1 truncate text-sm">{caption}</span>
          <button
            type="button"
            className="hover:bg-muted grid size-11 shrink-0 place-items-center rounded-full"
            aria-label={t(paused ? "resume" : "pause")}
            onClick={() => {
              if (paused) speechSynthesis.resume();
              else speechSynthesis.pause();
              setStatus(paused ? "reading" : "paused");
            }}
          >
            {paused ? <Play size={18} /> : <Pause size={18} />}
          </button>
        </>
      )}
      <button
        type="button"
        className="hover:bg-muted grid size-11 shrink-0 place-items-center rounded-full"
        aria-label={t("stop")}
        onClick={stop}
      >
        <X size={18} />
      </button>
    </div>
  );
}

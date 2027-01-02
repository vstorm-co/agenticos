"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { DelegateFace } from "../delegate-face";
import { useFreshAnswer } from "../fresh-answer";

/** The agent looking out from behind what it just made, until somebody taps it away. */
export function AgentPeek() {
  const t = useTranslations("chat.resultCards");
  const { fresh, agent } = useFreshAnswer();
  const [hidden, setHidden] = useState(false);
  if (!fresh || !agent) return null;
  return (
    <button
      type="button"
      data-agent-peek={hidden ? "hidden" : ""}
      disabled={hidden}
      aria-label={t("hidePeek", { name: agent.name })}
      onClick={() => setHidden(true)}
      className="absolute -top-5 left-[min(100%,36rem)] -z-10 -ml-16 rounded-full transition-transform duration-300 outline-none data-[agent-peek=hidden]:translate-y-8 motion-reduce:transition-none"
    >
      <DelegateFace who={agent} className="size-10" />
    </button>
  );
}

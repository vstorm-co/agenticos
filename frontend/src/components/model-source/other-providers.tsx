"use client";

import { useEffect, useRef, useState } from "react";

import { StartModels } from "@/components/onboarding/start-models";
import { useModelProviders } from "@/hooks/use-model-providers";
import { useSavedChatControls } from "@/hooks/use-saved-chat-controls";
import { modelName, usableForAgents } from "@/lib/model-profiles";

import type { ModelReady } from "./model-source";

/**
 * Every other provider, through the picker that knows each one's form. It saves
 * the person's chat model, so a change there is the answer.
 */
export function OtherProviders({
  kind,
  onReady,
}: {
  kind: "hosted" | "local";
  onReady: ModelReady;
}) {
  const { modelProfileId } = useSavedChatControls();
  const { profiles } = useModelProviders({ silentCreate: true });
  const [before] = useState(modelProfileId);
  const chosen =
    modelProfileId === before
      ? undefined
      : profiles.find((profile) => profile.id === modelProfileId && usableForAgents(profile));
  const ready = useRef(onReady);
  useEffect(() => {
    ready.current = onReady;
  });
  const told = useRef(false);
  useEffect(() => {
    if (chosen === undefined || told.current) return;
    told.current = true;
    ready.current(chosen, modelName(chosen));
  }, [chosen]);
  return (
    <div className="border-t p-4">
      <StartModels kind={kind} scopeNote={false} />
    </div>
  );
}

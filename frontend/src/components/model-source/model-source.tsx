"use client";

import { useState } from "react";
import dynamic from "next/dynamic";
import { Check, HardDrive, KeyRound, UserRound } from "lucide-react";
import { useTranslations } from "next-intl";

import { Skeleton } from "@/components/ui";
import { useModelProviders } from "@/hooks/use-model-providers";
import { useSubscriptionAccounts } from "@/hooks/use-subscription-accounts";
import { choosableForOthers, modelName } from "@/lib/model-profiles";
import { cn } from "@/lib/utils";
import type { ModelProfile } from "@/types/providers";

import { KeyStep } from "./key-step";
import { LocalStep } from "./local-step";
import { SourceRow, StepHeader } from "./source-parts";
import { SubscriptionStep } from "./subscription-step";

// The full picker behind "another provider": hundreds of rows most readers never open.
const OtherProviders = dynamic(
  () => import("./other-providers").then((module) => module.OtherProviders),
  { ssr: false, loading: () => <Skeleton className="m-4 h-40 rounded-xl" /> },
);

export type ModelWay = "subscription" | "key" | "local";
type Step = ModelWay | "hosted" | "server";

/** A model is there to use; `name` is what the reader just connected, such as ChatGPT. */
export type ModelReady = (profile: ModelProfile, name: string) => void;

/**
 * Where an agent gets its model, asked one question at a time: a subscription
 * the person already pays for, a provider key, or a server of their own.
 *
 * Choosing is the whole form. An account signed in, a key accepted or a local
 * model picked ends in a model profile, with the everyday model chosen already,
 * because somebody waiting for a first answer should not compare model names.
 */
export function ModelSource({
  onReady,
  onBack,
  first,
  className,
}: {
  onReady: ModelReady;
  /** Where the sources are chosen on a page of their own: the way back to it. */
  onBack?: () => void;
  /** Open on one source, where the question was already answered elsewhere. */
  first?: ModelWay;
  className?: string;
}) {
  const t = useTranslations("modelSource");
  const [step, setStep] = useState<Step | null>(first ?? null);
  const back = onBack ?? (() => setStep(null));
  return (
    <section
      aria-label={t("label")}
      className={cn("bg-card w-full min-w-0 overflow-hidden rounded-[1.25rem] border", className)}
    >
      {step === null && <Sources onChoose={setStep} onReady={onReady} />}
      {step === "subscription" && <SubscriptionStep onBack={back} onReady={onReady} />}
      {step === "key" && (
        <KeyStep onBack={back} onElsewhere={() => setStep("hosted")} onReady={onReady} />
      )}
      {step === "local" && (
        <LocalStep onBack={back} onElsewhere={() => setStep("server")} onReady={onReady} />
      )}
      {(step === "hosted" || step === "server") && (
        <>
          <StepHeader title={t(step === "hosted" ? "key.other" : "local.other")} onBack={back} />
          <OtherProviders kind={step === "hosted" ? "hosted" : "local"} onReady={onReady} />
        </>
      )}
    </section>
  );
}

function Sources({
  onChoose,
  onReady,
}: {
  onChoose: (way: ModelWay) => void;
  onReady: ModelReady;
}) {
  const t = useTranslations("modelSource");
  const { accounts } = useSubscriptionAccounts();
  const { profiles } = useModelProviders({ silentCreate: true });
  const existing = profiles.find((profile) => choosableForOthers(profile, profiles));
  return (
    <ul className="divide-border/70 divide-y">
      {existing && (
        <SourceRow
          mark={<Check aria-hidden />}
          title={t("existing", { model: modelName(existing) })}
          hint={t("existingHint")}
          onClick={() => onReady(existing, modelName(existing))}
        />
      )}
      {/* A deployment without the gateway has no sign-in to offer. */}
      {accounts.data?.enabled !== false && (
        <SourceRow
          mark={<UserRound aria-hidden />}
          title={t("subscription.title")}
          hint={t("subscription.hint")}
          note={t("subscription.note")}
          onClick={() => onChoose("subscription")}
        />
      )}
      <SourceRow
        mark={<KeyRound aria-hidden />}
        title={t("key.title")}
        hint={t("key.hint")}
        note={t("key.note")}
        onClick={() => onChoose("key")}
      />
      <SourceRow
        mark={<HardDrive aria-hidden />}
        title={t("local.title")}
        hint={t("local.hint")}
        note={t("local.note")}
        onClick={() => onChoose("local")}
      />
    </ul>
  );
}

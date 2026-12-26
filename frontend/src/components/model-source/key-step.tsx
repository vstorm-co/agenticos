"use client";

import { useId, useState, type FormEvent } from "react";
import { ExternalLink, Eye, EyeOff, KeyRound, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button, Input, Label } from "@/components/ui";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { useProviderProfile } from "@/hooks/use-connected-profile";
import { requestProviderModels } from "@/hooks/use-model-providers";
import { usePermissions } from "@/hooks/use-permissions";
import { useSecretPurposes, useSecrets } from "@/hooks/use-secrets";
import { fieldProblems, getErrorMessage } from "@/lib/api-error";
import { runsAgents } from "@/lib/model-profiles";
import { cn } from "@/lib/utils";
import { suggestedModel } from "@/lib/suggested-model";
import { Perm } from "@/types/permissions";

import type { ModelReady } from "./model-source";
import { StepFailure, StepHeader } from "./source-parts";

const PROVIDERS = [
  { id: "openai", name: "OpenAI" },
  { id: "anthropic", name: "Anthropic" },
  { id: "google", name: "Google" },
  { id: "openrouter", name: "OpenRouter" },
] as const;
type Provider = (typeof PROVIDERS)[number];

/** OpenRouter lists its models to anybody, so its answer says nothing about the key. */
const LISTED_TO_ANYBODY = "openrouter";

/**
 * Paste a key, or use one the vault holds. The key is tried on the provider's own
 * model list before anything runs on it, and the model is chosen from that list.
 */
export function KeyStep({
  onBack,
  onElsewhere,
  onReady,
}: {
  onBack: () => void;
  onElsewhere: () => void;
  onReady: ModelReady;
}) {
  const t = useTranslations("modelSource.key");
  const vault = useTranslations("vault");
  const errors = useTranslations("errors");
  const { can } = usePermissions();
  const { secrets, create, rotate } = useSecrets({ kindsEnabled: false });
  const { purposes } = useSecretPurposes();
  const { profileFor } = useProviderProfile();
  const id = useId();
  const [provider, setProvider] = useState<Provider>(PROVIDERS[0]);
  const [value, setValue] = useState("");
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  // The key the provider did not answer to.
  const [refused, setRefused] = useState<string | null>(null);
  // The key this form stored, the only one whose value a next try may replace: a key
  // that was in the vault already is what other agents run on.
  const [stored, setStored] = useState<string | null>(null);
  const kept = secrets.filter(
    (secret) => secret.purpose === provider.id && secret.kind === "api_key" && secret.id !== stored,
  );
  const help = purposes.find((purpose) => purpose.id === provider.id)?.help_url;

  const choose = (next: Provider) => {
    setProvider(next);
    setValue("");
    setFailure(null);
    setRefused(null);
    setStored(null);
  };

  const connect = async (secretId: string, unconfirmed = false) => {
    const listing = await requestProviderModels(
      provider.id,
      undefined,
      secretId,
      false,
      null,
      true,
    );
    if (listing.source !== "live" && provider.id !== LISTED_TO_ANYBODY && !unconfirmed) {
      setRefused(secretId);
      setFailure(t("refused", { provider: provider.name }));
      return;
    }
    const model = suggestedModel(
      provider.id,
      listing.items.filter(runsAgents).map((entry) => entry.id),
    );
    if (model === undefined) return setFailure(t("noModels", { provider: provider.name }));
    onReady(
      await profileFor({
        provider: provider.id,
        providerName: provider.name,
        model,
        secretId,
      }),
      provider.name,
    );
  };

  const attempt = async (run: () => Promise<void>) => {
    setBusy(true);
    setFailure(null);
    try {
      await run();
    } catch (error) {
      setFailure(fieldProblems(error)[0]?.message ?? getErrorMessage(error, errors));
    } finally {
      setBusy(false);
    }
  };

  const store = async () => {
    const secret = { kind: "api_key" as const, api_key: value.trim() };
    if (stored !== null) {
      await rotate.mutateAsync({ id: stored, value: secret });
      return stored;
    }
    const taken = new Set(secrets.map((entry) => entry.name));
    let name: string = provider.name;
    for (let index = 2; taken.has(name); index++) name = `${provider.name} (${index})`;
    const { id: created } = await create.mutateAsync({ name, value: secret, purpose: provider.id });
    setStored(created);
    return created;
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (busy || value.trim() === "") return;
    void attempt(async () => connect(await store()));
  };

  return (
    <>
      <StepHeader title={t("ask")} hint={t("cost")} onBack={onBack} />
      <div className="space-y-4 border-t p-4">
        <div className="flex flex-wrap gap-2" role="group" aria-label={t("provider")}>
          {PROVIDERS.map((entry) => (
            <Button
              key={entry.id}
              type="button"
              size="sm"
              variant="outline"
              className={cn(entry.id === provider.id && "ring-foreground ring-1")}
              aria-pressed={entry.id === provider.id}
              disabled={busy}
              onClick={() => choose(entry)}
            >
              <ProviderIcon provider={entry.id} className="size-4" />
              {entry.name}
            </Button>
          ))}
          <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={onElsewhere}>
            {t("other")}
          </Button>
        </div>
        {kept.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {kept.map((secret) => (
              <Button
                key={secret.id}
                type="button"
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => void attempt(() => connect(secret.id))}
              >
                <KeyRound aria-hidden />
                {t("use", { name: secret.name })}
              </Button>
            ))}
          </div>
        )}
        {can(Perm.secretsCreate) ? (
          <form onSubmit={submit} className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor={`${id}-key`}>{t("paste", { provider: provider.name })}</Label>
              <div className="relative">
                <Input
                  id={`${id}-key`}
                  type={shown ? "text" : "password"}
                  value={value}
                  autoComplete="off"
                  spellCheck={false}
                  aria-invalid={failure !== null || undefined}
                  aria-describedby={failure ? `${id}-failure` : undefined}
                  disabled={busy}
                  onChange={(event) => setValue(event.target.value)}
                  className="pr-11 font-mono"
                />
                <button
                  type="button"
                  aria-label={vault(shown ? "hideKey" : "showKey")}
                  aria-pressed={shown}
                  onClick={() => setShown((now) => !now)}
                  className="text-muted-foreground hover:text-foreground absolute inset-y-0 right-0 grid w-11 place-items-center"
                >
                  {shown ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                </button>
              </div>
              {failure && <StepFailure id={`${id}-failure`}>{failure}</StepFailure>}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button type="submit" size="sm" loading={busy} disabled={value.trim() === ""}>
                {t("connect")}
              </Button>
              {/* A provider that cannot be reached to ask is not a wrong key. */}
              {refused !== null && !busy && (
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => void attempt(() => connect(refused, true))}
                >
                  {t("useAnyway")}
                </Button>
              )}
              {help && (
                <a
                  href={help}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="text-muted-foreground hover:text-foreground touch:min-h-11 ml-auto inline-flex min-h-8 items-center gap-1.5 text-[13px] underline-offset-4 hover:underline"
                >
                  {t("where")}
                  <ExternalLink className="size-3.5" aria-hidden />
                </a>
              )}
            </div>
          </form>
        ) : (
          <>
            <p className="text-muted-foreground text-[13px]">{vault("storingNeedsPermission")}</p>
            {failure && <StepFailure>{failure}</StepFailure>}
          </>
        )}
      </div>
      <p className="text-muted-foreground flex items-start gap-2 border-t px-4 py-3 text-xs">
        <ShieldCheck className="mt-px size-3.5 shrink-0" aria-hidden />
        {t("shared")}
      </p>
    </>
  );
}

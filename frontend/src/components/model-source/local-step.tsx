"use client";

import { useId, useState, type FormEvent } from "react";
import { HardDrive } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";

import { Badge, Button, Input, Label, Skeleton } from "@/components/ui";
import { useProviderProfile } from "@/hooks/use-connected-profile";
import { useLocalModels } from "@/hooks/use-model-providers";
import { fieldProblems, getErrorMessage } from "@/lib/api-error";
import { cn } from "@/lib/utils";
import type { LocalModel } from "@/types/providers";

import type { ModelReady } from "./model-source";
import { StepFailure, StepHeader } from "./source-parts";

const GIGABYTE = 1_000_000_000;

/**
 * The models on an Ollama of the organization's own. The deployment looks where
 * one usually runs, so the common case is a list to pick from; an address is
 * asked for only when nothing answered, or when somebody has another server.
 */
export function LocalStep({
  onBack,
  onElsewhere,
  onReady,
}: {
  onBack: () => void;
  onElsewhere: () => void;
  onReady: ModelReady;
}) {
  const t = useTranslations("modelSource.local");
  const errors = useTranslations("errors");
  const id = useId();
  const [address, setAddress] = useState<string | null>(null);
  const [typed, setTyped] = useState("");
  const [asking, setAsking] = useState(false);
  const search = useLocalModels(address);
  const { profileFor, pending } = useProviderProfile();
  const [picked, setPicked] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const server = search.data?.server ?? null;
  const models = server?.models ?? [];
  const model = models.find((entry) => entry.id === picked) ?? models[0];
  const refusal =
    search.error === null
      ? null
      : (fieldProblems(search.error)[0]?.message ?? getErrorMessage(search.error, errors));

  const find = (event: FormEvent) => {
    event.preventDefault();
    const wanted = typed.trim();
    if (wanted === "") return;
    const next = /^https?:\/\//i.test(wanted) ? wanted : `http://${wanted}`;
    setPicked(null);
    setAsking(false);
    if (next === address) void search.refetch();
    else setAddress(next);
  };

  const use = async () => {
    if (server === null || model === undefined) return;
    setFailure(null);
    try {
      const profile = await profileFor({
        provider: "ollama",
        providerName: "Ollama",
        model: model.id,
        secretId: null,
        baseUrl: server.base_url,
      });
      onReady(profile, model.id);
    } catch (error) {
      setFailure(getErrorMessage(error, errors));
    }
  };

  const title = search.isFetching
    ? t("looking")
    : server === null
      ? t("nothing")
      : models.length === 0
        ? t("empty")
        : t("found");
  return (
    <>
      <StepHeader
        title={title}
        hint={
          search.isFetching
            ? undefined
            : server === null
              ? t(address === null ? "nothingHint" : "nothingAt")
              : server.base_url
        }
        onBack={onBack}
      />
      <div className="border-t" aria-busy={search.isFetching}>
        {search.isFetching ? (
          <div className="space-y-2 p-4" role="status" aria-label={t("looking")}>
            <Skeleton className="h-11 rounded-xl" />
            <Skeleton className="h-11 rounded-xl" />
          </div>
        ) : (
          model && (
            <div role="radiogroup" aria-label={t("models")} className="divide-border/70 divide-y">
              {models.map((entry, index) => (
                <ModelChoice
                  key={entry.id}
                  name={`${id}-model`}
                  model={entry}
                  recommended={index === 0 && entry.tools === true}
                  checked={entry.id === model.id}
                  disabled={pending}
                  onChoose={() => setPicked(entry.id)}
                />
              ))}
            </div>
          )
        )}
        {!search.isFetching && (
          <div className={cn("space-y-3 p-4", model && "border-t")}>
            {model?.tools === false && (
              <p className="text-warning-ink text-[13px] leading-[1.125rem]">{t("noTools")}</p>
            )}
            {(model === undefined || asking) && (
              <form onSubmit={find} className="space-y-1.5">
                <Label htmlFor={`${id}-address`}>{t("address")}</Label>
                <div className="flex gap-2">
                  <Input
                    id={`${id}-address`}
                    value={typed}
                    aria-invalid={refusal !== null || undefined}
                    aria-describedby={refusal ? `${id}-refusal` : undefined}
                    inputMode="url"
                    autoCapitalize="none"
                    spellCheck={false}
                    placeholder="http://192.168.1.20:11434"
                    onChange={(event) => setTyped(event.target.value)}
                  />
                  <Button type="submit" variant="outline" disabled={typed.trim() === ""}>
                    {t("find")}
                  </Button>
                </div>
                {refusal && <StepFailure id={`${id}-refusal`}>{refusal}</StepFailure>}
              </form>
            )}
            {failure && <StepFailure>{failure}</StepFailure>}
            <div className="flex flex-wrap items-center gap-2">
              {model && (
                <Button type="button" size="sm" loading={pending} onClick={() => void use()}>
                  {t("use", { model: model.id })}
                </Button>
              )}
              {model && !asking && (
                <Button type="button" size="sm" variant="ghost" onClick={() => setAsking(true)}>
                  {t("another")}
                </Button>
              )}
              <Button type="button" size="sm" variant="ghost" onClick={onElsewhere}>
                {t("other")}
              </Button>
            </div>
          </div>
        )}
      </div>
      <p className="text-muted-foreground flex items-start gap-2 border-t px-4 py-3 text-xs">
        <HardDrive className="mt-px size-3.5 shrink-0" aria-hidden />
        {t("private")}
      </p>
    </>
  );
}

function ModelChoice({
  name,
  model,
  recommended,
  checked,
  disabled,
  onChoose,
}: {
  name: string;
  model: LocalModel;
  recommended: boolean;
  checked: boolean;
  disabled: boolean;
  onChoose: () => void;
}) {
  const t = useTranslations("modelSource.local");
  const format = useFormatter();
  return (
    <label className="hover:bg-muted/50 has-focus-visible:bg-muted/50 flex min-h-13 cursor-pointer items-center gap-3 px-4 py-2.5">
      <input
        type="radio"
        name={name}
        checked={checked}
        disabled={disabled}
        onChange={onChoose}
        className="accent-foreground size-4 shrink-0"
      />
      <span className="min-w-0 flex-1 truncate text-sm font-medium">{model.id}</span>
      {recommended && <Badge variant="success">{t("recommended")}</Badge>}
      {model.tools === false && <Badge variant="secondary">{t("chatOnly")}</Badge>}
      {model.size_bytes !== null && (
        <span className="text-muted-foreground shrink-0 text-[13px] tabular-nums">
          {format.number(model.size_bytes / GIGABYTE, {
            style: "unit",
            unit: "gigabyte",
            maximumFractionDigits: 1,
          })}
        </span>
      )}
    </label>
  );
}

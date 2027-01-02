"use client";

import { useState } from "react";
import { Command } from "cmdk";
import { ArrowRight, Check, RefreshCw, Search } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { ModelIcon } from "@/components/icons/model-icon";
import { Button, Skeleton } from "@/components/ui";
import type { ChatModelPaneProps } from "@/components/chat/chat-model-library";
import { modelIdIsWellFormed } from "@/components/agents/add-model";
import type { ProviderModel } from "@/hooks/use-model-providers";
import { catalogModelName, contextWindowLabel, modelName } from "@/lib/model-profiles";
import { cn } from "@/lib/utils";
import styles from "./start-models.module.css";

/**
 * A full-width catalog, after a provider and its account have been chosen.
 *
 * Picking a row only puts the model in the card above the list, with what it
 * holds and costs; nothing is saved until "Use this model". A first run is a
 * decision, and a stray click in a list of hundreds should not make it.
 */
export function StartModelCatalog(props: ChatModelPaneProps) {
  const t = useTranslations("chat.modelPicker");
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<string | null>(null);
  const catalog = new Map(props.models.map((entry) => [entry.id, entry]));
  for (const profile of props.catalogProfiles ?? props.profiles) {
    if (!catalog.has(profile.model))
      catalog.set(profile.model, {
        id: profile.model,
        name: modelName(profile),
        context_length: profile.context_length,
      });
  }
  const needle = query.trim().toLocaleLowerCase();
  const models = [...catalog.values()].filter((entry) =>
    `${entry.id} ${entry.name}`.toLocaleLowerCase().includes(needle),
  );
  const busy = props.disabled || props.loading || props.catalogRefreshing || props.applying;
  const custom =
    props.allowCustom !== false &&
    query.trim() &&
    !catalog.has(query.trim()) &&
    modelIdIsWellFormed(props.providerId, query.trim());
  const chosen = picked ?? (props.model || null);
  const source = props.catalogSource
    ? t(
        props.catalogSource === "live"
          ? "catalogLive"
          : props.catalogSource === "curated"
            ? "catalogFallback"
            : "catalogUnlisted",
      )
    : undefined;
  return (
    <div className={styles.catalog}>
      <ChosenModel
        id={chosen}
        model={chosen ? catalog.get(chosen) : undefined}
        providerId={props.providerId}
        inUse={chosen !== null && chosen === props.model}
        disabled={busy}
        onUse={() => chosen && props.onModelChange(chosen)}
      />
      <Command label={t("searchModels")} shouldFilter={false} loop className={styles.catalogBox}>
        <div className={styles.catalogToolbar} data-start-catalog-toolbar>
          <div className={styles.search}>
            <Search aria-hidden className="text-muted-foreground size-4 shrink-0" />
            <Command.Input
              value={query}
              onValueChange={setQuery}
              placeholder={
                props.loading ? t("searchModels") : t("searchCount", { count: catalog.size })
              }
              aria-label={t("searchModels")}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
            />
          </div>
          {props.catalogConnection && (
            <div className={styles.catalogConnection}>{props.catalogConnection}</div>
          )}
          {props.onRefresh && (
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={t("refreshCatalog")}
              title={source}
              disabled={props.loading || props.catalogRefreshing}
              onClick={props.onRefresh}
            >
              <RefreshCw
                aria-hidden
                className={cn(
                  "size-3.5",
                  props.catalogRefreshing && "animate-spin motion-reduce:animate-none",
                )}
              />
            </Button>
          )}
        </div>
        {props.catalogError ? (
          <p role="alert" className={cn(styles.catalogNote, "text-destructive-ink")}>
            {t("catalogFailed")}
          </p>
        ) : (
          props.catalogSource &&
          props.catalogSource !== "live" && <p className={styles.catalogNote}>{source}</p>
        )}
        <Command.List className={styles.modelList}>
          {props.loading ? (
            <div role="status" aria-label={t("loadingModels")} className="grid gap-2 p-1.5">
              {Array.from({ length: 5 }, (_, index) => (
                <Skeleton key={index} className="h-9 rounded-lg" />
              ))}
            </div>
          ) : (
            <>
              <Command.Empty className={styles.empty}>
                {t(query.trim() ? "noMatchingModels" : "searchOrType")}
              </Command.Empty>
              {models.map((entry) => (
                <Command.Item
                  key={entry.id}
                  value={entry.id}
                  disabled={busy}
                  onSelect={() => setPicked(entry.id)}
                  className={styles.model}
                  data-chosen={entry.id === chosen || undefined}
                >
                  <ModelIcon model={entry.id} provider={props.providerId} />
                  <span>{catalogModelName(entry.id, entry.name)}</span>
                  {entry.id === chosen ? (
                    <Check aria-label={t("selected")} className="size-4 shrink-0" />
                  ) : (
                    entry.context_length && (
                      <span aria-hidden className={styles.modelContext}>
                        {contextWindowLabel(entry.context_length)}
                      </span>
                    )
                  )}
                </Command.Item>
              ))}
              {custom && (
                <Command.Item
                  value={`custom:${query.trim()}`}
                  disabled={busy}
                  onSelect={() => setPicked(query.trim())}
                  className={styles.model}
                >
                  {t("customModel", { model: query.trim() })}
                </Command.Item>
              )}
            </>
          )}
        </Command.List>
      </Command>
    </div>
  );
}

/** The model the catalog's choice falls on, what it holds and costs, and the one button that saves it. */
function ChosenModel({
  id,
  model,
  providerId,
  inUse,
  disabled,
  onUse,
}: {
  id: string | null;
  model: ProviderModel | undefined;
  providerId: string;
  inUse: boolean;
  disabled: boolean;
  onUse: () => void;
}) {
  const t = useTranslations("start.modelSetup");
  const format = useFormatter();
  const pricing = model?.automatic_pricing;
  const price = (amount: string) =>
    format.number(Number(amount), {
      style: "currency",
      currency: pricing?.currency ?? "USD",
      maximumFractionDigits: 3,
      minimumFractionDigits: 0,
    });
  const facts = [
    model?.context_length
      ? t("modelContext", { context: contextWindowLabel(model.context_length) })
      : null,
    pricing
      ? t("modelPrice", { input: price(pricing.input), output: price(pricing.output) })
      : null,
  ].filter((fact) => fact !== null);
  return (
    <div className={styles.chosen} data-start-chosen-model aria-live="polite">
      {id ? (
        <>
          <ModelIcon
            model={id}
            provider={providerId}
            className="size-10 rounded-lg [&>span]:size-5 [&>svg]:size-5"
          />
          <div className={styles.chosenText}>
            <span className={styles.chosenName}>{catalogModelName(id, model?.name)}</span>
            {facts.length > 0 && <span className={styles.chosenFacts}>{facts.join(" · ")}</span>}
          </div>
          {inUse ? (
            <span className={styles.inUse}>
              <Check aria-hidden className="size-4" />
              {t("modelInUse")}
            </span>
          ) : (
            <Button type="button" className={styles.use} disabled={disabled} onClick={onUse}>
              {t("useModel")}
              <ArrowRight aria-hidden className="size-4" />
            </Button>
          )}
        </>
      ) : (
        <p className={styles.chosenEmpty}>{t("pickModel")}</p>
      )}
    </div>
  );
}

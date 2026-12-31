"use client";

import { useQuery } from "@tanstack/react-query";
import { Lock } from "lucide-react";
import { useState } from "react";
import { useTranslations } from "next-intl";

import {
  EmbeddingProviderFields,
  useEmbeddingProviders,
  useEndpointEmbeddingModels,
} from "@/components/kb/embedding-picker";
import { ProbeResult } from "@/components/kb/probe-result";
import { ProbeTestButton } from "@/components/kb/probe-test-button";
import { useProbeGate } from "@/hooks/use-probe-gate";
import { getErrorMessage } from "@/lib/api-error";
import { estimateKbProbe, probeKbEmbedding } from "@/lib/embedding-probe-api";
import { qk } from "@/lib/query-keys";
import type { EmbeddingProviderInput, KnowledgeBase } from "@/types";

/** The widest vector the index can hold; the same bound the server measures a custom model against. */
const MAX_INDEXED_DIM = 4000;

/** The embedding fields a refusal can name, so the dialog can place it under them. */
export const EMBEDDING_FIELDS = [
  "embedding_provider",
  "embedding_model",
  "embedding_secret_id",
  "embedding_endpoint_id",
  "embedding_base_url",
  "probe_token",
] as const;

/**
 * Where a collection's embeddings are served from, as an edit in progress.
 *
 * The model stays: the vector column was created at its width and every stored
 * vector is in its space. The provider, its key and its address can move - the
 * same model served from elsewhere is the same model - but only once a Test of
 * exactly the values in the form has re-embedded a few stored chunks and found
 * the same vectors, or after a confirmed save without one. A custom endpoint
 * serves whatever model it names, so for one the model is typed and tested too.
 *
 * State starts from `kb` when the edit opens; the dialog is mounted only while
 * open, so reopening starts from what the server holds.
 */
export function useEmbeddingMove(kb: KnowledgeBase) {
  const { models, unreadable } = useEmbeddingProviders();
  const [provider, setProvider] = useState(kb.embedding_provider);
  const [secretId, setSecretId] = useState<string | null>(kb.embedding_secret_id);
  const [baseUrl, setBaseUrl] = useState(kb.embedding_base_url ?? "");
  const [endpointId, setEndpointId] = useState<string | null>(kb.embedding_endpoint_id);
  const [customModel, setCustomModel] = useState(kb.embedding_model);

  // Only providers that serve this collection's model at its recorded width: the
  // server refuses every other move, and nobody should have to find that out twice.
  const deploymentOnly = kb.scope === "app";
  const usable = (models?.providers ?? []).filter(
    (entry) =>
      (!deploymentOnly || entry.keyless || entry.any_model) &&
      (entry.models.some(
        (model) => model.model === kb.embedding_model && model.dim === kb.embedding_dim,
      ) ||
        (entry.any_model && kb.embedding_dim >= 1 && kb.embedding_dim <= MAX_INDEXED_DIM)),
  );
  const custom = usable.find((entry) => entry.provider === provider)?.any_model === true;
  const typedModel = customModel.trim();
  // An endpoint that lists its models and leaves this one out is refused on save.
  const { served, checking } = useEndpointEmbeddingModels(provider, baseUrl);
  const endpointLacksModel =
    !custom &&
    served?.source === "live" &&
    !served.models.some((entry) => entry.model === kb.embedding_model);
  const moved =
    provider !== kb.embedding_provider ||
    secretId !== kb.embedding_secret_id ||
    endpointId !== kb.embedding_endpoint_id ||
    baseUrl.trim() !== (kb.embedding_base_url ?? "") ||
    (custom && typedModel !== kb.embedding_model);
  const incomplete = custom && (typedModel === "" || endpointId === null);
  const gate = useProbeGate({
    provider,
    secretId,
    endpointId,
    baseUrl: baseUrl.trim(),
    model: custom ? typedModel : null,
  });
  const estimate = useQuery({
    queryKey: qk.kb.probeEstimate(kb.id),
    queryFn: () => estimateKbProbe(kb.id),
    enabled: moved,
  });

  const proposed = (): EmbeddingProviderInput => ({
    embedding_provider: provider,
    ...(baseUrl.trim() !== (kb.embedding_base_url ?? "")
      ? { embedding_base_url: provider === "openrouter" ? baseUrl.trim() || null : null }
      : {}),
    // Absent means "leave it alone" on a partial update. There is no
    // deployment-wide key to go back to, so a key or a connection is only ever
    // replaced, never cleared.
    ...(secretId === null ? {} : { embedding_secret_id: secretId }),
    ...(endpointId === null ? {} : { embedding_endpoint_id: endpointId }),
    ...(custom && typedModel !== kb.embedding_model ? { embedding_model: typedModel } : {}),
  });

  return {
    kb,
    models,
    unreadable,
    usable,
    deploymentOnly,
    provider,
    setProvider,
    secretId,
    setSecretId,
    baseUrl,
    setBaseUrl,
    endpointId,
    setEndpointId,
    customModel,
    setCustomModel,
    custom,
    checking,
    endpointLacksModel,
    moved,
    incomplete,
    gate,
    estimate,
    proposed,
    /** Runs the Test of the values in the form; a refusal is the caller's to place. */
    test: () => gate.test(() => probeKbEmbedding(kb.id, proposed())),
  };
}

export type EmbeddingMove = ReturnType<typeof useEmbeddingMove>;

/** The embeddings section of the edit dialog: the fixed model, then where it is served from. */
export function EmbeddingMoveFields({
  move,
  error,
  disabled,
  onTest,
}: {
  move: EmbeddingMove;
  /** The first refusal the server gave about an embedding field. */
  error?: string;
  disabled: boolean;
  onTest: () => void;
}) {
  const t = useTranslations("kb");
  const tErrors = useTranslations("errors");
  const { kb, models, estimate } = move;

  return (
    <div className="space-y-3">
      {move.custom ? (
        // A custom endpoint names its model, so the model is typed below - and
        // tested against the stored chunks like any other move.
        <p className="text-muted-foreground text-xs">
          {t("modelTestedAgainstStored")} {t("dimensions", { count: kb.embedding_dim })}
        </p>
      ) : (
        <div className="border-border flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border px-3 py-2">
          <Lock className="text-muted-foreground h-3.5 w-3.5 shrink-0" aria-hidden />
          <span className="text-muted-foreground text-xs">{t("model")}</span>
          <span className="font-mono text-sm">{kb.embedding_model}</span>
          <span className="text-muted-foreground text-xs">
            {t("dimensions", { count: kb.embedding_dim })}
          </span>
        </div>
      )}
      {models === undefined ? (
        move.unreadable ? (
          <p className="text-destructive-ink text-sm">{t("modelsUnreadable")}</p>
        ) : (
          <p className="text-muted-foreground text-sm">{t("loadingModels")}</p>
        )
      ) : (
        <EmbeddingProviderFields
          models={{ ...models, providers: move.usable }}
          deploymentOnly={move.deploymentOnly}
          provider={move.provider}
          secretId={move.secretId}
          endpointId={move.endpointId}
          baseUrl={move.baseUrl}
          onBaseUrl={move.setBaseUrl}
          onProvider={move.setProvider}
          onSecretId={move.setSecretId}
          onEndpointId={move.setEndpointId}
          model={move.customModel}
          onModel={move.setCustomModel}
          allowFreeModel
          idPrefix="kb-edit-embedding"
        />
      )}
      {move.endpointLacksModel && (
        <p className="text-destructive-ink text-xs">
          {t("endpointLacksCollectionModel", { model: kb.embedding_model })}
        </p>
      )}
      {error !== undefined && <p className="text-destructive-ink text-xs">{error}</p>}
      {move.moved && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <ProbeTestButton
              status={move.gate.status}
              disabled={
                disabled ||
                move.checking ||
                move.endpointLacksModel ||
                estimate.data === undefined ||
                move.incomplete
              }
              onClick={onTest}
            />
            {estimate.data ? (
              <span className="text-muted-foreground text-xs">
                {t("testCost", { count: estimate.data.max_calls })}
              </span>
            ) : estimate.error ? (
              <span className="text-destructive-ink text-xs">
                {getErrorMessage(estimate.error, tErrors, t("testCostUnavailable"))}
              </span>
            ) : null}
          </div>
          {move.gate.result && <ProbeResult result={move.gate.result} />}
          {move.gate.status === "failed" && (
            <p className="text-muted-foreground text-xs">{t("probeFailedAdvice")}</p>
          )}
        </div>
      )}
    </div>
  );
}

"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { ImportDestinationPicker } from "@/components/agents/import-destination-picker";
import {
  Button,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useDraftRestore } from "@/hooks/use-portability";
import { getErrorMessage } from "@/lib/api-error";
import type { DraftKind } from "@/lib/imported-draft";
import type { BundleResource, ImportReceipt } from "@/lib/portability-api";

export function ImportedDraftRestore({
  receipt,
  resources,
}: {
  receipt: ImportReceipt;
  resources: BundleResource[];
}) {
  const t = useTranslations("portability");
  const id = useId();
  const [key, setKey] = useState("");
  const sources = resources.filter(
    (item) => (item.kind === "workflow" || item.kind === "agent") && receipt.created[item.key],
  );
  if (!sources.length) return null;
  const source = sources.find((row) => row.key === key);
  const sourceId = receipt.created[key];
  return (
    <div className="space-y-2 border-t pt-4">
      <Label htmlFor={id}>{t("restoreFromCopy")}</Label>
      <Select value={key} onValueChange={setKey}>
        <SelectTrigger id={id}>
          <SelectValue placeholder={t("chooseCopy")} />
        </SelectTrigger>
        <SelectContent>
          {sources.map((item) => (
            <SelectItem key={item.key} value={item.key}>
              {item.kind === "agent" ? t("groups.agents") : t("groups.workflows")} · {item.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {sourceId && source && (source.kind === "workflow" || source.kind === "agent") && (
        <DraftDestination key={sourceId} kind={source.kind} sourceId={sourceId} />
      )}
    </div>
  );
}

function DraftDestination({ kind, sourceId }: { kind: DraftKind; sourceId: string }) {
  const t = useTranslations("portability");
  const errors = useTranslations("errors");
  const id = useId();
  const [target, setTarget] = useState("");
  const { review, restore } = useDraftRestore(kind, sourceId);
  const busy = review.isPending || restore.isPending;
  const error = review.error ?? restore.error;
  const draft = review.data;
  if (restore.isSuccess) return <p role="status">{t("draftRestored")}</p>;
  return (
    <>
      <ImportDestinationPicker
        id={id}
        kind={kind}
        value={target}
        disabled={busy}
        onChange={(value) => {
          review.reset();
          restore.reset();
          setTarget(value);
        }}
      />
      <Button
        type="button"
        variant="outline"
        disabled={!target || target === sourceId || busy}
        onClick={() => {
          restore.reset();
          review.mutate(target);
        }}
      >
        {t("reviewRestore")}
      </Button>
      {(error || draft === null || target === sourceId) && (
        <p role="alert" className="text-destructive text-sm">
          {error ? getErrorMessage(error, errors, t("operationError")) : t("restoreUnavailable")}
        </p>
      )}
      {draft && (
        <ConfirmDialog
          open
          destructive
          loading={restore.isPending}
          title={t("restoreTitle", { target: draft.destination })}
          description={t("restoreWarning", { source: draft.source, id: draft.id })}
          confirmText={draft.destination.trim()}
          confirmLabel={t("replaceDraft")}
          onOpenChange={(open) => {
            if (!open) review.reset();
          }}
          onConfirm={() => restore.mutate(draft)}
        />
      )}
    </>
  );
}

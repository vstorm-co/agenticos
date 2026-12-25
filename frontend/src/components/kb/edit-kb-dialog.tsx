"use client";

import { Lock } from "lucide-react";
import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  EMBEDDING_FIELDS,
  EmbeddingMoveFields,
  useEmbeddingMove,
} from "@/components/kb/edit-kb-embeddings";
import {
  IngestionSettings,
  ModelReadingSettings,
  ParserCards,
} from "@/components/kb/ingestion-settings";
import { WhyDisabled } from "@/components/kb/probe-test-button";
import { UnverifiedSaveDialog } from "@/components/kb/unverified-save-dialog";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  FormField,
  Input,
  Label,
  Switch,
  Textarea,
} from "@/components/ui";
import { ContextHelp } from "@/components/ui/context-help";
import { MoreOptions } from "@/components/ui/more-options";
import { useUnsavedChanges } from "@/hooks/use-unsaved-changes";
import { submitFailure } from "@/lib/api-error";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import {
  INGESTION_FORM_FIELDS,
  ingestionProblems,
  isConnectedParser,
  sameIngestion,
} from "@/lib/ingestion-config";
import { cn } from "@/lib/utils";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import type { IngestionConfig, KnowledgeBase, KnowledgeBaseUpdateInput } from "@/types";

const MAX_NAME = 128;
const MAX_DESCRIPTION = 500;

const SCOPE_LABEL = {
  personal: "scopePersonal",
  org: "scopeOrg",
  app: "scopeApp",
} as const;

/**
 * Everything about a knowledge base that can still change, in the shape it was created in.
 *
 * The same sections as Create, in the same order, with what is fixed shown and
 * locked: who can search it was decided by its scope (sharing adds people and
 * groups from the page header), and the embedding model by the vectors already
 * stored. The provider, its key and its address can move once a Test passes.
 * Parsing settings apply to documents added from now on.
 *
 * One `PATCH` carries every changed part, so a save is all of it or none of it.
 * Mounted only while open, so it starts from the row the page holds; edits are
 * measured against that opening row, so a refetch that brings in somebody
 * else's change meanwhile does not make an untouched field look edited.
 */
export function EditKBDialog({
  kb,
  onOpenChange,
  onSave,
}: {
  kb: KnowledgeBase;
  onOpenChange: (open: boolean) => void;
  onSave: (input: KnowledgeBaseUpdateInput) => Promise<unknown>;
}) {
  const t = useTranslations("kb");
  const tScope = useTranslations("pages.kb");
  const tErrors = useTranslations("errors");
  const tVersions = useTranslations("editions");
  const [opening] = useState(kb);
  const [name, setName] = useState(kb.name);
  const [description, setDescription] = useState(kb.description ?? "");
  const [versions, setVersions] = useState(kb.editions_enabled);
  const [ingestion, setIngestion] = useState<IngestionConfig>(kb.ingestion_config);
  const [draftInvalid, setDraftInvalid] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [errors, setErrors] = useState<Readonly<Record<string, string>>>({});
  const move = useEmbeddingMove(opening);

  const ingestionChanged = !sameIngestion(ingestion, opening.ingestion_config);
  const problems = ingestionChanged
    ? {
        ...ingestionProblems(ingestion, t),
        ...(draftInvalid ? { docling_ocr_languages: t("doclingLanguageInvalid") } : {}),
      }
    : {};
  // Only a change to parsing needs a parser: an imported snapshot may hold a
  // connected parser with no connection, and a rename must not wait on one.
  const parserUnconnected =
    ingestionChanged && isConnectedParser(ingestion.pdf_parser) && !ingestion.parser_connection_id;

  const changes: KnowledgeBaseUpdateInput = {
    ...(name.trim() !== opening.name.trim() ? { name: name.trim() } : {}),
    ...(description.trim() !== (opening.description ?? "").trim()
      ? { description: description.trim() }
      : {}),
    ...(versions !== opening.editions_enabled ? { editions_enabled: versions } : {}),
    ...(ingestionChanged ? { ingestion_config: ingestion } : {}),
    ...(move.moved ? move.proposed() : {}),
  };
  const dirty = Object.keys(changes).length > 0;
  const settingsReady =
    name.trim() !== "" &&
    !parserUnconnected &&
    Object.keys(problems).length === 0 &&
    // Only a move is checked against the endpoint: a rename must not wait on a
    // model the provider has since dropped from its catalog.
    (!move.moved || (!move.checking && !move.endpointLacksModel && !move.incomplete));
  const tested = !move.moved || move.gate.token !== null;
  const savable = dirty && settingsReady && tested;
  const saveBlockedBy = !dirty
    ? null
    : !settingsReady
      ? t("blockedMissingSettings")
      : !tested
        ? t("blockedRunTest")
        : null;

  const source = useId();
  useUnsavedChanges(source, {
    dirty,
    save: savable ? () => save({}) : undefined,
    discard: () => onOpenChange(false),
  });
  const close = () => {
    if (!saving) useUnsavedChangesStore.getState().leave(() => onOpenChange(false), [source]);
  };

  const fail = (error: unknown) => {
    const failure = submitFailure(
      error,
      { fields: ["name", "description", ...EMBEDDING_FIELDS, ...INGESTION_FORM_FIELDS] },
      tErrors,
    );
    setErrors(failure.fields);
    if (INGESTION_FORM_FIELDS.some((field) => field !== "pdf_parser" && field in failure.fields))
      setDetailsOpen(true);
    if (failure.toast) toast.error(failure.toast);
  };

  /** Saves every changed part in one request; true once saved. */
  async function save(proof: Pick<KnowledgeBaseUpdateInput, "unverified">): Promise<boolean> {
    if (saving || !dirty || !settingsReady) return false;
    if (!proof.unverified && !tested) return false;
    setSaving(true);
    try {
      await onSave({
        ...changes,
        ...(move.moved && move.gate.token !== null ? { probe_token: move.gate.token } : {}),
        ...proof,
      });
      onOpenChange(false);
      return true;
    } catch (error) {
      fail(error);
      return false;
    } finally {
      setSaving(false);
    }
  }

  const runTest = async () => {
    setErrors({});
    try {
      await move.test();
    } catch (error) {
      fail(error);
    }
  };

  const embeddingError = EMBEDDING_FIELDS.map((field) => errors[field]).find(
    (message) => message !== undefined,
  );

  return (
    <Dialog open onOpenChange={close}>
      <DialogContent dismissible={!saving} className={cn(DIALOG_COLUMN, DIALOG_FORM)}>
        <DialogHeader>
          <DialogTitle>{t("editKnowledgeBase")}</DialogTitle>
          <DialogDescription className="truncate">{kb.name}</DialogDescription>
        </DialogHeader>
        <div className={cn(DIALOG_BODY, "scrollbar-thin")}>
          <fieldset disabled={saving} className="min-w-0 space-y-6">
            <legend className="sr-only">{t("editKnowledgeBase")}</legend>
            <FormField label={t("name")} htmlFor="kb-edit-name" error={errors.name} required>
              <Input
                id="kb-edit-name"
                value={name}
                maxLength={MAX_NAME}
                onChange={(event) => setName(event.target.value)}
              />
            </FormField>

            <div className="space-y-1.5">
              <div className="flex items-center gap-1">
                <Label>{t("whoCanSearchIt")}</Label>
                <ContextHelp>{t("whoCanSearchItLocked")}</ContextHelp>
              </div>
              <p className="text-muted-foreground flex items-center gap-2 text-sm">
                <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden />
                {tScope(SCOPE_LABEL[kb.scope])}
              </p>
            </div>

            <div className="flex items-start gap-3">
              <Switch
                id="kb-edit-versions"
                checked={versions}
                disabled={saving}
                aria-describedby="kb-edit-versions-hint"
                onCheckedChange={setVersions}
              />
              <div className="min-w-0 space-y-0.5">
                <Label htmlFor="kb-edit-versions">{tVersions("enabled")}</Label>
                <p id="kb-edit-versions-hint" className="text-muted-foreground text-xs">
                  {tVersions("enabledHint")}
                </p>
              </div>
            </div>

            <section className="space-y-3">
              <div className="flex items-center gap-1">
                <h3 className="text-foreground text-sm font-semibold">{t("embeddings")}</h3>
                <ContextHelp>{t("modelIsFixed")}</ContextHelp>
              </div>
              <EmbeddingMoveFields
                move={move}
                error={embeddingError}
                disabled={saving}
                onTest={() => void runTest()}
              />
            </section>

            <section className="space-y-3">
              <div className="flex items-center gap-1">
                <h3 className="text-foreground text-sm font-semibold">
                  {t("howDocumentsAreParsed")}
                </h3>
                <ContextHelp>{t("parsingAppliesFromNow")}</ContextHelp>
              </div>
              <ParserCards
                value={ingestion}
                onChange={setIngestion}
                disabled={saving}
                error={errors.pdf_parser}
                deploymentOnly={kb.scope === "app"}
              />
              <ModelReadingSettings
                idPrefix="kb-edit"
                value={ingestion}
                onChange={setIngestion}
                errors={{ ...problems, ...errors }}
                disabled={saving}
              />
              <MoreOptions
                label={t("parsingDetails")}
                open={detailsOpen}
                onOpenChange={setDetailsOpen}
              >
                <IngestionSettings
                  idPrefix="kb-edit"
                  value={ingestion}
                  onChange={setIngestion}
                  errors={{ ...problems, ...errors }}
                  disabled={saving}
                  withoutParser
                  withoutModelReading
                  deploymentOnly={kb.scope === "app"}
                  onDraftInvalid={setDraftInvalid}
                />
              </MoreOptions>
            </section>

            <MoreOptions label={t("moreOptions")}>
              <FormField
                label={t("descriptionOptional")}
                htmlFor="kb-edit-description"
                error={errors.description}
              >
                <Textarea
                  id="kb-edit-description"
                  rows={2}
                  value={description}
                  maxLength={MAX_DESCRIPTION}
                  onChange={(event) => setDescription(event.target.value)}
                />
              </FormField>
            </MoreOptions>
          </fieldset>
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" disabled={saving} onClick={close}>
            {t("cancel")}
          </Button>
          {move.moved && move.gate.token === null && (
            <Button
              type="button"
              variant="ghost"
              disabled={saving || !dirty || !settingsReady}
              onClick={() => setConfirming(true)}
            >
              {t("saveWithoutTest")}
            </Button>
          )}
          <WhyDisabled reason={saving ? null : saveBlockedBy}>
            <Button type="button" disabled={saving || !savable} onClick={() => void save({})}>
              {saving ? t("saving") : t("save")}
            </Button>
          </WhyDisabled>
        </DialogFooter>
        <UnverifiedSaveDialog
          open={confirming}
          onOpenChange={setConfirming}
          affected={move.estimate.data?.knowledge_bases ?? 1}
          onConfirm={() => {
            setConfirming(false);
            void save({ unverified: true });
          }}
        />
      </DialogContent>
    </Dialog>
  );
}

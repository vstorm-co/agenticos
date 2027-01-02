"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { MemberPicker } from "@/components/orgs/member-picker";
import { Button, Checkbox, ChoiceGroup, NativeSelect, Switch } from "@/components/ui";
import { SectionCard, SettingsRow } from "@/components/settings/settings-section";
import { useMembers } from "@/hooks/use-members";
import {
  useMemoryInboxDecisions,
  useMemoryInboxModelDecisions,
  useMemoryInboxRule,
  useMemoryObjectBackfill,
} from "@/hooks/use-memory-operations";
import { MEMORY_INBOX_MODES, MEMORY_INBOX_SOURCES, type MemoryInboxRule } from "@/lib/memory-api";
import { useOrgStore } from "@/stores";

export function MemoryOperations() {
  const t = useTranslations("pages.memory.operations");
  const org = useOrgStore((state) => state.activeOrgId) ?? "";
  const { rule, save } = useMemoryInboxRule(org);
  return (
    <section className="space-y-4" aria-label={t("title")}>
      <SectionCard framed title={t("inbox")} description={t("inboxHint")}>
        {rule.isPending && (
          <p role="status" className="text-muted-foreground text-sm">
            {t("loading")}
          </p>
        )}
        {rule.isError && (
          <p role="alert" className="text-destructive-ink text-sm">
            {t("loadFailed")}
          </p>
        )}
        {rule.data && (
          <>
            <InboxRuleForm
              key={rule.data.version}
              org={org}
              current={rule.data}
              save={(draft) => save.mutate(draft)}
              pending={save.isPending}
              failed={save.isError}
              reload={() => {
                save.reset();
                void rule.refetch();
              }}
            />
            {rule.data.version > 0 && (
              <InboxDecisions
                key={`decisions-${rule.data.version}`}
                org={org}
                version={rule.data.version}
                compareModel={Boolean(rule.data.shadow_model)}
              />
            )}
          </>
        )}
      </SectionCard>
      <ObjectBackfill org={org} />
    </section>
  );
}

function InboxRuleForm({
  org,
  current,
  save,
  pending,
  failed,
  reload,
}: {
  org: string;
  current: MemoryInboxRule;
  save: (rule: MemoryInboxRule) => void;
  pending: boolean;
  failed: boolean;
  reload: () => void;
}) {
  const t = useTranslations("pages.memory.operations");
  const id = useId();
  const [draft, setDraft] = useState(current);
  const { members, error } = useMembers(org);
  const invalid = draft.mode !== "off" && (!draft.recipient_ids.length || !draft.sources.length);
  return (
    <form
      aria-label={t("inbox")}
      onSubmit={(event) => {
        event.preventDefault();
        if (!invalid) {
          save(
            draft.mode !== "shadow" && draft.shadow_model
              ? { ...draft, shadow_model: false }
              : draft,
          );
        }
      }}
    >
      <fieldset disabled={pending} className="min-w-0">
        <SettingsRow
          label={<span id={`${id}-mode`}>{t("modeLabel")}</span>}
          description={t("modeHint", { mode: draft.mode })}
          control={
            <ChoiceGroup
              labelledBy={`${id}-mode`}
              value={draft.mode}
              onChange={(mode) => setDraft({ ...draft, mode })}
              options={MEMORY_INBOX_MODES.map((mode) => ({ value: mode, label: t(mode) }))}
            />
          }
        />
        {/* What the rule reads and who it tells matter only once it runs. */}
        {draft.mode !== "off" && (
          <>
            <SettingsRow label={t("sources")}>
              <div className="flex flex-wrap gap-x-6 gap-y-2">
                {MEMORY_INBOX_SOURCES.map((source) => (
                  <label key={source} className="flex items-center gap-2 text-sm">
                    <Checkbox
                      checked={draft.sources.includes(source)}
                      onCheckedChange={(checked) =>
                        setDraft({
                          ...draft,
                          sources:
                            checked === true
                              ? [...draft.sources, source]
                              : draft.sources.filter((item) => item !== source),
                        })
                      }
                    />
                    {t(source)}
                  </label>
                ))}
              </div>
            </SettingsRow>
            <SettingsRow
              label={t("recipientsLabel")}
              control={
                <MemberPicker
                  members={members}
                  selected={draft.recipient_ids}
                  onToggle={(member) => {
                    const selected = draft.recipient_ids.includes(member);
                    if (selected || draft.recipient_ids.length < 50) {
                      setDraft({
                        ...draft,
                        recipient_ids: selected
                          ? draft.recipient_ids.filter((item) => item !== member)
                          : [...draft.recipient_ids, member],
                      });
                    }
                  }}
                  label={(count) => t("recipients", { count })}
                  scope={t("inbox")}
                />
              }
            >
              {error && (
                <p role="alert" className="text-destructive-ink text-sm">
                  {t("loadFailed")}
                </p>
              )}
            </SettingsRow>
            <SettingsRow
              label={t("includeReview")}
              htmlFor={`${id}-review`}
              control={
                <Switch
                  id={`${id}-review`}
                  checked={draft.include_review}
                  onCheckedChange={(include_review) => setDraft({ ...draft, include_review })}
                />
              }
            />
            {draft.mode === "shadow" && (
              <SettingsRow
                label={t("shadowModel")}
                htmlFor={`${id}-model`}
                control={
                  <Switch
                    id={`${id}-model`}
                    checked={Boolean(draft.shadow_model)}
                    onCheckedChange={(shadow_model) => setDraft({ ...draft, shadow_model })}
                  />
                }
              />
            )}
          </>
        )}
      </fieldset>
      <div className="border-border mt-4 flex flex-wrap items-center justify-end gap-2 border-t pt-4">
        {invalid && <p className="text-muted-foreground me-auto text-sm">{t("ruleRequired")}</p>}
        {failed && (
          <p role="alert" className="text-destructive-ink me-auto text-sm">
            {t("saveFailed")}
          </p>
        )}
        {failed && (
          <Button type="button" variant="outline" size="sm" onClick={reload}>
            {t("reload")}
          </Button>
        )}
        <Button type="submit" size="sm" disabled={pending || invalid}>
          {t("save")}
        </Button>
      </div>
    </form>
  );
}

function InboxDecisions({
  org,
  version,
  compareModel,
}: {
  org: string;
  version: number;
  compareModel: boolean;
}) {
  const t = useTranslations("pages.memory.operations");
  const [selected, setSelected] = useState(version);
  const results = useMemoryInboxDecisions(org, selected);
  const showModel = compareModel || (selected > 0 && selected < version);
  const model = useMemoryInboxModelDecisions(org, selected, showModel);
  return (
    <div className="border-border mt-4 space-y-2 border-t pt-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium">{t("outcomes")}</h3>
        {/* Earlier versions stay comparable: a rule edited last week counted
            under its own number. */}
        {version > 1 && (
          <NativeSelect
            aria-label={t("version")}
            value={selected}
            onChange={(event) => setSelected(Number(event.target.value))}
            className="h-8 w-auto"
          >
            {Array.from({ length: version }, (_, index) => version - index).map((value) => (
              <option key={value} value={value}>
                {t("versionOption", { version: value })}
              </option>
            ))}
          </NativeSelect>
        )}
      </div>
      {results.isError && <p role="alert">{t("loadFailed")}</p>}
      {results.data?.length === 0 && (
        <p className="text-muted-foreground text-sm">{t("noOutcomes")}</p>
      )}
      <ul className="text-muted-foreground space-y-1 text-sm">
        {results.data?.map(({ change, outcome, count }) => (
          <li key={`${change}:${outcome}`}>{t("outcome", { change, outcome, count })}</li>
        ))}
      </ul>
      {showModel && model.isError && <p role="alert">{t("loadFailed")}</p>}
      {showModel && Boolean(model.data?.length) && (
        <ul className="space-y-1 text-sm">
          {model.data?.map(({ baseline_notify, recommendation, count }) => (
            <li key={`${baseline_notify}:${recommendation}`}>
              {t("modelComparison", {
                baseline: baseline_notify ? "notify" : "ignore",
                recommendation,
                count,
              })}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ObjectBackfill({ org }: { org: string }) {
  const t = useTranslations("pages.memory.operations");
  const { backfill, run } = useMemoryObjectBackfill(org);
  const state = backfill.data;
  return (
    <SectionCard
      framed
      title={t("backfill")}
      description={t("backfillHint")}
      action={
        <Button
          size="sm"
          variant="outline"
          disabled={backfill.isPending || backfill.isError || run.isPending}
          onClick={() => run.mutate(Boolean(state?.completed_at))}
        >
          {t(!state ? "start" : state.completed_at ? "restart" : "resume")}
        </Button>
      }
    >
      {state && (
        <p className="text-muted-foreground text-sm">
          {t("progress", { scanned: state.scanned, linked: state.linked })}
          {state.completed_at && ` · ${t("completed")}`}
        </p>
      )}
      {(backfill.isError || run.isError) && (
        <p role="alert" className="text-destructive-ink text-sm">
          {t("backfillFailed")}
        </p>
      )}
    </SectionCard>
  );
}

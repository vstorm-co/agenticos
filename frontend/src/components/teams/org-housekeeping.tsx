"use client";

import { Fragment, useEffect, useId, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { toast } from "sonner";
import { useTranslations } from "next-intl";

import { ServiceCard } from "@/components/settings/service-card";
import { HousekeepingHistory } from "@/components/teams/housekeeping-history";
import { ErrorState, LoadingState } from "@/components/states";
import { Button, Input, NativeDisclosure, Switch } from "@/components/ui";
import { HOUSEKEEPING_RULES_ANCHOR } from "@/lib/constants";
import { usePermissions } from "@/hooks";
import { useChanged } from "@/hooks/use-changed";
import { useHousekeepingSettings } from "@/hooks/use-housekeeping-settings";
import { useTenantId } from "@/hooks/use-organizations";
import { useUnsavedChanges } from "@/hooks/use-unsaved-changes";
import { submitFailure } from "@/lib/api-error";
import {
  HOUSEKEEPING_RULES,
  HOUSEKEEPING_SWITCHES,
  SWITCHES_AFTER,
  dayBounds,
  type HousekeepingRuleKey,
  type HousekeepingSwitchKey,
  type HousekeepingSettings,
  type HousekeepingSettingsUpdate,
} from "@/lib/housekeeping-api";
import type { Organization } from "@/types";
import { Perm } from "@/types/permissions";

type Draft = Record<HousekeepingRuleKey, { enabled: boolean; days: string }> &
  Record<HousekeepingSwitchKey, { enabled: boolean }>;

const FIELDS = HOUSEKEEPING_RULES.map((key) => `${key}.days`);

/** Every row is as tall as one holding a days field, with its switch at the end under the header's. */
const ROW = "flex min-h-13 flex-wrap items-center gap-3 py-2";

/** The suggestion thresholds on the Governance tab, or the key revocation on Security. */
type Scope = "suggestions" | "keys";

const RULES_OF: Record<Scope, readonly HousekeepingRuleKey[]> = {
  suggestions: HOUSEKEEPING_RULES.filter((key) => key !== "key_auto_revoke_policy"),
  keys: ["key_auto_revoke_policy"],
};

function draftOf(settings: HousekeepingSettings): Draft {
  return Object.fromEntries([
    ...HOUSEKEEPING_RULES.map((key) => [
      key,
      { enabled: settings[key].enabled, days: String(settings[key].days) },
    ]),
    ...HOUSEKEEPING_SWITCHES.map((key) => [key, { enabled: settings[key].enabled }]),
  ]) as Draft;
}

function changesOf(
  settings: HousekeepingSettings,
  draft: Draft,
  enabled: boolean,
): HousekeepingSettingsUpdate {
  const update: HousekeepingSettingsUpdate = {};
  if (enabled !== settings.enabled) update.enabled = enabled;
  for (const key of HOUSEKEEPING_RULES) {
    const change: { enabled?: boolean; days?: number } = {};
    if (draft[key].enabled !== settings[key].enabled) change.enabled = draft[key].enabled;
    if (draft[key].days.trim() !== String(settings[key].days)) {
      change.days = Number(draft[key].days.trim());
    }
    if (Object.keys(change).length > 0) update[key] = change;
  }
  for (const key of HOUSEKEEPING_SWITCHES) {
    if (draft[key].enabled !== settings[key].enabled) update[key] = { enabled: draft[key].enabled };
  }
  return update;
}

/**
 * The thresholds after which housekeeping suggests archiving or deleting.
 *
 * Drawn only on the active organization's page, because the settings endpoint
 * answers for the organization a request is stamped with. Anyone who reaches
 * the tab sees the thresholds; only `org:settings`, which the PATCH checks, may
 * change them.
 */
export function OrgHousekeeping({ org }: { org: Organization }) {
  const tenant = useTenantId();
  return tenant === org.id ? (
    <>
      <HousekeepingCard org={org} scope="suggestions" />
      <HousekeepingHistory />
    </>
  ) : null;
}

/**
 * Revoking API keys nobody has used for a while: the same housekeeping settings,
 * kept on the Security tab with the other controls over credentials.
 */
export function OrgKeyAutoRevoke({ org }: { org: Organization }) {
  const tenant = useTenantId();
  return tenant === org.id ? <HousekeepingCard org={org} scope="keys" /> : null;
}

function HousekeepingCard({ org, scope }: { org: Organization; scope: Scope }) {
  const t = useTranslations("teams.housekeeping");
  const tc = useTranslations("common");
  const { can } = usePermissions();
  const { settings, isLoading, error, refetch, isSaving } = useHousekeepingSettings(org.id);
  const editable = can(Perm.orgSettings);
  const keys = scope === "keys";
  const [header, setHeader] = useState<boolean | null>(null);
  if (useChanged(JSON.stringify(settings))) setHeader(null);
  const stored = settings && (keys ? settings.key_auto_revoke_policy.enabled : settings.enabled);

  let body;
  if (isLoading) body = <LoadingState variant="pending" />;
  else if (error || !settings)
    body = (
      <ErrorState
        description={t("loadFailed")}
        cta={{ label: tc("retry"), onClick: () => void refetch() }}
      />
    );
  else
    body = (
      <HousekeepingForm
        org={org}
        scope={scope}
        settings={settings}
        editable={editable}
        on={header ?? stored ?? false}
        onDiscardHeader={() => setHeader(null)}
      />
    );

  return (
    <div data-tour={keys ? "org-key-auto-revoke" : "org-housekeeping"}>
      <ServiceCard
        action={
          settings && (
            <Switch
              checked={header ?? stored ?? false}
              disabled={!editable || isSaving}
              onCheckedChange={(next) => setHeader(next === stored ? null : next)}
              aria-label={t(keys ? "keysTitle" : "title")}
            />
          )
        }
        title={t(keys ? "keysTitle" : "title")}
        description={t(keys ? "keysDescription" : "description")}
      >
        {!editable && <p className="text-muted-foreground mb-3 text-xs">{t("readOnly")}</p>}
        {body}
      </ServiceCard>
    </div>
  );
}

function HousekeepingForm({
  org,
  scope,
  settings,
  editable,
  on,
  onDiscardHeader,
}: {
  org: Organization;
  scope: Scope;
  settings: HousekeepingSettings;
  editable: boolean;
  /**
   * The switch in the card's header, saved with the rest: housekeeping as a whole on the
   * suggestions card, the unused key revocation on the keys card.
   */
  on: boolean;
  onDiscardHeader: () => void;
}) {
  const t = useTranslations("teams.housekeeping");
  const tc = useTranslations("common");
  const tErrors = useTranslations("errors");
  const { save, isSaving } = useHousekeepingSettings(org.id);
  const [draft, setDraft] = useState<Draft>(() => draftOf(settings));
  const [errors, setErrors] = useState<Record<string, string>>({});
  // The section renders once the organization has loaded, in the browser, so the hash
  // a link arrived with is there to read.
  const [linked] = useState(
    () => scope !== "keys" && window.location.hash === `#${HOUSEKEEPING_RULES_ANCHOR}`,
  );
  const [customising, setCustomising] = useState(linked);
  const disclosure = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (linked) disclosure.current?.scrollIntoView({ block: "start" });
  }, [linked]);

  if (useChanged(JSON.stringify(settings))) {
    setDraft(draftOf(settings));
    setErrors({});
  }

  const keys = scope === "keys";
  const enabled = keys ? settings.enabled : on;
  const update = changesOf(
    settings,
    keys
      ? { ...draft, key_auto_revoke_policy: { ...draft.key_auto_revoke_policy, enabled: on } }
      : draft,
    enabled,
  );
  const dirty = editable && Object.keys(update).length > 0;

  const handleSave = async (): Promise<boolean> => {
    const invalid: Record<string, string> = {};
    for (const key of HOUSEKEEPING_RULES) {
      const change = update[key];
      const { min, max } = dayBounds(key);
      if (
        change?.days !== undefined &&
        !(Number.isInteger(change.days) && change.days >= min && change.days <= max)
      ) {
        invalid[`${key}.days`] = t("daysRange", { min, max });
      }
    }
    if (Object.keys(invalid).length > 0) {
      setErrors(invalid);
      setCustomising(true);
      return false;
    }
    try {
      await save(update);
      setErrors({});
      toast.success(t(scope === "keys" ? "keysSaved" : "saved"));
      return true;
    } catch (failure) {
      const problem = submitFailure(failure, { fields: FIELDS }, tErrors);
      setErrors(problem.fields);
      if (Object.keys(problem.fields).length > 0) setCustomising(true);
      if (problem.toast) toast.error(problem.toast);
      return false;
    }
  };

  useUnsavedChanges(`org-housekeeping:${scope}:${org.id}`, {
    dirty,
    save: handleSave,
    discard: () => {
      setDraft(draftOf(settings));
      setErrors({});
      onDiscardHeader();
    },
  });

  const change = (
    key: HousekeepingRuleKey | HousekeepingSwitchKey,
    next: Partial<Draft[HousekeepingRuleKey]>,
  ) => {
    setDraft((current) => ({ ...current, [key]: { ...current[key], ...next } }));
    setErrors((current) => {
      const rest = { ...current };
      delete rest[`${key}.days`];
      return rest;
    });
  };

  const rules = (
    <ul className="divide-border divide-y">
      {RULES_OF[scope].map((key) => (
        <Fragment key={key}>
          <RuleRow
            rule={key}
            value={keys ? { ...draft[key], enabled: on } : draft[key]}
            error={errors[`${key}.days`] ?? null}
            disabled={!editable || isSaving}
            onChange={(next) => change(key, next)}
            switchable={!keys}
          />
          {SWITCHES_AFTER[key]?.map((pattern) => (
            <SwitchRow
              key={pattern}
              rule={pattern}
              enabled={draft[pattern].enabled}
              disabled={!editable || isSaving}
              onChange={(enabled) => change(pattern, { enabled })}
            />
          ))}
        </Fragment>
      ))}
    </ul>
  );

  return (
    <div className="space-y-3">
      {keys ? (
        <>
          {!settings.enabled && (
            <p className="text-muted-foreground text-xs">{t("keysSuspended")}</p>
          )}
          {rules}
        </>
      ) : (
        <>
          {enabled ? (
            <NativeDisclosure
              ref={disclosure}
              id={HOUSEKEEPING_RULES_ANCHOR}
              open={customising}
              onToggle={(event) => setCustomising(event.currentTarget.open)}
            >
              <summary className="text-sm">{t("customise")}</summary>
              <div className="space-y-3 pt-2">
                {rules}
                <div className="border-border border-t pt-2">
                  <ul>
                    <SwitchRow
                      rule="auto_pause"
                      enabled={draft.auto_pause.enabled}
                      disabled={!editable || isSaving}
                      onChange={(enabled) => change("auto_pause", { enabled })}
                    />
                  </ul>
                  <p className="text-muted-foreground text-xs">{t("autoPauseHint")}</p>
                </div>
              </div>
            </NativeDisclosure>
          ) : (
            <p className="text-muted-foreground text-xs">{t("offHint")}</p>
          )}
        </>
      )}
      {dirty && (
        <Button onClick={() => void handleSave()} disabled={isSaving}>
          {isSaving ? <Loader2 className="h-4 w-4 animate-spin" /> : tc("save")}
        </Button>
      )}
    </div>
  );
}

/** A pattern type, whose parameters are fixed: only switched on or off. */
function SwitchRow({
  rule,
  enabled,
  disabled,
  onChange,
}: {
  rule: HousekeepingSwitchKey;
  enabled: boolean;
  disabled: boolean;
  onChange: (enabled: boolean) => void;
}) {
  const t = useTranslations("teams.housekeeping");
  const id = useId();
  return (
    <li className={ROW}>
      <span id={`${id}-label`} className="min-w-0 flex-1 text-sm">
        {t(`rules.${rule}`)}
      </span>
      <Switch
        checked={enabled}
        disabled={disabled}
        onCheckedChange={onChange}
        aria-labelledby={`${id}-label`}
      />
    </li>
  );
}

function RuleRow({
  rule,
  value,
  error,
  disabled,
  onChange,
  switchable,
}: {
  rule: HousekeepingRuleKey;
  value: { enabled: boolean; days: string };
  error: string | null;
  disabled: boolean;
  onChange: (next: Partial<{ enabled: boolean; days: string }>) => void;
  /** False where the card's header switch turns the rule on and off instead. */
  switchable: boolean;
}) {
  const t = useTranslations("teams.housekeeping");
  const id = useId();
  const { min, max } = dayBounds(rule);
  return (
    <li className={ROW}>
      <span id={`${id}-label`} className="min-w-0 flex-1 text-sm">
        {t(`rules.${rule}`)}
      </span>
      <div className="flex flex-col items-end gap-1">
        <div className="flex items-center gap-2">
          <Input
            id={`${id}-days`}
            type="number"
            inputMode="numeric"
            min={min}
            max={max}
            className="w-20"
            value={value.days}
            disabled={disabled || !value.enabled}
            onChange={(event) => onChange({ days: event.target.value })}
            aria-labelledby={`${id}-label ${id}-unit`}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${id}-err` : undefined}
          />
          <span id={`${id}-unit`} className="text-muted-foreground text-xs">
            {t("days")}
          </span>
        </div>
        {error && (
          <p id={`${id}-err`} role="alert" className="text-destructive text-xs">
            {error}
          </p>
        )}
      </div>
      {switchable && (
        <Switch
          checked={value.enabled}
          disabled={disabled}
          onCheckedChange={(enabled) => onChange({ enabled })}
          aria-labelledby={`${id}-label`}
        />
      )}
      {rule === "key_auto_revoke_policy" && (
        <p className="text-muted-foreground w-full text-xs">{t("keyAutoRevokeHint")}</p>
      )}
      {rule === "member_removal" && (
        <p className="text-muted-foreground w-full text-xs">{t("memberRemovalHint")}</p>
      )}
    </li>
  );
}

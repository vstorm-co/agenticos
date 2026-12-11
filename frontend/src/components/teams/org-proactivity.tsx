"use client";

import { MonetaryInput } from "@/components/money/monetary-input";
import { useMonetaryInputs } from "@/hooks/use-monetary-inputs";
import { canonicalUsd } from "@/lib/money";
import { useMoney } from "@/components/providers/currency-provider";

import { useState, type ReactNode } from "react";
import { CalendarClock, Wallet } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { ModelProfilePicker } from "@/components/agents/model-profile-picker";
import { SetupIndicator } from "@/components/settings/setup-indicator";
import { proactivitySetupHints } from "@/lib/setup-hints";
import { SettingsSection } from "@/components/settings/settings-section";
import { ServiceCard } from "@/components/settings/service-card";
import {
  Button,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Textarea,
} from "@/components/ui";
import { FormField } from "@/components/ui/form-field";
import { useModelProviders, useOrganizations, usePermissions } from "@/hooks";
import { useChanged } from "@/hooks/use-changed";
import { useSettingsDraft } from "@/components/settings/settings-drafts";
import { useTenantId } from "@/hooks/use-organizations";
import { useSystemAgents } from "@/hooks/use-system-agents";
import { SystemAgentActivity } from "./org-system-agents";
import { submitFailure } from "@/lib/api-error";
import { cn } from "@/lib/utils";
import { WATCH_INTERVALS, cadenceLabel } from "@/lib/watch-cadence";
import type { Organization, ProactiveTiming } from "@/types";
import { Perm } from "@/types/permissions";

/** The fields the server names in a refusal, so a message lands under its input. */
const MODEL_FIELD = "proactive_model_profile_id";
const LIMIT_FIELD = "proactive_limit_usd";
const TEXT_FIELD = "welcome_dm_text";

/** ISO weekdays, Monday first. 2024-01-01 was a Monday. */
const WEEKDAYS = [1, 2, 3, 4, 5, 6, 7] as const;
const MONDAY = Date.UTC(2024, 0, 1);
const DAY_MS = 86_400_000;
const HOURS = Array.from({ length: 24 }, (_, hour) => hour);

interface Proactivity {
  enabled: boolean;
  modelId: string | null;
  limit: string;
  days: number[];
  hour: number;
  timing: ProactiveTiming;
  watches: boolean;
  watchMinutes: number;
}

/** What the organization has saved, as the form edits it; "1.000000" reads as "1". */
function stored(org: Organization): Proactivity {
  return {
    // On with no model is a real state (#3959): suggestions wait for a model.
    enabled: Boolean(org.proactive_enabled),
    modelId: org.proactive_model_profile_id ?? null,
    limit: canonicalUsd(org.proactive_limit_usd ?? "1"),
    days: org.proactive_days ?? [1, 2, 3, 4, 5],
    hour: org.proactive_hour ?? 5,
    timing: org.proactive_timing ?? "fixed",
    watches: org.proactive_watches_enabled ?? false,
    watchMinutes: org.proactive_watch_min_minutes ?? 60,
  };
}

/**
 * What the platform does for people on its own initiative (#2301), and whether
 * it does it at all: on in a new organization, with suggestions waiting for a
 * model somebody chooses (#3959).
 *
 * Two settings with two owners. The nightly look and the watches over people's
 * connections share a per-person background budget managed by `budgets:manage`.
 * Only conversation suggestions require the organization model; monitoring
 * uses its selected agent. The welcome message spends nothing and is the
 * organization's settings.
 */
export function OrgProactivity({
  org,
  collapsible = false,
  defaultOpen = false,
}: {
  org: Organization;
  collapsible?: boolean;
  defaultOpen?: boolean;
}) {
  const t = useTranslations("teams.proactive");
  const { can } = usePermissions();
  const tenantId = useTenantId();
  const { switchOrg } = useOrganizations();
  const nightly = can(Perm.budgetsManage);
  const welcome = can(Perm.orgSettings);
  if (tenantId !== org.id) {
    return (
      <SettingsSection title={t("title")} description={t(collapsible ? "summary" : "description")}>
        <p className="text-muted-foreground text-sm">{t("switchOrganizationHint")}</p>
        <Button onClick={() => switchOrg(org.id)}>
          {t("switchOrganization", { name: org.name })}
        </Button>
      </SettingsSection>
    );
  }
  if (!nightly && !welcome) return null;
  return (
    <div className="space-y-3">
      {nightly && (
        <NightlyForm
          key={`nightly:${org.id}`}
          org={org}
          collapsible={collapsible}
          defaultOpen={defaultOpen}
        />
      )}
      {welcome && <WelcomeForm key={`welcome:${org.id}`} org={org} collapsible={collapsible} />}
    </div>
  );
}

/** A feature's switch and explanation stay together, even when its settings are hidden. */
function FeaturePanel({
  title,
  status,
  description,
  id,
  checked,
  disabled,
  onChange,
  children,
  collapsible = false,
  defaultOpen = false,
}: {
  title: string;
  status?: ReactNode;
  description: string;
  id: string;
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
  children?: ReactNode;
  collapsible?: boolean;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  if (useChanged(defaultOpen) && defaultOpen) setOpen(true);
  return (
    <ServiceCard
      title={title}
      description={description}
      status={status}
      id={`${id}-settings`}
      collapsible={collapsible}
      open={open}
      onOpenChange={setOpen}
      action={
        <Switch
          id={id}
          aria-label={title}
          checked={checked}
          disabled={disabled}
          onCheckedChange={(enabled) => {
            onChange(enabled);
            setOpen(true);
          }}
        />
      }
    >
      {children}
    </ServiceCard>
  );
}

function NightlyForm({
  org,
  collapsible,
  defaultOpen,
}: {
  org: Organization;
  collapsible: boolean;
  defaultOpen: boolean;
}) {
  const monetary = useMonetaryInputs(org.id);
  const money = useMoney();
  const t = useTranslations("teams.proactive");
  const { roles } = useSystemAgents(true);
  const briefing = roles?.find((role) => role.role === "daily_briefing");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const { setProactivity } = useOrganizations();
  const { profiles, profilesStatus } = useModelProviders();
  const { can } = usePermissions();
  const [form, setForm] = useState(() => stored(org));
  const [pendingCreations, setPendingCreations] = useState(0);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);

  const saved = stored(org);
  if (useChanged(JSON.stringify(saved))) setForm(saved);
  const changed = JSON.stringify(form) !== JSON.stringify(saved) || monetary.has(LIMIT_FIELD);
  const dayName = new Intl.DateTimeFormat(locale, { weekday: "short", timeZone: "UTC" });
  const edit = (next: Partial<Proactivity>) => {
    setForm((current) => ({ ...current, ...next }));
    setErrors({});
  };

  const save = async (): Promise<boolean> => {
    const limit = form.limit.trim();
    if (form.limit.trim() === "" || !money.plan(money.inputValue(limit))) {
      setErrors({ [LIMIT_FIELD]: t("invalid") });
      return false;
    }
    setSaving(true);
    try {
      await setProactivity(
        org.id,
        monetary.payload({
          proactive_enabled: form.enabled,
          proactive_model_profile_id: form.modelId,
          ...(form.limit !== saved.limit || monetary.has(LIMIT_FIELD)
            ? { proactive_limit_usd: limit }
            : {}),
          proactive_days: form.days,
          proactive_hour: form.hour,
          proactive_timing: form.timing,
          proactive_watches_enabled: form.watches,
          proactive_watch_min_minutes: form.watchMinutes,
        }),
      );
      monetary.reset();
      toast.success(form.enabled || form.watches ? t("saved") : t("off"));
      return true;
    } catch (failure) {
      const problem = submitFailure(failure, { fields: [MODEL_FIELD, LIMIT_FIELD] }, tErrors);
      setErrors(problem.fields);
      if (problem.toast) toast.error(problem.toast);
      return false;
    } finally {
      setSaving(false);
    }
  };
  const discard = () => {
    setForm(saved);
    monetary.reset();
    setErrors({});
  };
  // A model being created in the picker holds the save the way a save in flight
  // does: saving before it lands would store the form without it.
  const inBar = useSettingsDraft(`org-proactivity:${org.id}`, {
    dirty: changed,
    saving: saving || pendingCreations > 0,
    save,
    discard,
  });

  return (
    <div className="space-y-4">
      <FeaturePanel
        collapsible={collapsible}
        defaultOpen={defaultOpen}
        title={t("nightly")}
        status={<SetupIndicator hints={proactivitySetupHints(org)} />}
        description={t("nightlyHint")}
        id="org-proactive-enabled"
        checked={form.enabled}
        disabled={saving}
        onChange={(enabled) => edit({ enabled })}
      >
        <p className="text-muted-foreground max-w-4xl text-[13px] leading-5">
          {t("runAttribution")}
        </p>
        {
          <div className="bg-card rounded-xl border p-4 sm:p-5">
            <fieldset
              id="org-proactive-model"
              className="min-w-0 space-y-2"
              disabled={saving}
              aria-invalid={!!errors[MODEL_FIELD]}
              aria-describedby={
                errors[MODEL_FIELD] ? "org-proactive-model-error" : "org-proactive-model-hint"
              }
            >
              <legend className="text-sm font-medium" data-tour="org-proactivity-model">
                {t("model")}
              </legend>
              <ModelProfilePicker
                profiles={profiles}
                generationSettings
                profilesStatus={profilesStatus}
                value={form.modelId}
                onChange={(modelId) => edit({ modelId })}
                onCreationPendingChange={(pending) =>
                  setPendingCreations((count) => count + (pending ? 1 : -1))
                }
                allowAdd={can(Perm.connectionsManage)}
                disabled={saving}
              />
              {errors[MODEL_FIELD] ? (
                <p id="org-proactive-model-error" className="text-destructive text-[13px]">
                  {errors[MODEL_FIELD]}
                </p>
              ) : (
                <p id="org-proactive-model-hint" className="text-muted-foreground text-[13px]">
                  {form.enabled && form.modelId === null ? t("waitingForModel") : t("modelHint")}
                </p>
              )}
            </fieldset>
          </div>
        }
        {(form.enabled || form.watches) && (
          <div className="grid items-stretch gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
            <div className="min-w-0 space-y-4">
              <h3 className="text-sm font-semibold">{t("budgetTitle")}</h3>
              <div className="mb-3 flex items-center gap-2 text-sm">
                <Wallet aria-hidden className="text-muted-foreground size-4 shrink-0" />
                <p className="text-muted-foreground leading-relaxed">{t("budgetHint")}</p>
              </div>
              <FormField
                label={t("label", { currency: money.currency ?? "—" })}
                htmlFor="org-proactive-limit"
                error={errors[LIMIT_FIELD] ?? null}
              >
                <MonetaryInput
                  id="org-proactive-limit"
                  monetary={monetary}
                  field={LIMIT_FIELD}

                  value={form.limit}
                  disabled={saving}
                  onValueChange={(value) => edit({ limit: value })}
                />
              </FormField>
            </div>
            <div className="min-w-0 space-y-4">
              <h3 className="text-sm font-semibold">{t("deliveryTitle")}</h3>
              <div className="mb-4 flex items-start gap-2 text-sm">
                <CalendarClock
                  aria-hidden
                  className="text-muted-foreground mt-0.5 size-4 shrink-0"
                />
                <p className="text-muted-foreground leading-relaxed">{t("deliveryHint")}</p>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <FormField label={t("days")} htmlFor="org-proactive-days" className="sm:col-span-2">
                  <div
                    id="org-proactive-days"
                    role="group"
                    aria-label={t("days")}
                    className="flex flex-wrap gap-1.5"
                  >
                    {WEEKDAYS.map((day) => {
                      const on = form.days.includes(day);
                      return (
                        <button
                          key={day}
                          type="button"
                          aria-pressed={on}
                          disabled={saving || (on && form.days.length === 1)}
                          onClick={() =>
                            edit({
                              days: on
                                ? form.days.filter((other) => other !== day)
                                : [...form.days, day].sort((a, b) => a - b),
                            })
                          }
                          className={cn(
                            "touch-hit min-h-9 min-w-9 rounded-lg border px-3 py-1.5 text-sm font-medium transition-colors",
                            on
                              ? "border-foreground/20 bg-accent text-foreground"
                              : "border-border bg-background text-muted-foreground hover:text-foreground",
                          )}
                        >
                          {dayName.format(MONDAY + (day - 1) * DAY_MS)}
                        </button>
                      );
                    })}
                  </div>
                </FormField>
                <FormField label={t("timing")} htmlFor="org-proactive-timing">
                  <Select
                    value={form.timing}
                    onValueChange={(timing) => edit({ timing: timing as ProactiveTiming })}
                    disabled={saving}
                  >
                    <SelectTrigger id="org-proactive-timing">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="fixed">{t("timingFixed")}</SelectItem>
                      <SelectItem value="before_work">{t("timingBeforeWork")}</SelectItem>
                    </SelectContent>
                  </Select>
                </FormField>
                <FormField
                  label={t("hour")}
                  htmlFor="org-proactive-hour"
                  description={form.timing === "fixed" ? t("hourHint") : t("hourFallbackHint")}
                >
                  <Select
                    value={String(form.hour)}
                    onValueChange={(hour) => edit({ hour: Number(hour) })}
                    disabled={saving}
                  >
                    <SelectTrigger id="org-proactive-hour">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {HOURS.map((hour) => (
                        <SelectItem key={hour} value={String(hour)}>
                          {`${String(hour).padStart(2, "0")}:00`}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </FormField>
              </div>
            </div>
          </div>
        )}
        {briefing && <SystemAgentActivity agent={briefing} />}
      </FeaturePanel>
      <FeaturePanel
        title={t("watches")}
        description={t("watchesHint")}
        id="org-proactive-watches"
        checked={form.watches}
        disabled={saving}
        onChange={(watches) => edit({ watches })}
        collapsible={collapsible}
      >
        <WatchPolicy minutes={form.watchMinutes} disabled={saving} onChange={edit} />
      </FeaturePanel>
      {changed && !inBar && (
        <div className="bg-card sticky bottom-[max(1rem,env(safe-area-inset-bottom))] z-10 grid gap-3 rounded-xl border p-3 shadow-lg sm:flex sm:flex-wrap sm:items-center sm:justify-between">
          <p role="status" className="text-muted-foreground text-sm">
            {t("unsavedChanges")}
          </p>
          <div className="grid min-w-0 grid-cols-2 gap-2 sm:flex sm:items-center max-sm:[&>button]:h-auto max-sm:[&>button]:min-h-9 max-sm:[&>button]:whitespace-normal">
            <Button variant="ghost" disabled={saving || pendingCreations > 0} onClick={discard}>
              {t("discardChanges")}
            </Button>
            <Button
              onClick={() => void save()}
              disabled={saving || pendingCreations > 0}
              loading={saving}
            >
              {t("save")}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

/** How often a watch may run at most here; any server a person connected may be watched. */
function WatchPolicy({
  minutes,
  disabled,
  onChange,
}: {
  minutes: number;
  disabled: boolean;
  onChange: (next: Partial<Proactivity>) => void;
}) {
  const t = useTranslations("teams.proactive");
  const tCadence = useTranslations("watches.cadence");
  return (
    <div>
      <FormField
        label={t("watchMinutes")}
        htmlFor="org-watch-minutes"
        description={t("watchMinutesHint")}
      >
        <Select
          value={String(minutes)}
          onValueChange={(value) => onChange({ watchMinutes: Number(value) })}
          disabled={disabled}
        >
          <SelectTrigger id="org-watch-minutes">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {WATCH_INTERVALS.map((each) => (
              <SelectItem key={each} value={String(each)}>
                {cadenceLabel(each, tCadence)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </FormField>
    </div>
  );
}

function WelcomeForm({ org, collapsible }: { org: Organization; collapsible: boolean }) {
  const t = useTranslations("teams.proactive");
  const tErrors = useTranslations("errors");
  const { setWelcomeDm } = useOrganizations();
  const saved = { enabled: org.welcome_dm_enabled ?? false, text: org.welcome_dm_text ?? "" };
  const [form, setForm] = useState(saved);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  if (useChanged(JSON.stringify(saved))) setForm(saved);
  const changed = form.enabled !== saved.enabled || form.text.trim() !== saved.text;

  const save = async (): Promise<boolean> => {
    setSaving(true);
    try {
      await setWelcomeDm(org.id, {
        welcome_dm_enabled: form.enabled,
        welcome_dm_text: form.text.trim() || null,
      });
      setError(null);
      toast.success(t("welcomeSaved"));
      return true;
    } catch (failure) {
      const problem = submitFailure(failure, { fields: [TEXT_FIELD] }, tErrors);
      setError(problem.fields[TEXT_FIELD] ?? null);
      if (problem.toast) toast.error(problem.toast);
      return false;
    } finally {
      setSaving(false);
    }
  };
  const discard = () => {
    setForm(saved);
    setError(null);
  };
  const inBar = useSettingsDraft(`org-welcome:${org.id}`, {
    dirty: changed,
    saving,
    save,
    discard,
  });

  return (
    <FeaturePanel
      title={t("welcome")}
      collapsible={collapsible}
      description={t("welcomeHint")}
      id="org-welcome-enabled"
      checked={form.enabled}
      disabled={saving}
      onChange={(enabled) => setForm((current) => ({ ...current, enabled }))}
    >
      {(form.enabled || changed) && (
        <div className="space-y-4">
          {
            <FormField
              label={t("welcomeText")}
              htmlFor="org-welcome-text"
              description={t("welcomeTextHint")}
              error={error}
            >
              <Textarea
                id="org-welcome-text"
                rows={3}
                maxLength={1000}
                value={form.text}
                disabled={saving}
                placeholder={t("welcomeTextPlaceholder")}
                onChange={(event) =>
                  setForm((current) => ({ ...current, text: event.target.value }))
                }
              />
            </FormField>
          }
          {changed && !inBar && (
            <div className="grid gap-3 sm:flex sm:flex-wrap sm:items-center sm:justify-between">
              <p role="status" className="text-muted-foreground text-sm">
                {t("unsavedChanges")}
              </p>
              <div className="grid min-w-0 grid-cols-2 gap-2 sm:flex sm:items-center max-sm:[&>button]:h-auto max-sm:[&>button]:min-h-9 max-sm:[&>button]:whitespace-normal">
                <Button variant="ghost" disabled={saving} onClick={discard}>
                  {t("discardChanges")}
                </Button>
                <Button onClick={() => void save()} disabled={saving} loading={saving}>
                  {t("save")}
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </FeaturePanel>
  );
}

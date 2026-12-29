"use client";

import { useState, type ReactNode } from "react";
import { endInput, endInstant } from "@/components/triggers/ends-at-field";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useAuthStore } from "@/stores";
import { effectiveDefaultRole } from "@/lib/default-organization-role";
import { useTranslations } from "next-intl";

import { DeploymentSettingsLayout } from "@/components/admin/deployment-settings-layout";
import { CurrencySettingsEditor } from "./currency-settings";
import { validCurrencySettings } from "@/lib/currency-api";
import { DeploymentUpdatesCard } from "@/components/admin/deployment-updates-card";
import { DiagnosticsCard } from "@/components/admin/diagnostics-card";
import { ApnsKeyCard } from "@/components/admin/apns-key-card";
import { useSignInProviders } from "@/components/auth/oauth-buttons";
import { ConsoleNavigationSelection } from "@/components/settings/console-navigation-controls";
import { ConsoleNoticeControls } from "@/components/settings/console-notice-controls";
import { CONFIGURABLE_NAVIGATION_GROUPS } from "@/lib/nav-sections";
import { ChatHomeControls } from "@/components/settings/chat-home-controls";
import {
  SETTINGS_ROWS,
  SectionCard,
  SettingsFold,
  SettingsRow,
} from "@/components/settings/settings-section";
import { BrandingImageField } from "@/components/admin/branding-image-field";
import { SignInPreview } from "@/components/admin/sign-in-preview";
import { DictationAudioCard } from "@/components/admin/dictation-audio-card";
import { DomainListField } from "@/components/admin/domain-list-field";
import { EmailConfirmationSetting } from "@/components/admin/email-confirmation-setting";
import { ErrorState } from "@/components/states";
import { LoadingForm } from "@/components/states/loading-form";
import {
  Button,
  FormField,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Textarea,
} from "@/components/ui";
import { useAdminOrganizations } from "@/hooks/use-admin-organizations";
import {
  DEFAULT_ORGANIZATION_ROLES,
  useDeploymentSettings,
  type DefaultOrganizationRole,
  type DeploymentSettingsPatch,
} from "@/hooks/use-deployment-settings";
import { fieldProblems, getErrorMessage } from "@/lib/api-error";
import {
  BUILT_IN_BRANDING,
  brandingImageUrl,
  type NoticeLevel,
  type SignupMode,
} from "@/lib/branding";

const CONFIGURABLE_NAVIGATION_KEYS = CONFIGURABLE_NAVIGATION_GROUPS.flatMap((group) =>
  group.items.map((item) => item.labelKey),
);

const SIGNUP_MODES: readonly SignupMode[] = ["open", "invite_only", "closed"];
const NOTICE_LEVELS: readonly NoticeLevel[] = ["info", "warning", "critical"];

/** The Select's value for "no default organization" - Radix refuses an empty one. */
const NO_DEFAULT = "none";

/**
 * The deployment's own settings - what it is called, what it looks like, who may
 * join it, and whether it is open.
 *
 * One page for all of it rather than four, because they are one row and one save.
 * The sections below are the reader's grouping, not four requests.
 *
 * **An empty input clears an override.** That is the whole editing model here: a
 * field left blank falls back to what this build ships with, so the placeholders
 * show the built-in rather than pretending the field is empty. It is also why the
 * save sends `null` and not `""` - the backend treats a blank as "give me the
 * default back", and storing `""` would render a sign-in page with no name on it.
 *
 * The draft is the server's row with this session's edits laid over it, and the
 * save sends only the edits. Copying the row into state on arrival would make every
 * save a full write of every field, so renaming the deployment would also resend -
 * and quietly re-assert - an announcement somebody else had changed meanwhile.
 */
type NoticeTimeField = "announcement_expires_at" | "maintenance_planned_end_at";
const NOTICE_TIME_FIELDS: readonly NoticeTimeField[] = [
  "announcement_expires_at",
  "maintenance_planned_end_at",
];

/** Stacked fields of several widths zig-zagged down each card; rows keep one rhythm. */
const ROWS = SETTINGS_ROWS;

export function DeploymentSettingsForm({ onContinue }: { onContinue?: () => void } = {}) {
  const t = useTranslations("pages.admin");
  const tc = useTranslations("common");
  const mfa = useTranslations("auth.mfa");
  const verified = useAuthStore((state) => state.user?.mfa_verified === true);
  const experience = useTranslations("consoleExperience");
  const tf = useTranslations("settingsFold");
  const tErrors = useTranslations("errors");
  const router = useRouter();
  const signInProviders = useSignInProviders();
  const { settings, isLoading, error, refetch, save, uploadImage, clearImage } =
    useDeploymentSettings();

  // Only the fields this administrator has touched. The draft is derived from them
  // over the server's answer rather than copied into state when it arrives, which
  // is what makes the PATCH honest: what is sent is what was edited, so saving the
  // name cannot silently rewrite an announcement somebody else changed meanwhile.
  // It is also why an upload - which answers with the whole row - immediately shows
  // its new mark without anything here re-seeding.
  const [edits, setEdits] = useState<DeploymentSettingsPatch>({});
  const [timing, setTiming] = useState<Partial<Record<NoticeTimeField, string>>>({});
  // Team organizations only: a personal one cannot be the default, and the
  // backend refuses it.
  const { organizations: teams } = useAdminOrganizations({
    kind: "team",
    limit: 100,
    sortBy: "name",
    sortDir: "asc",
  });

  if (error || (!settings && !isLoading)) {
    return (
      <ErrorState
        title={t("settingsUnreadable")}
        description={getErrorMessage(error, tErrors, t("settingsUnreadableBody"))}
        cta={{ label: tc("retry"), onClick: () => void refetch() }}
      />
    );
  }

  const draft: DeploymentSettingsPatch = {
    currency_settings: settings?.currency_settings,
    app_name: settings?.app_name,
    tagline: settings?.tagline,
    description: settings?.description,
    footer_text: settings?.footer_text,
    terms_url: settings?.terms_url,
    privacy_url: settings?.privacy_url,
    password_sign_in_enabled: settings?.password_sign_in_enabled,
    require_mfa: settings?.require_mfa,
    signup_mode: settings?.signup_mode,
    allowed_email_domains: settings?.allowed_email_domains,
    announcement: settings?.announcement,
    announcement_level: settings?.announcement_level,
    maintenance_mode: settings?.maintenance_mode,
    maintenance_message: settings?.maintenance_message,
    max_organizations_per_user: settings?.max_organizations_per_user,
    max_agents_per_organization: settings?.max_agents_per_organization,
    max_single_file_mb: settings?.max_single_file_mb,
    max_project_files_mb: settings?.max_project_files_mb,
    max_chat_files_mb: settings?.max_chat_files_mb,
    max_knowledge_base_files_mb: settings?.max_knowledge_base_files_mb,
    notify_impersonated_users: settings?.notify_impersonated_users,
    personal_organizations: settings?.personal_organizations,
    default_organization_id: settings?.default_organization_id,
    default_organization_role: settings?.default_organization_role,
    dictation_compressed_audio: settings?.dictation_compressed_audio,
    email_confirmation_required: settings?.email_confirmation_required,
    onboarding_reminders_available: settings?.onboarding_reminders_available,
    chat_costs_available: settings?.chat_costs_available,
    console_availability: settings?.console_availability,
    announcement_expires_at: settings?.announcement_expires_at,
    maintenance_planned_end_at: settings?.maintenance_planned_end_at,
    ...edits,
  };

  const defaultRole = effectiveDefaultRole(
    settings?.default_organization_id,
    draft.default_organization_id,
    draft.default_organization_role,
  );

  const set = <K extends keyof DeploymentSettingsPatch>(
    key: K,
    value: DeploymentSettingsPatch[K],
  ) => setEdits({ ...edits, [key]: value });

  // Empty fields restore defaults. File totals also accept an explicit zero for unlimited storage.
  const ceiling = (
    key:
      | "max_organizations_per_user"
      | "max_agents_per_organization"
      | "max_single_file_mb"
      | "max_project_files_mb"
      | "max_chat_files_mb"
      | "max_knowledge_base_files_mb",
  ) => ({
    type: "number",
    min: key.endsWith("_files_mb") ? 0 : 1,
    value: draft[key] === null || draft[key] === undefined ? "" : String(draft[key]),
    onChange: (event: { target: { value: string } }) =>
      set(key, event.target.value === "" ? null : Number(event.target.value)),
    disabled: save.isPending,
  });

  /** A text input's value, sent as `null` when emptied so the built-in returns. */
  const text = (key: keyof DeploymentSettingsPatch) => ({
    value: (draft[key] as string | null) ?? "",
    onChange: (event: { target: { value: string } }) =>
      set(key, (event.target.value || null) as DeploymentSettingsPatch[typeof key]),
    disabled: save.isPending,
  });

  const invalidTiming = NOTICE_TIME_FIELDS.some((field) => {
    const value = timing[field];
    return value !== undefined && endInstant(value) === undefined;
  });
  const timingField = (field: NoticeTimeField): ReactNode => {
    const value = timing[field] ?? endInput(draft[field]);
    const invalid = endInstant(value) === undefined;
    const expiry = field === "announcement_expires_at";
    return (
      <FormField
        layout="row"
        label={experience(expiry ? "announcementExpiry" : "maintenanceEnd")}
        htmlFor={field}
        description={experience(expiry ? "announcementExpiryHint" : "maintenanceEndHint", {
          zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
        })}
        error={invalid ? experience("invalidTime") : undefined}
      >
        <Input
          id={field}
          type="datetime-local"
          step="60"
          value={value}
          disabled={save.isPending}
          aria-invalid={invalid}
          onChange={(event) =>
            setTiming((current) => ({ ...current, [field]: event.target.value }))
          }
        />
      </FormField>
    );
  };

  const submit = () => {
    // `router.refresh()` because every surface that draws the name reads it from a
    // context the server resolved above `[locale]`: without it the form would show
    // a saved name the sidebar beside it still disagrees with.
    const changes = { ...edits };
    for (const field of NOTICE_TIME_FIELDS) {
      const raw = timing[field];
      if (raw === undefined) continue;
      const instant = endInstant(raw);
      if (instant === undefined) return;
      changes[field] = instant;
    }
    save.mutate(changes, {
      onSuccess: () => {
        setEdits({});
        setTiming({});
        router.refresh();
        onContinue?.();
      },
    });
  };

  const busy = uploadImage.isPending || clearImage.isPending;
  const availability = draft.console_availability;
  // What the folded console card says unopened: how much is switched off for everyone.
  const switchedOff =
    (availability?.navigation
      ? CONFIGURABLE_NAVIGATION_KEYS.filter((key) => !availability.navigation?.includes(key)).length
      : 0) +
    [
      availability?.desktop_install_prompt,
      availability?.product_notices,
      draft.chat_costs_available,
      draft.onboarding_reminders_available,
      ...Object.values({ ...settings?.chat_home_available, ...edits.chat_home_available }),
    ].filter((value) => value === false).length;
  const linkedChatLimit = draft.max_chat_files_mb == null;
  const invalidFiles =
    [
      draft.max_single_file_mb,
      draft.max_project_files_mb,
      draft.max_chat_files_mb,
      draft.max_knowledge_base_files_mb,
    ].some(
      (value) => value != null && (!Number.isInteger(value) || value < 0 || value > 2147483647),
    ) ||
    (draft.max_single_file_mb ?? 1) < 1 ||
    (draft.max_single_file_mb ?? 0) > 100;
  const confirmationRefusal = fieldProblems(save.error).find(
    (problem) => problem.field === "email_confirmation_required",
  )?.message;

  return (
    <LoadingForm loading={isLoading}>
      <DeploymentSettingsLayout
        guided={!!onContinue}
        onContinue={onContinue}
        dirty={Object.keys(edits).length > 0 || Object.keys(timing).length > 0}
        invalid={
          invalidTiming ||
          invalidFiles ||
          (draft.currency_settings != null && !validCurrencySettings(draft.currency_settings))
        }
        pending={save.isPending}
        failed={save.isError}
        onSave={submit}
        onDiscard={() => {
          setEdits({});
          setTiming({});
        }}
        files={
          <SectionCard framed title={t("fileLimitsTitle")} description={t("limitsFilesHint")}>
            <div className={ROWS}>
              <FormField
                layout="row"
                label={t("limitsSingle")}
                htmlFor="max_single_file_mb"
                description={t("limitsSingleHint", {
                  upload: settings?.upload_ceiling_mb ?? "…",
                  chat: settings?.chat_upload_ceiling_mb ?? "…",
                })}
              >
                <Input
                  id="max_single_file_mb"
                  max={100}
                  placeholder={t("limitsDefault")}
                  {...ceiling("max_single_file_mb")}
                />
              </FormField>
              <FormField layout="row" label={t("limitsProject")} htmlFor="max_project_files_mb">
                <Input
                  id="max_project_files_mb"
                  placeholder={t("limitsDefault")}
                  {...ceiling("max_project_files_mb")}
                />
              </FormField>
              <FormField
                layout="row"
                label={t("limitsChat")}
                htmlFor="max_chat_files_mb"
                description={
                  <label className="text-muted-foreground flex items-center gap-2 text-xs">
                    <Switch
                      checked={linkedChatLimit}
                      disabled={save.isPending}
                      onCheckedChange={(linked) =>
                        set(
                          "max_chat_files_mb",
                          linked
                            ? null
                            : (draft.max_project_files_mb ??
                                settings?.max_project_files_mb ??
                                3072),
                        )
                      }
                    />
                    {t("limitsLinked")}
                  </label>
                }
              >
                <Input
                  id="max_chat_files_mb"
                  placeholder={t("limitsDefault")}
                  {...ceiling("max_chat_files_mb")}
                  value={
                    linkedChatLimit
                      ? ceiling("max_project_files_mb").value
                      : ceiling("max_chat_files_mb").value
                  }
                  disabled={save.isPending || linkedChatLimit}
                />
              </FormField>
              <FormField
                layout="row"
                label={t("limitsKnowledge")}
                htmlFor="max_knowledge_base_files_mb"
              >
                <Input
                  id="max_knowledge_base_files_mb"
                  placeholder={t("limitsDefault")}
                  {...ceiling("max_knowledge_base_files_mb")}
                />
              </FormField>
            </div>
            <p className="text-muted-foreground text-xs leading-relaxed">
              {t("limitsStorage", {
                size: settings ? settings.stored_workspace_bytes / (1024 * 1024) : "…",
              })}
            </p>
          </SectionCard>
        }
        identity={
          <>
            <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_24rem]">
              <div className="grid gap-4 [&>*]:min-w-0">
                <SectionCard
                  framed
                  title={t("brandingIdentity")}
                  description={t("brandingIdentityHint")}
                  contentClassName={ROWS}
                >
                  <FormField
                    layout="row"
                    label={t("brandingName")}
                    htmlFor="app-name"
                    description={t("brandingNameHint")}
                  >
                    <Input
                      id="app-name"
                      // The built-in itself, so "empty means the default" is visible rather
                      // than described. Not copy: it is the product's own name, read from
                      // the one constant that holds it.
                      placeholder={BUILT_IN_BRANDING.appName}
                      maxLength={64}
                      {...text("app_name")}
                    />
                  </FormField>
                  <FormField
                    layout="row"
                    label={t("brandingTagline")}
                    htmlFor="tagline"
                    description={t("brandingTaglineHint")}
                  >
                    <Input
                      id="tagline"
                      placeholder={BUILT_IN_BRANDING.tagline}
                      maxLength={160}
                      {...text("tagline")}
                    />
                  </FormField>
                  <FormField
                    layout="row"
                    label={t("brandingDescription")}
                    htmlFor="description"
                    description={t("brandingDescriptionHint")}
                  >
                    <Input
                      id="description"
                      placeholder={BUILT_IN_BRANDING.description}
                      maxLength={320}
                      {...text("description")}
                    />
                  </FormField>
                  {/* Two short pickers side by side: the logo and the tab icon are one decision. */}
                  <div className="grid max-w-2xl gap-6 sm:grid-cols-2">
                    <BrandingImageField
                      kind="logo"
                      version={settings?.logo_version ?? null}
                      busy={busy}
                      onUpload={(file) => uploadImage.mutate({ kind: "logo", file })}
                      onClear={() => clearImage.mutate("logo")}
                    />
                    <BrandingImageField
                      kind="favicon"
                      version={settings?.favicon_version ?? null}
                      busy={busy}
                      onUpload={(file) => uploadImage.mutate({ kind: "favicon", file })}
                      onClear={() => clearImage.mutate("favicon")}
                    />
                  </div>
                </SectionCard>
                <SectionCard
                  framed
                  title={t("brandingLegal")}
                  description={t("brandingLegalHint")}
                  contentClassName={ROWS}
                >
                  <FormField layout="row" label={t("brandingFooter")} htmlFor="footer-text">
                    <Input id="footer-text" maxLength={280} {...text("footer_text")} />
                  </FormField>
                  <FormField
                    layout="row"
                    label={t("brandingTerms")}
                    htmlFor="terms-url"
                    description={t("brandingLinkHint")}
                  >
                    <Input
                      id="terms-url"
                      type="url"
                      placeholder="https://example.com/terms"
                      {...text("terms_url")}
                    />
                  </FormField>
                  <FormField layout="row" label={t("brandingPrivacy")} htmlFor="privacy-url">
                    <Input
                      id="privacy-url"
                      type="url"
                      placeholder="https://example.com/privacy"
                      {...text("privacy_url")}
                    />
                  </FormField>
                </SectionCard>
              </div>
              <SignInPreview
                name={draft.app_name}
                tagline={draft.tagline}
                footer={draft.footer_text}
                logo={brandingImageUrl("logo", settings?.logo_version ?? null)}
              />
            </div>
            <SettingsFold
              tour="deployment-console-expand"
              title={tf("deploymentConsoleTitle")}
              summary={tf("deploymentConsoleSummary", { count: switchedOff })}
            >
              <SectionCard
                framed
                title={experience("presentation.deploymentTitle")}
                description={experience("presentation.deploymentHint")}
                action={
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={save.isPending || isLoading}
                    data-tour="deployment-console-navigation"
                    onClick={() =>
                      set("console_availability", {
                        ...draft.console_availability,
                        navigation: null,
                      })
                    }
                  >
                    {experience("presentation.resetNavigation")}
                  </Button>
                }
              >
                <SettingsRow>
                  <ConsoleNavigationSelection
                    value={draft.console_availability?.navigation}
                    allowed={CONFIGURABLE_NAVIGATION_KEYS}
                    disabled={save.isPending || isLoading}
                    onChange={(navigation) =>
                      set("console_availability", { ...draft.console_availability, navigation })
                    }
                  />
                </SettingsRow>
                <SettingsRow>
                  <ConsoleNoticeControls
                    mode="availability"
                    value={draft.console_availability ?? undefined}
                    disabled={save.isPending || isLoading}
                    onChange={(changes) =>
                      set("console_availability", { ...draft.console_availability, ...changes })
                    }
                  />
                </SettingsRow>
              </SectionCard>
              <SectionCard
                framed
                title={experience("title")}
                description={experience("deploymentHint")}
              >
                <ChatHomeControls
                  mode="availability"
                  value={{ ...settings?.chat_home_available, ...edits.chat_home_available }}
                  disabled={save.isPending || isLoading}
                  onChange={(field, value) =>
                    set("chat_home_available", { ...edits.chat_home_available, [field]: value })
                  }
                />
                {/* One switch each: rows of the chat-home card, not cards of their own. */}
                <SettingsRow
                  className="mt-4"
                  tour="deployment-chat-costs"
                  htmlFor="deployment-chat-costs"
                  label={experience("costs.available")}
                  description={experience("costs.deploymentHint")}
                  control={
                    <Switch
                      id="deployment-chat-costs"
                      checked={draft.chat_costs_available !== false}
                      disabled={save.isPending || isLoading}
                      onCheckedChange={(value) => set("chat_costs_available", value)}
                    />
                  }
                />
                <SettingsRow
                  htmlFor="deployment-reminders"
                  label={experience("remindersEnabled")}
                  description={experience("remindersDeploymentHint")}
                  control={
                    <Switch
                      id="deployment-reminders"
                      checked={draft.onboarding_reminders_available !== false}
                      disabled={save.isPending || isLoading}
                      onCheckedChange={(value) => set("onboarding_reminders_available", value)}
                    />
                  }
                />
              </SectionCard>
            </SettingsFold>
          </>
        }
        access={
          <>
            <SectionCard
              framed
              title={t("passwordSignInTitle")}
              description={t("passwordSignInHint")}
            >
              <SettingsRow
                tour="deployment-password-sign-in"
                htmlFor="password-sign-in"
                label={t("passwordSignInEnabled")}
                control={
                  <Switch
                    id="password-sign-in"
                    checked={draft.password_sign_in_enabled ?? true}
                    onCheckedChange={(checked) => set("password_sign_in_enabled", checked)}
                    disabled={
                      save.isPending ||
                      ((draft.password_sign_in_enabled ?? true) && signInProviders.length === 0)
                    }
                  />
                }
              >
                {settings?.password_sign_in_forced && (
                  <p className="text-warning-ink text-sm" role="status">
                    {t("passwordSignInForced")}
                  </p>
                )}
              </SettingsRow>
            </SectionCard>
            <SectionCard framed title={mfa("title")} description={mfa("deploymentPolicyHint")}>
              <SettingsRow
                htmlFor="deployment-require-mfa"
                label={mfa("requireMfa")}
                control={
                  <Switch
                    id="deployment-require-mfa"
                    checked={draft.require_mfa === true}
                    disabled={save.isPending || !verified}
                    onCheckedChange={(checked) => set("require_mfa", checked)}
                  />
                }
              >
                {!verified && (
                  <p className="text-muted-foreground text-sm">{mfa("policyEditorHint")}</p>
                )}
              </SettingsRow>
            </SectionCard>
            <SectionCard
              framed
              title={t("accessSignup")}
              description={t("accessSignupHint")}
              contentClassName={ROWS}
            >
              <FormField
                layout="row"
                label={t("accessMode")}
                htmlFor="signup-mode"
                description={t(`accessMode_${draft.signup_mode ?? "open"}`)}
              >
                <Select
                  value={draft.signup_mode ?? "open"}
                  onValueChange={(value) => set("signup_mode", value as SignupMode)}
                  disabled={save.isPending}
                >
                  <SelectTrigger id="signup-mode">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {SIGNUP_MODES.map((mode) => (
                      <SelectItem key={mode} value={mode}>
                        {t(`accessModeLabel_${mode}`)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </FormField>
              <FormField
                layout="row"
                label={t("accessDomains")}
                htmlFor="allowed-domains"
                description={t("accessDomainsHint")}
              >
                <DomainListField
                  domains={draft.allowed_email_domains ?? []}
                  onChange={(next) => set("allowed_email_domains", next)}
                  disabled={save.isPending}
                />
              </FormField>
              <EmailConfirmationSetting
                checked={draft.email_confirmation_required ?? false}
                disabled={save.isPending}
                onChange={(required) => set("email_confirmation_required", required)}
                refusal={confirmationRefusal}
              />
            </SectionCard>

            <SectionCard framed title={t("newAccountsTitle")} description={t("newAccountsHint")}>
              <SettingsRow
                htmlFor="personal-organizations"
                label={t("personalOrganizations")}
                description={t("personalOrganizationsHint")}
                descriptionId="personal-organizations-hint"
                control={
                  <Switch
                    id="personal-organizations"
                    checked={draft.personal_organizations ?? true}
                    onCheckedChange={(checked) => set("personal_organizations", checked)}
                    disabled={save.isPending}
                    aria-describedby="personal-organizations-hint"
                  />
                }
              />
              <SettingsRow>
                <div className={ROWS}>
                  <FormField
                    layout="row"
                    label={t("defaultOrganization")}
                    htmlFor="default-organization"
                    description={t("defaultOrganizationHint")}
                  >
                    <Select
                      value={draft.default_organization_id ?? NO_DEFAULT}
                      onValueChange={(value) =>
                        set("default_organization_id", value === NO_DEFAULT ? null : value)
                      }
                      disabled={save.isPending}
                    >
                      <SelectTrigger id="default-organization">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value={NO_DEFAULT}>{t("defaultOrganizationNone")}</SelectItem>
                        {teams.map((org) => (
                          <SelectItem key={org.id} value={org.id}>
                            {org.name}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </FormField>
                  {draft.default_organization_id && (
                    <FormField
                      layout="row"
                      label={t("defaultOrganizationRole")}
                      htmlFor="default-organization-role"
                      description={t("defaultOrganizationRoleHint")}
                    >
                      <Select
                        value={defaultRole}
                        onValueChange={(value) =>
                          set("default_organization_role", value as DefaultOrganizationRole)
                        }
                        disabled={save.isPending}
                      >
                        <SelectTrigger id="default-organization-role" className="capitalize">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {defaultRole === "custom" && (
                            <SelectItem value="custom" disabled>
                              {t("defaultOrganizationCustomRole")}
                            </SelectItem>
                          )}
                          {DEFAULT_ORGANIZATION_ROLES.map((role) => (
                            <SelectItem key={role} value={role} className="capitalize">
                              {role}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </FormField>
                  )}
                </div>
              </SettingsRow>
            </SectionCard>

            {/* Beside sign-up rather than under branding: a ceiling is about who may
          use this deployment and how much of it, which is the question the card
          above answers for the door. */}
            <SectionCard framed title={t("limitsTitle")} description={t("limitsHint")}>
              <div className={ROWS}>
                <FormField
                  layout="row"
                  label={t("limitsOrganizations")}
                  htmlFor="max-organizations"
                  description={t("limitsOrganizationsHint")}
                >
                  <Input
                    id="max-organizations"
                    placeholder={t("limitsUnlimited")}
                    {...ceiling("max_organizations_per_user")}
                  />
                </FormField>
                <FormField
                  layout="row"
                  label={t("limitsAgents")}
                  htmlFor="max-agents"
                  description={t("limitsAgentsHint")}
                >
                  <Input
                    id="max-agents"
                    placeholder={t("limitsUnlimited")}
                    {...ceiling("max_agents_per_organization")}
                  />
                </FormField>
              </div>
            </SectionCard>

            <SectionCard framed title={t("adminAccessTitle")} description={t("adminAccessHint")}>
              <SettingsRow
                htmlFor="notify-impersonated-users"
                label={t("impersonationNoticeToggle")}
                description={t("impersonationNoticeToggleHint")}
                descriptionId="notify-impersonated-users-hint"
                control={
                  <Switch
                    id="notify-impersonated-users"
                    checked={draft.notify_impersonated_users ?? false}
                    onCheckedChange={(checked) => set("notify_impersonated_users", checked)}
                    disabled={save.isPending}
                    aria-describedby="notify-impersonated-users-hint"
                  />
                }
              />
            </SectionCard>
          </>
        }
        notices={
          <>
            <SectionCard
              framed
              title={t("noticeAnnouncement")}
              description={t("noticeAnnouncementHint")}
              contentClassName={ROWS}
            >
              <Textarea
                id="announcement"
                rows={2}
                maxLength={500}
                // The card's title is the field's name; a second "Announcement" above
                // the box would only repeat it.
                aria-label={t("noticeAnnouncement")}
                {...text("announcement")}
              />
              {timingField("announcement_expires_at")}
              <FormField layout="row" label={t("noticeLevel")} htmlFor="announcement-level">
                <Select
                  value={draft.announcement_level ?? "info"}
                  onValueChange={(value) => set("announcement_level", value as NoticeLevel)}
                  disabled={save.isPending}
                >
                  <SelectTrigger id="announcement-level">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {NOTICE_LEVELS.map((level) => (
                      <SelectItem key={level} value={level}>
                        {t(`noticeLevelLabel_${level}`)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </FormField>
            </SectionCard>
            <SectionCard
              framed
              title={t("maintenanceToggle")}
              description={t("maintenanceToggleHint")}
              contentClassName={ROWS}
              action={
                <Switch
                  checked={draft.maintenance_mode ?? false}
                  onCheckedChange={(checked) => set("maintenance_mode", checked)}
                  disabled={save.isPending}
                  aria-label={t("maintenanceToggle")}
                />
              }
            >
              <FormField
                label={t("maintenanceMessage")}
                htmlFor="maintenance-message"
                description={t("maintenanceMessageHint")}
              >
                <Textarea
                  id="maintenance-message"
                  rows={2}
                  maxLength={500}
                  {...text("maintenance_message")}
                />
              </FormField>
              {timingField("maintenance_planned_end_at")}
            </SectionCard>
          </>
        }
        services={
          <>
            <CurrencySettingsEditor
              value={draft.currency_settings ?? null}
              effective={
                settings?.environment_currency_settings ??
                settings?.effective_currency_settings ?? {
                  default_currency: "USD",
                  rates: { USD: "1" },
                }
              }
              disabled={save.isPending}
              onChange={(value) => set("currency_settings", value)}
            />
            <DictationAudioCard
              checked={draft.dictation_compressed_audio ?? false}
              disabled={save.isPending}
              onChange={(accept) => set("dictation_compressed_audio", accept)}
            />

            <ApnsKeyCard />
          </>
        }
        operations={
          <>
            <DeploymentUpdatesCard />
            <DiagnosticsCard />
          </>
        }
      />
    </LoadingForm>
  );
}

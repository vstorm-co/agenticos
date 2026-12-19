"use client";

import { useId, useState, useEffect } from "react";
import { ShieldCheck } from "lucide-react";
import { effectiveDefaultRole } from "@/lib/default-organization-role";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { rememberStartQuestion } from "./start-position";
import {
  useDeploymentSettings,
  type DeploymentSettingsPatch,
} from "@/hooks/use-deployment-settings";
import type { Organization } from "@/types";
import { Label, Switch } from "@/components/ui";
import { useAuthStore } from "@/stores/auth-store";
import { StartAccountMfa } from "./start-account-mfa";
import { StartSkeleton } from "./start-skeleton";
import { StartQuestion, StartStepFailed, StartStepPending } from "./start-question";
import {
  DeploymentAccess,
  DeploymentDestination,
  DeploymentAnnouncement,
  DeploymentExtras,
} from "./start-deployment-answers";

const QUESTIONS = ["access", "destination", "announcement", "extras"] as const;

/** First-run decisions only. Operational credentials stay in the administrator's panel. */
export function StartDeployment({
  org,
  onContinue,
  onBack,
  active = true,
}: {
  org?: Organization;
  onContinue: () => void;
  /** Back to the wizard's previous step, from this step's first question. */
  onBack?: () => void;
  active?: boolean;
}) {
  const t = useTranslations("start.guided");
  const mfa = useTranslations("auth.mfa");
  const verified = useAuthStore((state) => state.user?.mfa_verified === true);
  const policyId = useId();
  const { settings, isLoading, error, refetch, save } = useDeploymentSettings();
  const router = useRouter();
  const search = useSearchParams();
  const questions: readonly (typeof QUESTIONS)[number][] = org
    ? QUESTIONS
    : QUESTIONS.filter((question) => question !== "destination");
  const requested =
    search.get("workspace") === (org?.id ?? null) && search.get("start-step") === "admin.deployment"
      ? questions.find((item) => item === search.get("question"))
      : undefined;
  const [question, setQuestion] = useState<(typeof QUESTIONS)[number]>(requested ?? "access");
  const index = questions.indexOf(question);
  useEffect(() => {
    if (active) rememberStartQuestion("admin.deployment", org?.id ?? null, question);
  }, [active, question, org?.id]);
  const [edits, setEdits] = useState<DeploymentSettingsPatch>({});
  const [failed, setFailed] = useState(false);
  if (isLoading)
    return (
      <StartStepPending onBack={onBack}>
        <StartSkeleton view="deployment" question={question} fullPage={false} />
      </StartStepPending>
    );
  if (error || !settings) return <StartStepFailed onRetry={() => void refetch()} onBack={onBack} />;
  const changes = edits;
  const draft = { ...settings, ...changes };
  const set = (patch: DeploymentSettingsPatch) => {
    setFailed(false);
    setEdits((previous) => ({ ...previous, ...patch }));
  };
  const next = () => {
    setEdits({});
    setFailed(false);
    const following = questions[index + 1];
    if (following) setQuestion(following);
    else onContinue();
  };
  const submit = async () => {
    if (!Object.keys(changes).length) {
      next();
      return;
    }
    try {
      await save.mutateAsync(changes);
    } catch {
      setFailed(true);
      return;
    }
    router.refresh();
    next();
  };
  return (
    <StartQuestion
      stage="deployment"
      index={index}
      title={t(`${question}Title`)}
      message={t(`${question}Guide`)}
      pending={save.isPending}
      onBack={
        index > 0
          ? () => {
              setEdits({});
              setFailed(false);
              const previous = questions[index - 1];
              if (previous) setQuestion(previous);
            }
          : onBack
      }
      onContinue={() => void submit()}
      onSkip={index < questions.length - 1 ? next : undefined}
    >
      {question === "access" && (
        <>
          <DeploymentAccess
            value={draft.signup_mode}
            pending={save.isPending}
            onChange={(mode) => set({ signup_mode: mode })}
          />
          <div className="bg-card my-4 overflow-hidden rounded-xl border">
            <div className="flex items-start gap-3 p-4 sm:p-5">
              <span className="bg-muted text-foreground/80 grid size-9 shrink-0 place-items-center rounded-lg">
                <ShieldCheck className="size-[18px]" strokeWidth={1.75} aria-hidden />
              </span>
              <div className="min-w-0 flex-1 space-y-1">
                <Label htmlFor={policyId} className="font-semibold">
                  {mfa("requireMfa")}
                </Label>
                <p id={`${policyId}-hint`} className="text-muted-foreground text-xs leading-5">
                  {mfa("deploymentPolicyHint")}
                </p>
              </div>
              <Switch
                id={policyId}
                aria-describedby={`${policyId}-hint`}
                checked={draft.require_mfa === true}
                disabled={save.isPending || !verified}
                onCheckedChange={(checked) => set({ require_mfa: checked })}
              />
            </div>
            {active && !verified && (
              <div className="border-t p-4 sm:p-5">
                <StartAccountMfa forPolicy />
              </div>
            )}
          </div>
        </>
      )}
      {question === "destination" && org && (
        <DeploymentDestination
          org={org}
          defaultOrg={draft.default_organization_id}
          role={effectiveDefaultRole(
            settings.default_organization_id,
            org.id,
            draft.default_organization_role,
          )}
          personal={draft.personal_organizations}
          pending={save.isPending}
          onChange={set}
        />
      )}
      {question === "announcement" && (
        <DeploymentAnnouncement
          value={draft.announcement}
          level={draft.announcement_level}
          pending={save.isPending}
          onChange={set}
        />
      )}
      {question === "extras" && (
        <DeploymentExtras maintenance={settings.maintenance_mode} orgId={org?.id} />
      )}
      {failed && (
        <p role="alert" className="text-destructive-ink mt-4 text-sm">
          {t("saveFailed")}
        </p>
      )}
    </StartQuestion>
  );
}

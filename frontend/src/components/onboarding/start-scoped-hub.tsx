"use client";

import { useState, type ReactNode } from "react";
import { useSearchParams } from "next/navigation";
import { useStart } from "@/hooks/use-start";
import { useChanged } from "@/hooks/use-changed";
import { useOrganizations, useOrganizationList } from "@/hooks/use-organizations";
import { useAuthStore, useOrgStore } from "@/stores";
import { START_SCOPES, type Onboarding, type StartScope } from "@/lib/onboarding-api";
import {
  availableStartScopes,
  canReviewStartScope,
  scopeForStartStep,
} from "@/lib/onboarding/scopes";
import { setUrlParam } from "@/lib/utils";
import { usePermissions } from "@/hooks/use-permissions";
import { Perm } from "@/types/permissions";
import { quickStepFrom } from "@/lib/onboarding/quick-start";
import { StartQuickSetup } from "./start-quick-setup";
import { StartQuickReview } from "./start-quick-summary";
import { StartScopeProvider } from "./start-scope-context";
import { StartSharedJourney } from "./start-shared-journey";
import { StartMember } from "./start-member";
import { StartSkeleton } from "./start-skeleton";

/** Selection reviews earlier stages; server state determines which stage is still required. */
export function StartScopedHub({ data, children }: { data: Onboarding; children?: ReactNode }) {
  const state = useStart();
  const { activeOrg, switchOrg } = useOrganizations();
  const organizations = useOrganizationList();
  const userId = useAuthStore((store) => store.user?.id);
  const search = useSearchParams();
  const scopes = availableStartScopes(data);
  const requested =
    START_SCOPES.find((scope) => scope === search.get("start-scope")) ??
    scopeForStartStep(search.get("start-step"));
  const required = data.active_scope ?? scopes.find((scope) => !scope.completed)?.scope ?? null;
  const [review, setReview] = useState<StartScope | null>(() =>
    requested && canReviewStartScope(scopes, requested) ? requested : required,
  );
  const appAdmin = useAuthStore((store) => store.user?.is_app_admin === true);
  const { can } = usePermissions();
  // Whoever sets up the deployment or an organization has the conversation,
  // in chapters by role, not the three stages. Sticky once chosen: its last
  // step records every stage finished and must stay on screen while the
  // person picks a task. An explicit `start-scope` (the Finish setup list's
  // links) opens the full stage instead, and `change` is the finished
  // setup's summary changing one answer.
  const [quick] = useState(
    () =>
      (appAdmin || can(Perm.orgSettings)) &&
      !search.has("start-scope") &&
      !search.has("change") &&
      (quickStepFrom(search.get("start-step")) !== null ||
        required === "deployment" ||
        required === "organization"),
  );
  const changed = useChanged(`${userId}:${data.organization_id}`);
  if (changed) setReview(required);
  if (review && !canReviewStartScope(scopes, review)) setReview(required);
  const current = review && canReviewStartScope(scopes, review) ? review : required;
  const reviewingComplete =
    current !== null &&
    current !== "personal" &&
    current !== required &&
    scopes.some((scope) => scope.scope === current && scope.completed);
  const owns = () =>
    useAuthStore.getState().user?.id === userId &&
    useOrgStore.getState().activeOrgId === data.organization_id;
  function select(scope: StartScope) {
    if (!canReviewStartScope(scopes, scope)) return;
    setReview(scope);
    setUrlParam("start-scope", scope);
    setUrlParam("start-step", null);
    setUrlParam("question", null);
  }
  function complete() {
    if (!current) return;
    state.saveScope.mutate(
      { scope: current, data: { completed: true } },
      {
        onSuccess: (saved) => {
          if (!owns()) return;
          setReview(saved.data.active_scope ?? null);
          setUrlParam("start-scope", saved.data.active_scope ?? null);
          setUrlParam("start-step", null);
          setUrlParam("question", null);
        },
      },
    );
  }
  if (!userId || activeOrg?.id !== data.organization_id)
    return (
      <StartSkeleton view={quick ? "quick" : current === "personal" ? "member" : "workspace"} />
    );
  return (
    <StartScopeProvider
      value={{
        scopes,
        current: current ?? scopes.at(-1)?.scope ?? "personal",
        select,
        pending: state.saveScope.isPending || state.save.isPending,
        failed: state.saveScope.isError || state.save.isError,
        continueReview: reviewingComplete
          ? () => {
              setReview(required);
              setUrlParam("start-scope", required);
              setUrlParam("start-step", null);
              setUrlParam("question", null);
            }
          : undefined,
      }}
    >
      {/* A conversation fills the screen, so it places the slot itself. */}
      {!quick && current !== null && current !== "personal" && children}
      {quick ? (
        <StartQuickSetup data={data} notice={children} />
      ) : current === null ? (
        <StartQuickReview data={data} notice={children} />
      ) : current !== "personal" ? (
        <StartSharedJourney
          key={`${userId}:${data.organization_id}:${current}`}
          scope={current}
          org={activeOrg ?? undefined}
          organizations={organizations.data ?? []}
          currentStep={scopes.find((scope) => scope.scope === current)?.current_step ?? null}
          onSelect={switchOrg}
          onComplete={complete}
          pending={state.saveScope.isPending}
        />
      ) : (
        <StartMember key={`${userId}:${data.organization_id}`} data={data} notice={children} />
      )}
    </StartScopeProvider>
  );
}

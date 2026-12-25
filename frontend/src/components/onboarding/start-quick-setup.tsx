"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  HardDrive,
  KeyRound,
  UserRound,
  type LucideIcon,
} from "lucide-react";
import { useBranding } from "@/components/branding/branding-provider";
import { McpServerList } from "@/components/mcp/mcp-server-list";
import { Button } from "@/components/ui";
import { useConsoleExperience } from "@/hooks/use-console-experience";
import { useLocalAgents } from "@/hooks/use-desktop";
import { useModelProfiles } from "@/hooks/use-model-providers";
import { useOrgMcpConnections } from "@/hooks/use-org-mcp-connections";
import { useOrganizations } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { getLocaleFlag, getLocaleLabel } from "@/i18n";
import { locales } from "@/lib/locales";
import { usableForAgents } from "@/lib/model-profiles";
import {
  checkCompanyName,
  COMPANY_MAX,
  QUICK_ROLES,
  quickChapterOf,
  quickStepsFor,
  roleFromNavigation,
  type QuickStep,
} from "@/lib/onboarding/quick-start";
import { setUrlParam } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import { Perm } from "@/types/permissions";
import type { Organization } from "@/types";
import {
  AfterWriting,
  AgentTurn,
  Answers,
  Choices,
  ConversationFrame,
  PersonTurn,
  Replies,
  useConversation,
  type Sent,
} from "./start-quick-chat";
import { LanguageStep, RoleStep, TypedAnswer } from "./start-quick-steps";
import { HoursStep, NameStep, ProfileTextStep, useAboutAnswer } from "./start-about-you";
import { StartModels } from "./start-models";
import { StartSubscriptions } from "./start-subscriptions";
import { SubscriptionModelForm } from "@/components/agents/subscription-model-form";
import { useSavedChatControls } from "@/hooks/use-saved-chat-controls";
import { useSubscriptionAccounts } from "@/hooks/use-subscription-accounts";
import {
  SUBSCRIPTION_PROVIDERS,
  subscriptionBelongsTo,
  type SubscriptionProvider,
} from "@/lib/subscription-accounts-api";
import { StartTypedMessage } from "./start-typed-message";
import {
  AccessStep,
  LandingStep,
  MfaStep,
  TeamStep,
  UsageStep,
  landingOf,
  useDeploymentAnswers,
} from "./start-quick-admin-steps";
import { useInvitations } from "@/hooks/use-invitations";
import styles from "./start-quick-setup.module.css";

type AiWay = "subscription" | "key" | "local";
const AI_WAYS: { id: AiWay; icon: LucideIcon }[] = [
  { id: "subscription", icon: UserRound },
  { id: "key", icon: KeyRound },
  { id: "local", icon: HardDrive },
];
/** How long a connected model's success shows before the conversation moves on. */
const CONNECTED_PAUSE_MS = 700;

/**
 * One answer of a finished setup, changed on its own from the summary: the
 * question as the agent asked it, what answers it, and back to the summary once
 * it is saved. Whom the deployment is for has a second question when the answer
 * is a company, which needs a name.
 */
export function StartQuickChange({
  step: first,
  notice,
  onDone,
}: {
  step: QuickStep;
  notice?: ReactNode;
  onDone: () => void;
}) {
  const t = useTranslations("start.quick");
  const { appName } = useBranding();
  const { activeOrg } = useOrganizations();
  const company = activeOrg?.is_personal === false ? activeOrg : undefined;
  const [step, setStep] = useState(first);
  const conversation = useConversation(false);
  return (
    <ConversationFrame
      title={t("title", { app: appName })}
      progress={
        <ChangeProgress
          label={`${t(`chapters.${quickChapterOf(step)}`)} · ${t(`steps.${step}`)}`}
          onBack={onDone}
        />
      }
      conversation={conversation}
      notice={notice}
      history={null}
    >
      <AgentTurn key={step}>
        <p className={styles.question}>
          <StartTypedMessage message={t(`chat.${step}`)} />
        </p>
        <AfterWriting>
          <p className={styles.hint}>{t(`${step}.hint`)}</p>
        </AfterWriting>
      </AgentTurn>
      {step === "usage" && (
        <UsageStep
          chosen={company ? "company" : "personal"}
          onChoose={(choice) => {
            if (choice === "personal") return onDone();
            setStep("company");
            conversation.next();
          }}
        />
      )}
      {step === "company" && (
        <CompanyStep rename={company} onSent={conversation.sent} onDone={onDone} />
      )}
      {step === "access" && <AccessStep onDone={onDone} />}
      {step === "mfa" && <MfaStep onDone={onDone} />}
      {step === "landing" && <LandingStep onDone={onDone} />}
      {step === "ai" && <AiStep onSent={conversation.sent} onDone={onDone} />}
      {step === "tools" && <ToolsStep onDone={onDone} />}
      {step === "team" && <TeamStep onDone={onDone} />}
      {step === "language" && (
        <LanguageStep
          onLeave={(answer) => {
            conversation.leave(answer);
            // The page reloads in the new language, on the summary.
            setUrlParam("start-step", null);
            setUrlParam("change", null);
          }}
          onDone={onDone}
        />
      )}
      {step === "name" && <NameStep onSent={conversation.sent} onDone={onDone} />}
      {(step === "job" || step === "work") && (
        <ProfileTextStep field={step} onSent={conversation.sent} onDone={onDone} />
      )}
      {step === "hours" && <HoursStep onDone={onDone} />}
      {step === "role" && <RoleStep roles={QUICK_ROLES} onDone={onDone} />}
    </ConversationFrame>
  );
}

/** The answers this person may change, by what they run and whom the deployment is for. */
export function useQuickSteps(personal: boolean): QuickStep[] {
  const appAdmin = useAuthStore((store) => store.user?.is_app_admin === true);
  const { can } = usePermissions();
  return quickStepsFor({
    deployment: appAdmin,
    organization: appAdmin || can(Perm.orgSettings),
    invite: can(Perm.membersManage),
    personal,
  });
}

/**
 * The bar's place while one question is changed: its name, without the steps
 * around it, and the way back to the summary that leaves the answer as it was.
 */
export function ChangeProgress({ label, onBack }: { label: string; onBack?: () => void }) {
  const t = useTranslations("start.quick.summary");
  return (
    <div className={styles.progress}>
      <span className={styles.progressLabel}>{label}</span>
      {onBack && (
        <button type="button" className={styles.changeBack} onClick={onBack}>
          <ArrowLeft className="size-3.5" aria-hidden />
          {t("back")}
        </button>
      )}
    </div>
  );
}

/**
 * What a finished question is shown back as, read from where the answer was
 * saved: `null` when it was skipped, `undefined` while that is still loading.
 */
export function useAnswer(step: QuickStep): string | null | undefined {
  const t = useTranslations("start.quick");
  const current = useLocale();
  const { activeOrg } = useOrganizations();
  const experience = useConsoleExperience();
  const { profiles, loaded } = useModelProfiles({ enabled: step === "ai" });
  const { can } = usePermissions();
  const manages = can(Perm.mcpManage);
  const tools = useOrgMcpConnections({ enabled: step === "tools" && manages });
  const deployment = useDeploymentAnswers(
    step === "access" || step === "mfa" || step === "landing",
  );
  const { invitations, isLoading: invitationsLoading } = useInvitations(
    step === "team" ? (activeOrg?.id ?? "") : "",
  );
  const about = useAboutAnswer(
    step === "name" || step === "job" || step === "work" || step === "hours" ? step : "name",
  );
  if (step === "name" || step === "job" || step === "work" || step === "hours") return about;
  if (step === "usage")
    return activeOrg ? t(activeOrg.is_personal ? "usage.personal" : "usage.company") : undefined;
  if (step === "company") return activeOrg && !activeOrg.is_personal ? activeOrg.name : null;
  if (step === "access" || step === "mfa" || step === "landing") {
    const settings = deployment.settings;
    if (!settings) return undefined;
    if (step === "access") return t(`access.${settings.signup_mode}`);
    if (step === "mfa") return t(settings.require_mfa ? "mfa.require" : "mfa.optional");
    const company = activeOrg && !activeOrg.is_personal ? activeOrg : undefined;
    const landing = landingOf(settings, company?.id);
    return t(`landing.${landing}`, { company: company?.name ?? "" });
  }
  if (step === "team") {
    if (invitationsLoading) return undefined;
    const invited = invitations.filter(
      (invitation) => invitation.status === "pending" && invitation.email !== null,
    ).length;
    return invited > 0 ? t("team.invited", { count: invited }) : null;
  }
  if (step === "language") {
    const locale = locales.find((item) => item === current) ?? "en";
    return `${getLocaleFlag(locale)} ${getLocaleLabel(locale)}`;
  }
  if (step === "role") {
    const presentation = experience.data?.presentation;
    if (!presentation) return undefined;
    const role = roleFromNavigation(
      presentation.preferences.navigation,
      presentation.organization_navigation,
    );
    return t(`role.${role}`);
  }
  if (step === "ai") {
    if (!loaded) return undefined;
    return profiles.find(usableForAgents)?.label ?? null;
  }
  if (step === "tools") {
    if (!manages) return null;
    if (tools.isLoading) return undefined;
    const names = tools.connections.map((connection) => connection.name);
    return names.length > 0 ? names.join(", ") : null;
  }
  return null;
}

/**
 * The company name, typed into the chat's own composer and checked by the
 * agent before it is sent. A personal organization cannot hold a team, so the
 * company gets its own; changed from the summary, the company is renamed.
 */
function CompanyStep({
  rename,
  onSent,
  onDone,
}: {
  rename?: Organization;
  onSent: Sent;
  onDone: () => void;
}) {
  const t = useTranslations("start.quick.company");
  const { createOrg, switchOrg, patchOrg } = useOrganizations();
  return (
    <TypedAnswer
      copy={{
        label: t("label"),
        placeholder: t("placeholder"),
        send: t("send"),
        enter: t("enter"),
        count: (count) => t("count", { count, max: COMPANY_MAX }),
        refused: (reason) => t("problems.server", { reason }),
      }}
      autoComplete="organization"
      max={COMPANY_MAX}
      check={(text) => {
        const check = checkCompanyName(text);
        return check.ok
          ? { ok: true, value: check.name }
          : {
              ok: false,
              reply: t(`problems.${check.problem}`, { count: check.length, max: COMPANY_MAX }),
            };
      }}
      save={async (name) => {
        if (rename) {
          if ((await patchOrg(rename.id, { name })) === null) throw new Error(t("renameFailed"));
          return;
        }
        const org = await createOrg({ name }, { announce: false });
        // The company's own summary loads after the switch.
        setUrlParam("start-step", null);
        setUrlParam("change", null);
        switchOrg(org.id);
      }}
      onSent={onSent}
      onDone={onDone}
    />
  );
}

/**
 * The three ways to a model the chat offers. Choosing one is the person's
 * answer and the agent replies with what it needs, set into the thread; a
 * model connected there moves the conversation on by itself. Skipping is
 * allowed and the last question says what it costs.
 */
function AiStep({ onSent, onDone }: { onSent: Sent; onDone: () => void }) {
  const t = useTranslations("start.quick.ai");
  const { profiles, loaded } = useModelProfiles();
  const [way, setWay] = useState<AiWay | null>(null);
  const [before, setBefore] = useState<number | null>(null);
  if (loaded && before === null) setBefore(profiles.length);
  const connected = before !== null && profiles.length > before;
  const existing = loaded ? profiles.find(usableForAgents) : undefined;
  const finish = useRef(onDone);
  useEffect(() => {
    finish.current = onDone;
  });
  useEffect(() => {
    if (!connected) return;
    const timer = window.setTimeout(() => finish.current(), CONNECTED_PAUSE_MS);
    return () => window.clearTimeout(timer);
  }, [connected]);
  const choose = (next: AiWay | null) => {
    setWay(next);
    onSent();
  };
  return (
    <>
      {way !== null && (
        <>
          <PersonTurn answer={t(way)} />
          <AgentTurn>
            <p>{t(`intro.${way}`)}</p>
            <div className={styles.card}>
              {way === "subscription" && (
                <>
                  <LocalPlans />
                  <StartSubscriptions />
                  <SubscriptionModel />
                </>
              )}
              {way === "key" && <StartModels kind="hosted" scopeNote={false} />}
              {way === "local" && <StartModels kind="local" scopeNote={false} />}
            </div>
            {connected && (
              <p className={styles.success} role="status">
                <Check className="size-4" aria-hidden />
                {t("connected", { count: profiles.length })}
              </p>
            )}
          </AgentTurn>
        </>
      )}
      <Answers>
        {way === null && (
          <Choices
            label={t("label")}
            options={AI_WAYS.map(({ id, icon }) => ({
              id,
              title: t(id),
              hint: t(`${id}Hint`),
              icon,
            }))}
            onChoose={choose}
          />
        )}
        <Replies>
          {way !== null && (
            <Button type="button" variant="ghost" size="sm" onClick={() => choose(null)}>
              {t("another")}
            </Button>
          )}
          {existing ? (
            <Button type="button" size="sm" onClick={onDone}>
              {t("continueWith", { model: existing.label })}
              <ArrowRight className="size-4" aria-hidden />
            </Button>
          ) : (
            <Button type="button" variant="ghost" size="sm" onClick={onDone}>
              {t("skip")}
            </Button>
          )}
        </Replies>
      </Answers>
    </>
  );
}

/**
 * In the desktop app, the coding agents already signed in on this computer:
 * somebody signed in to Claude Code or Codex has the plan this question asks
 * about, and signing in with the same account gives their agents that plan.
 * Asked only once "My subscription" is chosen - the probe reads the system
 * keychain, which may ask the person first - and silent outside the desktop
 * app, where the query never runs.
 */
function LocalPlans() {
  const t = useTranslations("start.quick.ai");
  const locale = useLocale();
  const signedIn = (useLocalAgents().state.data ?? []).filter((agent) => agent.signed_in === true);
  if (signedIn.length === 0) return null;
  const names = new Intl.ListFormat(locale, { type: "conjunction" }).format(
    signedIn.map((agent) => agent.name),
  );
  return (
    <p data-local-plans className="text-muted-foreground mb-4 text-sm">
      {t("localPlans", { names, count: signedIn.length })}
    </p>
  );
}

/**
 * A signed-in subscription is an account, not yet a model: the chat runs on a
 * profile made from one of its models. Offered once an account is connected,
 * like the chat's model picker does, and kept as this person's chat model so
 * the first task runs on it.
 */
function SubscriptionModel() {
  const t = useTranslations("start.quick.ai");
  const names = useTranslations("subscriptionAccounts.providers");
  const accounts = useSubscriptionAccounts().accounts.data?.items ?? [];
  const saved = useSavedChatControls();
  const connected = SUBSCRIPTION_PROVIDERS.filter((candidate) =>
    accounts.some(
      (account) =>
        subscriptionBelongsTo(account, candidate) && !account.disabled && !account.unavailable,
    ),
  );
  const [picked, setPicked] = useState<SubscriptionProvider | null>(null);
  // Every connected service is offered: the one just signed into is not
  // necessarily the first in the catalog's order.
  const provider = picked !== null && connected.includes(picked) ? picked : connected.at(0);
  if (provider === undefined) return null;
  return (
    <div className="space-y-3 border-t pt-4">
      <p className="text-sm font-medium">{t("pickModel")}</p>
      {connected.length > 1 && (
        <div className="flex flex-wrap gap-2" role="group" aria-label={t("pickModel")}>
          {connected.map((candidate) => (
            <Button
              key={candidate}
              type="button"
              size="sm"
              variant={candidate === provider ? "secondary" : "ghost"}
              aria-pressed={candidate === provider}
              onClick={() => setPicked(candidate)}
            >
              {names(candidate)}
            </Button>
          ))}
        </div>
      )}
      <SubscriptionModelForm
        key={provider}
        provider={provider}
        onCreated={(profile) => saved.update({ modelProfileId: profile.id })}
      />
    </div>
  );
}

/**
 * Tools the agents may reach, from the catalog the MCP page shows, set into
 * the thread. Each connection keeps its own dialog for accounts, OAuth and
 * scope; this question only offers them, and is skipped as easily.
 */
function ToolsStep({ onDone }: { onDone: () => void }) {
  const t = useTranslations("start.quick.tools");
  const { can } = usePermissions();
  const manages = can(Perm.mcpManage);
  const { connections } = useOrgMcpConnections({ enabled: manages });
  return (
    <>
      <AgentTurn continues>
        <div className={styles.card} data-start-catalog>
          <McpServerList
            presentation="onboarding"
            canManageOrganization={manages}
            persistSelection={false}
          />
        </div>
      </AgentTurn>
      <Answers>
        <Replies>
          <span className={styles.repliesNote}>{t("later")}</span>
          {connections.length > 0 ? (
            <Button type="button" size="sm" onClick={onDone}>
              {t("continue", { count: connections.length })}
              <ArrowRight className="size-4" aria-hidden />
            </Button>
          ) : (
            <Button type="button" variant="ghost" size="sm" onClick={onDone}>
              {t("skip")}
            </Button>
          )}
        </Replies>
      </Answers>
    </>
  );
}

"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import {
  ArrowRight,
  Check,
  HardDrive,
  KeyRound,
  ShieldCheck,
  UserRound,
  type LucideIcon,
} from "lucide-react";
import { useBranding } from "@/components/branding/branding-provider";
import { McpServerList } from "@/components/mcp/mcp-server-list";
import { Button } from "@/components/ui";
import { useConsoleExperience } from "@/hooks/use-console-experience";
import { useDeploymentSettings } from "@/hooks/use-deployment-settings";
import { useLocalAgents } from "@/hooks/use-desktop";
import { useModelProfiles, useProviderCatalog } from "@/hooks/use-model-providers";
import { useMcpServers } from "@/hooks/use-mcp-servers";
import { useOrgMcpConnections } from "@/hooks/use-org-mcp-connections";
import { useOrganizations } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { useStart } from "@/hooks/use-start";
import { getLocaleFlag, getLocaleLabel } from "@/i18n";
import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { useRouter } from "@/lib/locale-navigation";
import { locales } from "@/lib/locales";
import { choosableForOthers, usableForAgents } from "@/lib/model-profiles";
import { exampleChat, type Onboarding, type StartGoal } from "@/lib/onboarding-api";
import {
  checkCompanyName,
  COMPANY_MAX,
  QUICK_ROLES,
  QUICK_STEPS,
  carryQuickAnswer,
  quickStepFrom,
  roleFromNavigation,
  type QuickStep,
} from "@/lib/onboarding/quick-start";
import { setUrlParam } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import { Perm } from "@/types/permissions";
import {
  AfterWriting,
  AgentTurn,
  AnsweredTurn,
  Choices,
  ConversationFrame,
  Dock,
  PersonTurn,
  Replies,
  StepProgress,
  useConversation,
} from "./start-quick-chat";
import { ExampleTasks, LanguageStep, RoleStep, TypedAnswer } from "./start-quick-steps";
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
import { AskedQuestion } from "./start-quick-question";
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
 * The deployment owner's first run, as a conversation with AgenticOS.
 *
 * It reads and moves as `/chat` does: each answer is sent as the person's
 * message and scrolls to the top, the agent types its next question under
 * it, and whatever answers that question - a message box, one-tap choices, a
 * form - sits in the dock where the chat keeps its composer. Everything the
 * old three stages asked first - who may register, two-step verification,
 * budgets, branding, the team - keeps a working default and waits on the
 * dashboard's Finish setup list. New accounts join by invitation until the
 * owner says otherwise there.
 */
export function StartQuickSetup({ data, notice }: { data: Onboarding; notice?: ReactNode }) {
  const t = useTranslations("start.quick");
  const { appName } = useBranding();
  const search = useSearchParams();
  const { activeOrg } = useOrganizations();
  // A company organization answers the first question already: an owner who
  // arrives through one, or who has just created it, starts at the language.
  const hasCompany = activeOrg?.is_personal === false;
  const requested = quickStepFrom(search.get("start-step"));
  const [step, setStep] = useState<QuickStep>(() =>
    requested === null || (requested === "company" && hasCompany)
      ? hasCompany
        ? "language"
        : "company"
      : requested,
  );
  const index = QUICK_STEPS.indexOf(step);
  // The later questions' data loads while the first ones are answered, so the
  // role's choices, the providers and the tools open ready rather than greyed
  // out or on a skeleton of another shape.
  useConsoleExperience();
  useProviderCatalog();
  useMcpServers();
  // A page that opens mid-conversation - after the company is created, or in
  // a newly chosen language - continues it: the agent is typing its next turn.
  const conversation = useConversation(index > 0);
  useEffect(() => {
    setUrlParam("start-step", `quick.${step}`);
  }, [step]);
  const go = (next: QuickStep) => {
    setStep(next);
    conversation.next();
  };
  return (
    <ConversationFrame
      title={t("title", { app: appName })}
      progress={
        <StepProgress steps={QUICK_STEPS} step={step} name={(item) => t(`steps.${item}`)} />
      }
      conversation={conversation}
      notice={notice}
      history={QUICK_STEPS.slice(0, index).map((item, position) => (
        <Exchange key={item} step={item} fresh={conversation.turn > 0 && position === index - 1} />
      ))}
    >
      <AgentTurn key={step}>
        <p className={styles.question}>
          <StartTypedMessage message={t(`chat.${step}`)} />
        </p>
        {/* The last question's hint depends on whether a model answers;
            its own step says which. */}
        {step !== "task" && (
          <AfterWriting>
            <p className={styles.hint}>{t(`${step}.hint`)}</p>
          </AfterWriting>
        )}
      </AgentTurn>
      {step === "company" && (
        <CompanyStep onSent={conversation.sent} onDone={() => go("language")} />
      )}
      {step === "language" && (
        <LanguageStep
          onLeave={(answer) => {
            carryQuickAnswer("language", answer);
            conversation.leave(answer);
            setUrlParam("start-step", "quick.role");
          }}
          onDone={() => go("role")}
        />
      )}
      {step === "role" && <RoleStep roles={QUICK_ROLES} onDone={() => go("ai")} />}
      {step === "ai" && <AiStep onSent={conversation.sent} onDone={() => go("tools")} />}
      {step === "tools" && <ToolsStep onDone={() => go("task")} />}
      {step === "task" && <TaskStep data={data} onConnect={() => go("ai")} />}
    </ConversationFrame>
  );
}

/** A question already answered, and the person's answer to it. */
function Exchange({ step, fresh }: { step: QuickStep; fresh: boolean }) {
  return (
    <AnsweredTurn answer={useAnswer(step)} fresh={fresh}>
      <AskedQuestion step={step} />
    </AnsweredTurn>
  );
}

/**
 * What a finished question is shown back as, read from where the answer was
 * saved: `null` when it was skipped, `undefined` while that is still loading.
 */
function useAnswer(step: QuickStep): string | null | undefined {
  const t = useTranslations("start.quick");
  const current = useLocale();
  const { activeOrg } = useOrganizations();
  const experience = useConsoleExperience();
  const { profiles, loaded } = useModelProfiles({ enabled: step === "ai" });
  const { can } = usePermissions();
  const manages = can(Perm.mcpManage);
  const tools = useOrgMcpConnections({ enabled: step === "tools" && manages });
  if (step === "company") return activeOrg && !activeOrg.is_personal ? activeOrg.name : null;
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
 * company gets its own.
 */
function CompanyStep({ onSent, onDone }: { onSent: () => void; onDone: () => void }) {
  const t = useTranslations("start.quick.company");
  const { createOrg, switchOrg } = useOrganizations();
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
        const org = await createOrg({ name }, { announce: false });
        carryQuickAnswer("company", org.name);
        // The organization's own start loads after the switch and carries on
        // from the step in the address.
        setUrlParam("start-step", "quick.language");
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
function AiStep({ onSent, onDone }: { onSent: () => void; onDone: () => void }) {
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
    if (next !== null) onSent();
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
      <Dock>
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
      </Dock>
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
      <Dock>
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
      </Dock>
    </>
  );
}

/**
 * The last turn: a first task to try. Setup is recorded as finished when it
 * opens, since a task's card leaves for the chat and coming back must not
 * restart the old stages. The sign-up policy becomes invitation-only unless
 * somebody chose, and with a model connected the starter agent is prepared on
 * it, so the example opens a chat that answers.
 */
function TaskStep({ data, onConnect }: { data: Onboarding; onConnect: () => void }) {
  const t = useTranslations("start.quick.task");
  const errors = useTranslations("errors");
  const router = useRouter();
  const state = useStart();
  const appAdmin = useAuthStore((store) => store.user?.is_app_admin === true);
  const deployment = useDeploymentSettings();
  const [failure, setFailure] = useState<string | null>(null);
  const [opening, setOpening] = useState<StartGoal | null>(null);
  const finished = useRef(false);
  const scopes = data.scopes ?? [];
  const pending = (scope: string) =>
    scopes.some((item) => item.scope === scope && item.applicable && !item.completed);
  const deploymentPending = pending("deployment");
  const organizationPending = pending("organization");
  const personalPending = !data.completed;
  const { profiles, loaded } = useModelProfiles();
  const saved = useSavedChatControls();
  // The starter is prepared only on a model the platform may choose for others;
  // the server refuses one that reaches somebody's subscription.
  const shared = profiles.find((profile) => choosableForOthers(profile, profiles));
  const starterModel = data.can_prepare && data.agents.length === 0 ? shared : undefined;
  // A subscription answers its own person's chats: a turn that brings it
  // publishes the starter for it, so the examples run on it.
  // The model the person picked from their subscription, where it is still
  // usable; the first one only when it is not.
  const ownModels =
    shared === undefined
      ? profiles.filter((profile) => usableForAgents(profile) && profile.signs_in === true)
      : [];
  const own = ownModels.find((profile) => profile.id === saved.modelProfileId) ?? ownModels.at(0);
  const settingsReady = (!appAdmin || deployment.settings !== null) && loaded;
  const agent = data.agents.at(0);
  const preparing = starterModel !== undefined && agent === undefined;
  const ownOnly = agent === undefined && starterModel === undefined && own !== undefined;
  const noModel = loaded && agent === undefined && starterModel === undefined && !ownOnly;
  useEffect(() => {
    if (finished.current || !settingsReady) return;
    finished.current = true;
    void (async () => {
      try {
        if (deploymentPending) {
          // Quietly: the person chose nothing here, and a "Settings saved"
          // toast would claim they had.
          if (deployment.settings?.signup_mode === "open")
            await apiClient.patch("/admin/settings", { signup_mode: "invite_only" });
          await state.saveScope.mutateAsync({ scope: "deployment", data: { completed: true } });
        }
        if (organizationPending)
          await state.saveScope.mutateAsync({ scope: "organization", data: { completed: true } });
        if (personalPending) await state.save.mutateAsync({ completed: true });
        if (starterModel) await state.prepare.mutateAsync(starterModel.id);
      } catch (error) {
        setFailure(getErrorMessage(error, errors));
      }
    })();
  }, [
    settingsReady,
    deploymentPending,
    organizationPending,
    personalPending,
    starterModel,
    deployment,
    state,
    errors,
  ]);
  async function open(goal: StartGoal) {
    if (agent === undefined && !ownOnly) return;
    setOpening(goal);
    try {
      await state.save.mutateAsync({ goal });
      if (ownOnly && own) saved.update({ modelProfileId: own.id });
      router.push(exampleChat(agent?.id, goal));
    } catch (error) {
      setFailure(getErrorMessage(error, errors));
      setOpening(null);
    }
  }
  return (
    <>
      {loaded && (
        <AgentTurn continues>
          {noModel ? (
            <p>{t("noModel")}</p>
          ) : ownOnly && own ? (
            <p className={styles.hint}>{t("ownModel", { model: own.label })}</p>
          ) : (
            <p className={styles.hint}>{t("hint")}</p>
          )}
          {failure && <p>{t("failed", { reason: failure })}</p>}
        </AgentTurn>
      )}
      <Dock>
        {!noModel && (
          <ExampleTasks
            disabled={agent === undefined && !ownOnly}
            opening={opening}
            preparing={preparing}
            onOpen={(goal) => void open(goal)}
          />
        )}
        <p className={styles.dockNote}>
          <ShieldCheck className="size-4 shrink-0" aria-hidden />
          {t("later")}
        </p>
        <Replies>
          {noModel && (
            <Button type="button" size="sm" onClick={onConnect}>
              {t("connect")}
            </Button>
          )}
          <Button
            type="button"
            variant={noModel ? "ghost" : "outline"}
            size="sm"
            onClick={() => router.push("/dashboard")}
          >
            {t("dashboard")}
            <ArrowRight className="size-4" aria-hidden />
          </Button>
        </Replies>
      </Dock>
    </>
  );
}

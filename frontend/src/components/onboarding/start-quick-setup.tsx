"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import {
  ArrowLeft,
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
import { firstChat, type Onboarding } from "@/lib/onboarding-api";
import {
  checkCompanyName,
  COMPANY_MAX,
  QUICK_ROLES,
  carryQuickAnswer,
  quickChapterOf,
  quickStepFrom,
  quickStepsFor,
  roleFromNavigation,
  type QuickStep,
  type QuickUsage,
} from "@/lib/onboarding/quick-start";
import { setUrlParam } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import { Perm } from "@/types/permissions";
import type { Organization } from "@/types";
import {
  AfterWriting,
  AgentTurn,
  AnsweredTurn,
  Answers,
  Choices,
  ConversationFrame,
  PersonTurn,
  Replies,
  StepProgress,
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
import { AskedQuestion } from "./start-quick-question";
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
 * First run as a conversation with AgenticOS, in chapters by role.
 *
 * It reads and moves as `/chat` does: each answer is sent as the person's
 * message and rises to the top, the agent types its next question under it,
 * and its one-tap choices or form sit under it in the thread. A question
 * answered in words takes the composer, which stays in the dock under the
 * thread at one size throughout, as the chat's does. The deployment's
 * owner answers for the deployment, then the organization, then themselves;
 * an organization's administrator starts at the organization. Each chapter is
 * recorded as finished as the conversation leaves it. Everything not asked
 * keeps a working default and waits on the dashboard's Finish setup list.
 *
 * `change` opens one question alone, from the finished setup's summary, and
 * calls back once it is answered instead of moving on.
 */
export function StartQuickSetup({
  data,
  notice,
  change,
}: {
  data: Onboarding;
  notice?: ReactNode;
  change?: { step: QuickStep; onDone: () => void };
}) {
  const t = useTranslations("start.quick");
  const { appName } = useBranding();
  const search = useSearchParams();
  const { activeOrg } = useOrganizations();
  // The name is asked only of an account without one, and that is settled as
  // the conversation opens: answering it must not take its turn out of the thread.
  const [named] = useState(() => !!useAuthStore.getState().user?.full_name?.trim());
  const companySteps = useQuickSteps({ askName: !named, personal: false });
  const personalSteps = useQuickSteps({ askName: !named, personal: true });
  const greeting = useGreeting();
  // A company organization answers whom this is for and what the company is
  // called already: an owner who arrives through one, or who has just created
  // it, is not asked either.
  const hasCompany = activeOrg?.is_personal === false;
  const asked = (item: QuickStep) => (item !== "usage" && item !== "company") || !hasCompany;
  const requested = quickStepFrom(search.get("start-step"));
  // Whom the deployment is for is not saved as such: a company has its
  // organization, and an owner without one who is already past the question -
  // in the address, or on the finished setup's summary - chose to be alone.
  const [usage, setUsage] = useState<QuickUsage | null>(() => {
    if (hasCompany) return "company";
    if (change) return "personal";
    if (requested === "company") return "company";
    const past =
      requested !== null && personalSteps.indexOf(requested) > personalSteps.indexOf("usage");
    return past ? "personal" : null;
  });
  const personal = !hasCompany && usage === "personal";
  const steps = personal ? personalSteps : companySteps;
  const first = steps.find(asked) ?? steps[0]!;
  const [step, setStep] = useState<QuickStep>(() =>
    change
      ? change.step
      : requested === null || !steps.includes(requested) || (requested === "company" && hasCompany)
        ? first
        : requested,
  );
  const index = steps.indexOf(step);
  const after = (item: QuickStep) => steps.slice(steps.indexOf(item) + 1).find(asked) ?? "task";
  // The later questions' data loads while the first ones are answered, so the
  // role's choices, the providers and the tools open ready rather than greyed
  // out or on a skeleton of another shape.
  useConsoleExperience();
  useProviderCatalog();
  useMcpServers();
  const state = useStart();
  // A page that opens mid-conversation - after the company is created, or in
  // a newly chosen language - continues it: the agent is typing its next turn.
  const conversation = useConversation(!change && index > 0);
  useEffect(() => {
    if (!change) setUrlParam("start-step", `quick.${step}`);
  }, [step, change]);
  const finishChapter = (item: QuickStep) => {
    const chapter = quickChapterOf(item);
    if (chapter === "you") return;
    const pending = (data.scopes ?? []).some(
      (scope) => scope.scope === chapter && scope.applicable && !scope.completed,
    );
    if (pending) state.saveScope.mutate({ scope: chapter, data: { completed: true } });
  };
  const go = (next: QuickStep) => {
    if (change) {
      change.onDone();
      return;
    }
    if (quickChapterOf(next) !== quickChapterOf(step)) finishChapter(step);
    setStep(next);
    conversation.next();
  };
  const name = (item: QuickStep) => t(`steps.${item}`);
  const chapter = (item: QuickStep) => t(`chapters.${quickChapterOf(item)}`);
  return (
    <ConversationFrame
      title={t("title", { app: appName })}
      progress={
        change ? (
          <ChangeProgress label={`${chapter(step)} · ${name(step)}`} onBack={change.onDone} />
        ) : (
          <StepProgress
            steps={steps}
            step={step}
            name={name}
            chapter={chapter}
            ahead={conversation.ahead ? after(step) : null}
          />
        )
      }
      conversation={conversation}
      notice={notice}
      history={
        change
          ? null
          : steps
              .slice(0, index)
              .map((item, position) => (
                <Exchange
                  key={item}
                  step={item}
                  told={item === "usage" && usage !== null ? t(`usage.${usage}`) : undefined}
                  greeting={position === 0 ? greeting : undefined}
                  fresh={conversation.turn > 0 && position === index - 1}
                />
              ))
      }
    >
      <AgentTurn key={step}>
        {/* The first question is opened by a greeting, not dropped on the
            person cold. */}
        {!change && index === 0 && <p>{greeting}</p>}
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
      {step === "usage" && (
        <UsageStep
          chosen={change ? usage : null}
          onChoose={(choice) => {
            carryQuickAnswer("usage", t(`usage.${choice}`));
            setUsage(choice);
            // From the summary, a company still needs its name; the summary
            // then lists what a company is asked.
            if (change && choice === "company") {
              setStep("company");
              conversation.next();
              return;
            }
            const chosen = choice === "personal" ? personalSteps : companySteps;
            go(chosen[chosen.indexOf("usage") + 1] ?? "task");
          }}
        />
      )}
      {step === "company" && (
        <CompanyStep
          rename={hasCompany && change ? activeOrg : undefined}
          next={change ? null : after("company")}
          onSent={conversation.sent}
          onDone={() => go(after("company"))}
        />
      )}
      {step === "access" && <AccessStep onDone={() => go(after("access"))} />}
      {step === "mfa" && <MfaStep onDone={() => go(after("mfa"))} />}
      {step === "landing" && <LandingStep onDone={() => go(after("landing"))} />}
      {step === "ai" && <AiStep onSent={conversation.sent} onDone={() => go(after("ai"))} />}
      {step === "tools" && <ToolsStep onDone={() => go(after("tools"))} />}
      {step === "team" && <TeamStep onDone={() => go(after("team"))} />}
      {step === "language" && (
        <LanguageStep
          onLeave={(answer) => {
            carryQuickAnswer("language", answer);
            conversation.leave(answer);
            // The page reloads in the new language: back to the summary when
            // it was changed from there, on to the next question otherwise.
            setUrlParam("start-step", change ? null : `quick.${after("language")}`);
            if (change) setUrlParam("change", null);
          }}
          onDone={() => go(after("language"))}
        />
      )}
      {step === "name" && <NameStep onSent={conversation.sent} onDone={() => go(after("name"))} />}
      {(step === "job" || step === "work") && (
        <ProfileTextStep
          // Its own key - the question's turn beside it is keyed by the step -
          // so the composer starts empty on the second question.
          key={`${step}-answer`}
          field={step}
          onSent={conversation.sent}
          onDone={() => go(after(step))}
        />
      )}
      {step === "hours" && <HoursStep onDone={() => go(after("hours"))} />}
      {step === "role" && <RoleStep roles={QUICK_ROLES} onDone={() => go(after("role"))} />}
      {step === "task" && <TaskStep data={data} />}
    </ConversationFrame>
  );
}

/**
 * The questions this person is asked, by what they run and, for the
 * deployment's owner, whom it is for. The summary lists the name with the
 * rest; the conversation asks it only of an account without one.
 */
export function useQuickSteps({
  askName,
  personal,
}: {
  askName: boolean;
  personal: boolean;
}): QuickStep[] {
  const appAdmin = useAuthStore((store) => store.user?.is_app_admin === true);
  const { can } = usePermissions();
  return quickStepsFor({
    deployment: appAdmin,
    organization: appAdmin || can(Perm.orgSettings),
    invite: can(Perm.membersManage),
    named: !askName,
    personal,
  });
}

/** How the agent opens a conversation whose first question is not the company's. */
function useGreeting(): string {
  const t = useTranslations("start.quick.chat");
  const name = useAuthStore((store) => store.user?.full_name?.trim().split(/\s+/)[0]);
  return name ? t("greetingNamed", { name }) : t("greeting");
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
 * A question already answered, and the person's answer to it: as `told` in
 * this conversation where nothing saved says it yet.
 */
function Exchange({
  step,
  greeting,
  told,
  fresh,
}: {
  step: QuickStep;
  greeting?: string;
  told?: string;
  fresh: boolean;
}) {
  const saved = useAnswer(step);
  return (
    <AnsweredTurn answer={told ?? saved} fresh={fresh}>
      <AskedQuestion step={step} greeting={greeting} />
    </AnsweredTurn>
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
  next,
  onSent,
  onDone,
}: {
  rename?: Organization | null;
  /** Where the conversation goes on after the switch; `null` back to the summary. */
  next: QuickStep | null;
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
        carryQuickAnswer("company", org.name);
        // The organization's own start loads after the switch and carries on
        // from the step in the address.
        setUrlParam("start-step", next === null ? null : `quick.${next}`);
        if (next === null) setUrlParam("change", null);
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

/**
 * The last turn: setup is done and AgenticOS waits in the chat. Setup is
 * recorded as finished when the turn opens, so leaving for the chat - or
 * anywhere else - never restarts the old stages. The sign-up policy becomes
 * invitation-only unless somebody chose, and with a shared model connected
 * AgenticOS is published on it first, so the chat it opens answers. Without a
 * model the chat itself says how to connect one.
 */
function TaskStep({ data }: { data: Onboarding }) {
  const t = useTranslations("start.quick.task");
  const errors = useTranslations("errors");
  const router = useRouter();
  const state = useStart();
  const appAdmin = useAuthStore((store) => store.user?.is_app_admin === true);
  const deployment = useDeploymentSettings();
  const { activeOrg } = useOrganizations();
  const [failure, setFailure] = useState<string | null>(null);
  const [opening, setOpening] = useState(false);
  // Only when this turn closed an open sign-up does the note say so; an
  // administrator who chose who may join has already decided.
  const [closedSignup, setClosedSignup] = useState(false);
  const finished = useRef(false);
  const scopes = data.scopes ?? [];
  const pending = (scope: string) =>
    scopes.some((item) => item.scope === scope && item.applicable && !item.completed);
  const deploymentPending = pending("deployment");
  const organizationPending = pending("organization");
  const personalPending = !data.completed;
  const { profiles, loaded } = useModelProfiles();
  const saved = useSavedChatControls();
  // AgenticOS is prepared only on a model the platform may choose for others;
  // the server refuses one that reaches somebody's subscription.
  const shared = profiles.find((profile) => choosableForOthers(profile, profiles));
  const starterModel = data.can_prepare && data.agents.length === 0 ? shared : undefined;
  // A subscription answers its own person's chats: the model the person picked
  // from it, where it is still usable, or the first one when it is not.
  const ownModels =
    shared === undefined
      ? profiles.filter((profile) => usableForAgents(profile) && profile.signs_in === true)
      : [];
  const own = ownModels.find((profile) => profile.id === saved.modelProfileId) ?? ownModels.at(0);
  const settingsReady = (!appAdmin || deployment.settings !== null) && loaded;
  const agent = data.agents.at(0);
  const preparing = starterModel !== undefined && agent === undefined && failure === null;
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
          if (deployment.settings?.signup_mode === "open") {
            await apiClient.patch("/admin/settings", { signup_mode: "invite_only" });
            setClosedSignup(true);
          }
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
  function open() {
    setOpening(true);
    if (ownOnly && own) saved.update({ modelProfileId: own.id });
    // An agent that can answer already - AgenticOS first among them - keeps
    // the chat; AgenticOS is prepared on the shared model only when none can.
    router.push(firstChat(agent?.id));
  }
  if (!loaded) return null;
  // The way on sits under the last message, as wide as it, so nobody has to
  // look for what comes next.
  return (
    <AgentTurn continues>
      {noModel ? (
        <p className={styles.hint}>{t("noModel")}</p>
      ) : ownOnly && own ? (
        <p className={styles.hint}>{t("ownModel", { model: own.label })}</p>
      ) : (
        <p className={styles.hint}>{t("hint")}</p>
      )}
      {failure && <p>{t("failed", { reason: failure })}</p>}
      <Button
        type="button"
        className={styles.goChat}
        loading={preparing || opening}
        disabled={preparing || opening}
        onClick={open}
      >
        {preparing ? t("preparing") : t("openChat")}
        {!preparing && <ArrowRight className="size-4" aria-hidden />}
      </Button>
      {/* Finish setup lists what is left only outside a personal
          organization, and its deployment items only to an application
          administrator. */}
      {!activeOrg?.is_personal && (
        <p className={styles.goNote}>
          <ShieldCheck className="size-4 shrink-0" aria-hidden />
          <span>
            {t(appAdmin ? "later" : "laterTeam")}
            {closedSignup && ` ${t("invitationOnly")}`}
          </span>
        </p>
      )}
    </AgentTurn>
  );
}

"use client";

import { Fragment, useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import {
  ArrowRight,
  ArrowUp,
  ArrowUpRight,
  Check,
  FileText,
  HardDrive,
  KeyRound,
  LayoutDashboard,
  ListChecks,
  MessagesSquare,
  Scale,
  ShieldCheck,
  UserRound,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import { BrandMark } from "@/components/branding/brand-mark";
import { useBranding } from "@/components/branding/branding-provider";
import { McpServerList } from "@/components/mcp/mcp-server-list";
import { Button } from "@/components/ui";
import { useChooseLocale } from "@/hooks/use-choose-locale";
import { useConsoleExperience } from "@/hooks/use-console-experience";
import { useDeploymentSettings } from "@/hooks/use-deployment-settings";
import { useModelProfiles } from "@/hooks/use-model-providers";
import { useOrgMcpConnections } from "@/hooks/use-org-mcp-connections";
import { useOrganizations } from "@/hooks/use-organizations";
import { usePermissions } from "@/hooks/use-permissions";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { useStart } from "@/hooks/use-start";
import { getLocaleFlag, getLocaleLabel } from "@/i18n";
import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { useRouter } from "@/lib/locale-navigation";
import { locales, type Locale } from "@/lib/locales";
import { usableForAgents } from "@/lib/model-profiles";
import { exampleChat, START_GOALS, type Onboarding, type StartGoal } from "@/lib/onboarding-api";
import {
  checkCompanyName,
  COMPANY_MAX,
  QUICK_ROLES,
  QUICK_STEPS,
  quickStepFrom,
  roleFromNavigation,
  roleNavigation,
  type QuickRole,
  type QuickStep,
} from "@/lib/onboarding/quick-start";
import { cn, setUrlParam } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import { Perm } from "@/types/permissions";
import {
  AgentTurn,
  Choices,
  Dock,
  DockTarget,
  PersonTurn,
  Replies,
  ThinkingTurn,
  useAnchoredScroll,
  type ChoiceOption,
} from "./start-quick-chat";
import { StartModels } from "./start-models";
import { StartSubscriptions } from "./start-subscriptions";
import { StartTypedMessage } from "./start-typed-message";
import styles from "./start-quick-setup.module.css";

type AiWay = "subscription" | "key" | "local";
const AI_WAYS: { id: AiWay; icon: LucideIcon }[] = [
  { id: "subscription", icon: UserRound },
  { id: "key", icon: KeyRound },
  { id: "local", icon: HardDrive },
];
const ROLE_ICONS: Record<QuickRole, LucideIcon> = {
  use: MessagesSquare,
  build: Wrench,
  administer: LayoutDashboard,
};
const GOAL_ICONS: Record<StartGoal, LucideIcon> = {
  meeting: ListChecks,
  document: FileText,
  compare: Scale,
};
/** How long the agent "types" before a question: long enough to read as a reply. */
const THINKING_MS = 650;
/** How long a connected model's success shows before the conversation moves on. */
const CONNECTED_PAUSE_MS = 700;
/** How much of a refused answer the thread shows back. */
const ECHO_LIMIT = 140;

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
export function StartQuickSetup({ data }: { data: Onboarding }) {
  const t = useTranslations("start.quick");
  const { appName } = useBranding();
  const search = useSearchParams();
  const reducedMotion = useReducedMotion();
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
  // A page that opens mid-conversation - after the company is created, or in
  // a newly chosen language - continues it: the agent is typing its next turn.
  const [thinking, setThinking] = useState(index > 0);
  const [turn, setTurn] = useState(0);
  const [leaving, setLeaving] = useState<string | null>(null);
  const [dock, setDock] = useState<HTMLDivElement | null>(null);
  const { scroller, thread, spacer } = useAnchoredScroll(turn, !reducedMotion);
  useEffect(() => {
    setUrlParam("start-step", `quick.${step}`);
  }, [step]);
  useEffect(() => {
    if (!thinking) return;
    const timer = window.setTimeout(() => setThinking(false), reducedMotion ? 0 : THINKING_MS);
    return () => window.clearTimeout(timer);
  }, [thinking, reducedMotion]);
  const sent = () => setTurn((count) => count + 1);
  const go = (next: QuickStep) => {
    setStep(next);
    setThinking(true);
    sent();
  };
  const leave = (answer: string) => {
    setLeaving(answer);
    sent();
  };
  return (
    <div className={styles.shell} data-start-quick={step}>
      <h1 className="sr-only">{t("title", { app: appName })}</h1>
      <header className={styles.topbar}>
        <Link href="/chat" className={styles.brand}>
          <BrandMark size={28} />
          <span>{appName}</span>
        </Link>
        <Progress step={step} />
        <Link href="/chat" className={styles.openApp}>
          <span>{t("openApp")}</span>
          <ArrowUpRight className="size-4" aria-hidden />
        </Link>
      </header>
      <div ref={scroller} className={styles.scroller}>
        <div ref={thread} className={styles.thread} role="log" aria-label={t("conversation")}>
          {QUICK_STEPS.slice(0, index).map((item, position) => (
            <Exchange key={item} step={item} fresh={turn > 0 && position === index - 1} />
          ))}
          {leaving !== null ? (
            <>
              <PersonTurn answer={leaving} />
              <ThinkingTurn />
            </>
          ) : thinking ? (
            <ThinkingTurn />
          ) : (
            <DockTarget.Provider value={dock}>
              <AgentTurn key={step}>
                <p className={styles.question}>
                  <StartTypedMessage message={t(`chat.${step}`)} />
                </p>
                <p className={styles.hint}>{t(`${step}.hint`)}</p>
              </AgentTurn>
              {step === "company" && <CompanyStep onSent={sent} onDone={() => go("language")} />}
              {step === "language" && <LanguageStep onLeave={leave} onDone={() => go("role")} />}
              {step === "role" && <RoleStep onDone={() => go("ai")} />}
              {step === "ai" && <AiStep onSent={sent} onDone={() => go("tools")} />}
              {step === "tools" && <ToolsStep onDone={() => go("task")} />}
              {step === "task" && <TaskStep data={data} onConnect={() => go("ai")} />}
            </DockTarget.Provider>
          )}
        </div>
        <div ref={spacer} aria-hidden />
      </div>
      <div ref={setDock} className={styles.dock} />
    </div>
  );
}

/** Where the conversation is, as a segment per question and the current one's name. */
function Progress({ step }: { step: QuickStep }) {
  const t = useTranslations("start.quick");
  const index = QUICK_STEPS.indexOf(step);
  const value = t("progressValue", {
    step: index + 1,
    total: QUICK_STEPS.length,
    name: t(`steps.${step}`),
  });
  return (
    <div
      className={styles.progress}
      role="progressbar"
      aria-label={t("progress")}
      aria-valuemin={1}
      aria-valuemax={QUICK_STEPS.length}
      aria-valuenow={index + 1}
      aria-valuetext={value}
    >
      <span className={styles.progressLabel} aria-hidden>
        {t(`steps.${step}`)}
        <span>
          {index + 1}/{QUICK_STEPS.length}
        </span>
      </span>
      <span className={styles.segments} aria-hidden>
        {QUICK_STEPS.map((item, position) => (
          <span
            key={item}
            data-state={position < index ? "done" : position === index ? "current" : undefined}
          />
        ))}
      </span>
    </div>
  );
}

/** A question already answered, and the person's answer to it. */
function Exchange({ step, fresh }: { step: QuickStep; fresh: boolean }) {
  const t = useTranslations("start.quick");
  const answer = useAnswer(step);
  return (
    <div className={styles.exchange}>
      <AgentTurn>
        <p>{t(`chat.${step}`)}</p>
      </AgentTurn>
      <PersonTurn answer={answer} fresh={fresh} />
    </div>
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

/** A refused answer, shown back shortened, and the agent's reply to it. */
interface Attempt {
  id: number;
  text: string;
  reply: string;
}

const echo = (text: string) => {
  const characters = [...text];
  return characters.length > ECHO_LIMIT ? `${characters.slice(0, ECHO_LIMIT).join("")}…` : text;
};

/** Whether typing happens on a touch keyboard, which must not open by itself. */
const touchKeyboard = () =>
  typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)").matches === true;

/**
 * The company name, typed into the chat's own composer.
 *
 * An answer that cannot be a name never leaves the page: it is sent as the
 * person's message and the agent says what is wrong and asks again, as a
 * person would. The server's refusal of a plausible name arrives the same way.
 * A personal organization cannot hold a team, so the company gets its own.
 */
function CompanyStep({ onSent, onDone }: { onSent: () => void; onDone: () => void }) {
  const t = useTranslations("start.quick.company");
  const errors = useTranslations("errors");
  const { createOrg, switchOrg } = useOrganizations();
  const [name, setName] = useState("");
  const [attempts, setAttempts] = useState<Attempt[]>([]);
  const [pending, setPending] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const id = useId();
  const length = [...name.trim()].length;
  useEffect(() => {
    if (pending === null && !touchKeyboard()) input.current?.focus({ preventScroll: true });
  }, [attempts.length, pending]);
  const refuse = (text: string, reply: string) => {
    setAttempts((previous) => [...previous, { id: previous.length, text, reply }]);
    onSent();
  };
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (pending !== null || !name.trim()) return;
    const check = checkCompanyName(name);
    setName("");
    if (!check.ok) {
      refuse(name, t(`problems.${check.problem}`, { count: check.length, max: COMPANY_MAX }));
      return;
    }
    setPending(check.name);
    onSent();
    try {
      const org = await createOrg({ name: check.name }, { announce: false });
      // The organization's own start loads after the switch and carries on
      // from the step in the address.
      setUrlParam("start-step", "quick.language");
      switchOrg(org.id);
      onDone();
    } catch (failure) {
      setPending(null);
      refuse(check.name, t("problems.server", { reason: getErrorMessage(failure, errors) }));
    }
  }
  return (
    <>
      {attempts.map((attempt) => (
        <Fragment key={attempt.id}>
          <PersonTurn answer={echo(attempt.text)} />
          <AgentTurn>
            <p>{attempt.reply}</p>
          </AgentTurn>
        </Fragment>
      ))}
      {pending !== null && (
        <>
          <PersonTurn answer={pending} />
          <ThinkingTurn />
        </>
      )}
      <Dock>
        <form onSubmit={submit} noValidate>
          <div className={cn("panel composer-box", styles.composer)}>
            <label htmlFor={`${id}-name`} className="sr-only">
              {t("label")}
            </label>
            <input
              ref={input}
              id={`${id}-name`}
              className={styles.composerInput}
              autoComplete="organization"
              enterKeyHint="send"
              value={name}
              placeholder={t("placeholder")}
              aria-describedby={`${id}-hint`}
              disabled={pending !== null}
              onChange={(event) => setName(event.target.value)}
            />
            <button
              type="submit"
              className={styles.send}
              aria-label={t("send")}
              title={t("send")}
              disabled={pending !== null || !name.trim()}
            >
              <ArrowUp className="size-4 stroke-[2.5]" aria-hidden />
            </button>
          </div>
          <p id={`${id}-hint`} className={styles.dockHint}>
            <span>{t("enter")}</span>
            {length > COMPANY_MAX - 28 && (
              <span data-over={length > COMPANY_MAX || undefined}>
                {t("count", { count: length, max: COMPANY_MAX })}
              </span>
            )}
          </p>
        </form>
      </Dock>
    </>
  );
}

/**
 * The language, one tap. Choosing another one reloads the page in it; the
 * person's answer and the agent's typing stay on screen until it does, and the
 * conversation carries on from the next question in the new language.
 */
function LanguageStep({
  onLeave,
  onDone,
}: {
  onLeave: (answer: string) => void;
  onDone: () => void;
}) {
  const t = useTranslations("start.quick.language");
  const locale = useLocale();
  const chooseLocale = useChooseLocale();
  const pick = (target: Locale) => {
    if (target === locale) {
      chooseLocale(target, { navigate: false });
      onDone();
      return;
    }
    onLeave(`${getLocaleFlag(target)} ${getLocaleLabel(target)}`);
    setUrlParam("start-step", "quick.role");
    chooseLocale(target);
  };
  return (
    <Dock>
      <div className={`panel composer-box ${styles.chipPanel}`}>
        <ul className={styles.chips} aria-label={t("label")}>
          {locales.map((option) => (
            <li key={option}>
              <button
                type="button"
                className={styles.chip}
                aria-pressed={option === locale}
                onClick={() => pick(option)}
              >
                <span aria-hidden>{getLocaleFlag(option)}</span>
                <span lang={option}>{getLocaleLabel(option)}</span>
                {option === locale && <Check className="size-3.5" aria-hidden />}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </Dock>
  );
}

/** What the person will mostly do, which sets their sidebar. */
function RoleStep({ onDone }: { onDone: () => void }) {
  const t = useTranslations("start.quick");
  const errors = useTranslations("errors");
  const experience = useConsoleExperience();
  const presentation = experience.data?.presentation;
  const [busy, setBusy] = useState<QuickRole | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const options: ChoiceOption<QuickRole>[] = QUICK_ROLES.map((role) => ({
    id: role,
    title: t(`role.${role}`),
    hint: t(`role.${role}Hint`),
    icon: ROLE_ICONS[role],
  }));
  async function choose(role: QuickRole) {
    if (!presentation || busy !== null) return;
    setBusy(role);
    setFailure(null);
    try {
      const navigation = roleNavigation(role, presentation.organization_navigation);
      await experience.save.mutateAsync({ console: { navigation } });
      onDone();
    } catch (error) {
      setFailure(getErrorMessage(error, errors));
      setBusy(null);
    }
  }
  return (
    <>
      {failure && (
        <AgentTurn continues>
          <p>{t("saveFailed", { reason: failure })}</p>
        </AgentTurn>
      )}
      <Dock>
        <Choices
          label={t("role.label")}
          options={options}
          busy={busy}
          waiting={!presentation}
          onChoose={(role) => void choose(role)}
        />
      </Dock>
    </>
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
              {way === "subscription" && <StartSubscriptions />}
              {way === "key" && <StartModels kind="hosted" />}
              {way === "local" && <StartModels kind="local" />}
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
  const examples = useTranslations("start.examples");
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
  const starterModel =
    data.can_prepare && data.agents.length === 0 ? profiles.find(usableForAgents) : undefined;
  const settingsReady = (!appAdmin || deployment.settings !== null) && loaded;
  const agent = data.agents.at(0);
  const preparing = starterModel !== undefined && agent === undefined;
  const noModel = loaded && agent === undefined && starterModel === undefined;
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
    if (agent === undefined) return;
    setOpening(goal);
    try {
      await state.save.mutateAsync({ goal });
      router.push(exampleChat(agent.id, goal));
    } catch (error) {
      setFailure(getErrorMessage(error, errors));
      setOpening(null);
    }
  }
  return (
    <>
      {(noModel || failure) && (
        <AgentTurn continues>
          {noModel && <p>{t("noModel")}</p>}
          {failure && <p>{t("failed", { reason: failure })}</p>}
        </AgentTurn>
      )}
      <Dock>
        {!noModel && (
          <ul className={styles.examples} aria-label={t("label")}>
            {START_GOALS.map((goal) => {
              const Icon = GOAL_ICONS[goal];
              return (
                <li key={goal}>
                  <button
                    type="button"
                    className={`panel-card ${styles.example}`}
                    disabled={agent === undefined || opening !== null}
                    aria-busy={opening === goal || undefined}
                    onClick={() => void open(goal)}
                  >
                    <Icon className={styles.exampleIcon} aria-hidden />
                    <span className={styles.exampleTitle}>{examples(`${goal}.title`)}</span>
                    <span className={styles.exampleHint}>{examples(`${goal}.description`)}</span>
                    <span className={styles.exampleGo}>
                      {preparing ? t("preparing") : t("open")}
                      <ArrowRight className="size-3.5" aria-hidden />
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        <Replies>
          <span className={styles.repliesNote}>
            <ShieldCheck className="size-4 shrink-0" aria-hidden />
            {t("later")}
          </span>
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

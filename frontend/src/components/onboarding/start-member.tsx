"use client";

import { type ReactNode, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui";
import { useSaveAccountName } from "@/hooks/use-account-profile";
import { useConsoleExperience } from "@/hooks/use-console-experience";
import { usePermissions } from "@/hooks/use-permissions";
import { useReportStartStep } from "@/hooks/use-report-start-step";
import { useStart } from "@/hooks/use-start";
import { getLocaleFlag, getLocaleLabel } from "@/i18n";
import { getErrorMessage } from "@/lib/api-error";
import { useRouter } from "@/lib/locale-navigation";
import { locales } from "@/lib/locales";
import { exampleChat, type Onboarding, type StartGoal } from "@/lib/onboarding-api";
import {
  memberPlan,
  memberPlanFrom,
  memberStepFrom,
  planParam,
  REPORTED_STEP,
  type MemberStep,
} from "@/lib/onboarding/member-start";
import {
  checkPersonName,
  offeredRoles,
  PERSON_NAME_MAX,
  roleFromNavigation,
} from "@/lib/onboarding/quick-start";
import { setUrlParam } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import { Perm } from "@/types/permissions";
import {
  AfterWriting,
  AgentTurn,
  AnsweredTurn,
  ConversationFrame,
  Dock,
  Replies,
  StepProgress,
  useConversation,
} from "./start-quick-chat";
import { ExampleTasks, LanguageStep, RoleStep, TypedAnswer } from "./start-quick-steps";
import { StartTypedMessage } from "./start-typed-message";
import styles from "./start-quick-setup.module.css";

/**
 * An invited person's first run in an organization: the owner's setup
 * conversation, asking only what is still open (`memberPlan`).
 *
 * Nothing about the organization is asked - its administrators set it up - and
 * nothing the account already holds: name and language follow the person from
 * one organization to the next. Setup counts as finished when the person
 * leaves the last turn for the chat, by an example or directly; the sidebar's
 * reminder also goes once they have sent a message anywhere in it.
 */
export function StartMember({ data, notice }: { data: Onboarding; notice?: ReactNode }) {
  const t = useTranslations("start.member");
  const quick = useTranslations("start.quick");
  const search = useSearchParams();
  const named = useAuthStore((store) => !!store.user?.full_name?.trim());
  const localeChosen = useAuthStore((store) => !!store.user?.locale);
  const { can } = usePermissions();
  const roles = offeredRoles({ build: can(Perm.agentsEdit), administer: can(Perm.orgSettings) });
  const turns = useTurns(data);
  // The questions are settled once, so answering one does not take its turn
  // out of the thread. A reload in a new language carries them in the address.
  const [start] = useState(() => {
    const policy = {
      hideModels: data.hide_member_models,
      hideFirstTask: data.hide_member_first_task,
    };
    const carried =
      search.get("workspace") === data.organization_id
        ? memberPlanFrom(search.get("start-plan"), policy)
        : null;
    const plan =
      carried ??
      memberPlan({
        named,
        localeChosen,
        roles: roles.length,
        answerable: data.agents.length > 0 || data.member_starter_ready === true,
        ...policy,
      });
    const requested = carried ? memberStepFrom(search.get("start-step")) : null;
    return {
      plan,
      step:
        carried && policy.hideFirstTask && search.get("start-step") === "member.done"
          ? null
          : requested !== null && plan.includes(requested)
            ? requested
            : (plan[0] ?? null),
    };
  });
  const { plan } = start;
  const [step, setStep] = useState<MemberStep | null>(start.step);
  const index = step === null ? plan.length : plan.indexOf(step);
  // A page that opens mid-conversation - in a newly chosen language - continues
  // it: the agent is typing its next turn.
  const conversation = useConversation(index > 0);
  useEffect(() => {
    setUrlParam("workspace", data.organization_id);
    setUrlParam("start-plan", planParam(plan));
    setUrlParam("start-step", `member.${step ?? "done"}`);
  }, [data.organization_id, plan, step]);
  useReportStartStep(
    REPORTED_STEP[step ?? "task"],
    data.organization_id,
    !data.completed && !!step,
  );
  const following = (from: MemberStep) => plan[plan.indexOf(from) + 1] ?? null;
  const go = (from: MemberStep) => {
    setStep(following(from));
    conversation.next();
  };
  return (
    <ConversationFrame
      title={t("title", { workspace: data.organization_name })}
      progress={
        step && <StepProgress steps={plan} step={step} name={(item) => t(`steps.${item}`)} />
      }
      conversation={conversation}
      notice={notice}
      history={plan.slice(0, index).map((item, position) => (
        <Exchange
          key={item}
          data={data}
          step={item}
          first={position === 0}
          fresh={conversation.turn > 0 && position === index - 1}
        />
      ))}
    >
      {step && (
        <AgentTurn key={step}>
          {index === 0 && <p>{turns.greeting(step)}</p>}
          <p className={styles.question}>
            <StartTypedMessage message={turns.question(step)} />
          </p>
          <AfterWriting>
            <p className={styles.hint}>
              {step === "language" ? quick("language.hint") : turns.hint(step)}
            </p>
          </AfterWriting>
        </AgentTurn>
      )}
      {step === "name" && <NameStep onSent={conversation.sent} onDone={() => go("name")} />}
      {step === "language" && (
        <LanguageStep
          onLeave={(answer) => {
            conversation.leave(answer);
            setUrlParam("start-step", `member.${following("language") ?? "done"}`);
          }}
          onDone={() => go("language")}
        />
      )}
      {step === "role" && <RoleStep roles={roles} onDone={() => go("role")} />}
      {step === "ai" && <AiStep data={data} onDone={() => go("ai")} />}
      {(step === "task" || step === null) && (
        <TaskStep data={data} showExamples={step === "task"} />
      )}
    </ConversationFrame>
  );
}

/** What the agent says on each turn, the same in the thread as when it is asked. */
function useTurns(data: Onboarding) {
  const t = useTranslations("start.member");
  const name = useAuthStore((store) => store.user?.full_name?.trim() || null);
  const workspace = data.organization_name;
  const answerable = data.agents.length > 0 || data.member_starter_ready === true;
  return {
    /** Opens the first turn; a name asked for in that turn is not known yet. */
    greeting: (first: MemberStep) =>
      first !== "name" && name
        ? t("greetingNamed", { name, workspace })
        : t("greeting", { workspace }),
    question: (step: MemberStep) => {
      if (step === "ai" && data.can_configure_model) return t("chat.aiConnect");
      return t(step === "task" && !answerable ? "chat.taskWaiting" : `chat.${step}`);
    },
    hint: (step: Exclude<MemberStep, "language">) => {
      if (step === "ai") {
        if (data.can_configure_model) return t("ai.hintConnect");
        return data.support_email
          ? t("ai.hintContact", { email: data.support_email })
          : t("ai.hint", { workspace });
      }
      if (step === "task") {
        if (answerable) return t("task.hint");
        return t(data.can_configure_model ? "task.hintConnect" : "task.hintWaiting");
      }
      return t(`${step}.hint`);
    },
  };
}

/** A question already answered, and the person's answer to it. */
function Exchange({
  data,
  step,
  first,
  fresh,
}: {
  data: Onboarding;
  step: MemberStep;
  first: boolean;
  fresh: boolean;
}) {
  const turns = useTurns(data);
  return (
    <AnsweredTurn answer={useAnswer(step)} fresh={fresh}>
      {first && <p>{turns.greeting(step)}</p>}
      <p>{turns.question(step)}</p>
    </AnsweredTurn>
  );
}

/**
 * What a finished question is shown back as, read from where the answer was
 * saved; `undefined` while that is still loading.
 */
function useAnswer(step: MemberStep): string | undefined {
  const t = useTranslations("start.member");
  const quick = useTranslations("start.quick");
  const current = useLocale();
  const name = useAuthStore((store) => store.user?.full_name?.trim() || undefined);
  const experience = useConsoleExperience();
  if (step === "name") return name;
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
    return quick(`role.${role}`);
  }
  // The AI turn's only answer; the task's is never shown, it leaves the page.
  return t("ai.continue");
}

/** The name teammates and agents see, kept on the account. */
function NameStep({ onSent, onDone }: { onSent: () => void; onDone: () => void }) {
  const t = useTranslations("start.member.name");
  const saveName = useSaveAccountName();
  return (
    <TypedAnswer
      copy={{
        label: t("label"),
        placeholder: t("placeholder"),
        send: t("send"),
        enter: t("enter"),
        count: (count) => t("count", { count, max: PERSON_NAME_MAX }),
        refused: (reason) => t("problems.server", { reason }),
      }}
      autoComplete="name"
      max={PERSON_NAME_MAX}
      check={(text) => {
        const check = checkPersonName(text);
        return check.ok
          ? { ok: true, value: check.name }
          : {
              ok: false,
              reply: t(`problems.${check.problem}`, { count: check.length, max: PERSON_NAME_MAX }),
            };
      }}
      save={async (name) => {
        await saveName(name);
      }}
      onSent={onSent}
      onDone={onDone}
    />
  );
}

/**
 * No agent can answer this person yet. Someone who may connect a model is told
 * where; a member cannot, so the agent names who can - the owner, by address
 * when there is one - and the conversation carries on.
 */
function AiStep({ data, onDone }: { data: Onboarding; onDone: () => void }) {
  const t = useTranslations("start.member.ai");
  const contact = data.can_configure_model ? null : data.support_email;
  const subject = encodeURIComponent(t("subject", { workspace: data.organization_name }));
  return (
    <Dock>
      <Replies>
        {contact && (
          <Button asChild variant="ghost" size="sm">
            <a href={`mailto:${contact}?subject=${subject}`}>{t("email", { email: contact })}</a>
          </Button>
        )}
        <Button type="button" size="sm" onClick={onDone}>
          {t("continue")}
          <ArrowRight className="size-4" aria-hidden />
        </Button>
      </Replies>
    </Dock>
  );
}

/**
 * The last turn: a first task to try. Leaving it - by an example or for the
 * chat - is what finishes setup. Without an agent to answer, setup is just as
 * finished, since nothing is left to ask: the way out is the chat for someone
 * who may connect a model there, and the dashboard for anyone else.
 */
function TaskStep({ data, showExamples }: { data: Onboarding; showExamples: boolean }) {
  const t = useTranslations("start.member.task");
  const errors = useTranslations("errors");
  const router = useRouter();
  const state = useStart();
  const configured = data.agents.find((entry) => entry.id === data.member_start_agent_id);
  const starter = data.member_starter_ready ? data.setup_agent : null;
  const agent = configured ?? data.agents.at(0) ?? starter;
  const exit = agent ? "chat" : data.can_configure_model ? "connect" : "dashboard";
  const [opening, setOpening] = useState<StartGoal | "app" | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  async function finish(goal: StartGoal | null) {
    if (opening !== null) return;
    setOpening(goal ?? "app");
    setFailure(null);
    try {
      await state.save.mutateAsync(goal ? { goal, completed: true } : { completed: true });
      const destination = configured
        ? `/chat?${new URLSearchParams({ with: configured.id, new: crypto.randomUUID() })}`
        : exit === "dashboard"
          ? "/dashboard"
          : "/chat";
      router.push(agent && goal ? exampleChat(agent.id, goal) : destination);
    } catch (error) {
      setFailure(getErrorMessage(error, errors));
      setOpening(null);
    }
  }
  return (
    <>
      {failure && (
        <AgentTurn continues>
          <p>{t("failed", { reason: failure })}</p>
        </AgentTurn>
      )}
      <Dock>
        {agent && showExamples && (
          <ExampleTasks disabled={false} opening={opening} onOpen={(goal) => void finish(goal)} />
        )}
        <Replies>
          <Button
            type="button"
            variant={agent && showExamples ? "outline" : "default"}
            size="sm"
            disabled={opening !== null}
            aria-busy={opening === "app" || undefined}
            onClick={() => void finish(null)}
          >
            {t(exit)}
            <ArrowRight className="size-4" aria-hidden />
          </Button>
        </Replies>
      </Dock>
    </>
  );
}

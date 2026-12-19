"use client";

import { type ReactNode, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui";
import { useConsoleExperience } from "@/hooks/use-console-experience";
import { usePermissions } from "@/hooks/use-permissions";
import { useReportStartStep } from "@/hooks/use-report-start-step";
import { useStart } from "@/hooks/use-start";
import { getLocaleFlag, getLocaleLabel } from "@/i18n";
import { getErrorMessage } from "@/lib/api-error";
import { useRouter } from "@/lib/locale-navigation";
import { locales } from "@/lib/locales";
import { firstChat, type Onboarding } from "@/lib/onboarding-api";
import {
  memberPlan,
  memberPlanFrom,
  memberStepFrom,
  planParam,
  REPORTED_STEP,
  type MemberStep,
} from "@/lib/onboarding/member-start";
import { offeredRoles, roleFromNavigation } from "@/lib/onboarding/quick-start";
import { setUrlParam } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import { Perm } from "@/types/permissions";
import {
  AfterWriting,
  AgentTurn,
  AnsweredTurn,
  Answers,
  ConversationFrame,
  Replies,
  StepProgress,
  useConversation,
} from "./start-quick-chat";
import { LanguageStep, RoleStep } from "./start-quick-steps";
import { HoursStep, NameStep, ProfileTextStep, useAboutAnswer } from "./start-about-you";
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
  const hasJob = useAuthStore((store) => !!store.user?.job_title?.trim());
  const hasWork = useAuthStore((store) => !!store.user?.about?.trim());
  // "It varies" saves the zone with no hours: that is an answer, not a gap.
  const hasHours = useAuthStore((store) => !!store.user?.time_zone || !!store.user?.working_hours);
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
        hasJob,
        hasWork,
        hasHours,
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
        step && (
          <StepProgress
            steps={plan}
            step={step}
            name={(item) => t(`steps.${item}`)}
            ahead={conversation.ahead ? following(step) : null}
          />
        )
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
      {(step === "job" || step === "work") && (
        <ProfileTextStep
          // Its own key - the question's turn beside it is keyed by the step -
          // so the composer starts empty on the second question.
          key={`${step}-answer`}
          field={step}
          onSent={conversation.sent}
          onDone={() => go(step)}
        />
      )}
      {step === "hours" && <HoursStep onDone={() => go("hours")} />}
      {step === "role" && <RoleStep roles={roles} onDone={() => go("role")} />}
      {step === "ai" && <AiStep data={data} onDone={() => go("ai")} />}
      {(step === "task" || step === null) && <TaskStep data={data} />}
    </ConversationFrame>
  );
}

/** What the agent says on each turn, the same in the thread as when it is asked. */
function useTurns(data: Onboarding) {
  const t = useTranslations("start.member");
  // Who the person is and when they work is asked as the owner is asked it.
  const quick = useTranslations("start.quick");
  // Greeted by the first name, as the owner's conversation greets.
  const name = useAuthStore((store) => store.user?.full_name?.trim().split(/\s+/)[0] || null);
  const workspace = data.organization_name;
  const answerable = data.agents.length > 0 || data.member_starter_ready === true;
  return {
    /** Opens the first turn; a name asked for in that turn is not known yet. */
    greeting: (first: MemberStep) =>
      first !== "name" && name
        ? t("greetingNamed", { name, workspace })
        : t("greeting", { workspace }),
    question: (step: MemberStep) => {
      if (step === "job" || step === "work" || step === "hours") return quick(`chat.${step}`);
      if (step === "ai" && data.can_configure_model) return t("chat.aiConnect");
      return t(step === "task" && !answerable ? "chat.taskWaiting" : `chat.${step}`);
    },
    hint: (step: Exclude<MemberStep, "language">) => {
      if (step === "job" || step === "work" || step === "hours") return quick(`${step}.hint`);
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
function useAnswer(step: MemberStep): string | null | undefined {
  const t = useTranslations("start.member");
  const quick = useTranslations("start.quick");
  const current = useLocale();
  const about = useAboutAnswer(
    step === "name" || step === "job" || step === "work" || step === "hours" ? step : "name",
  );
  const experience = useConsoleExperience();
  if (step === "name" || step === "job" || step === "work" || step === "hours") return about;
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
    <Answers>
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
    </Answers>
  );
}

/**
 * The last turn: everything is asked, and the way on is the chat - with the
 * agent the organization chose for newcomers, otherwise AgenticOS. Leaving it
 * is what finishes setup. With no agent to answer yet the chat is still where
 * the person goes: it says what is missing and who can connect it.
 */
function TaskStep({ data }: { data: Onboarding }) {
  const t = useTranslations("start.member.task");
  const errors = useTranslations("errors");
  const router = useRouter();
  const state = useStart();
  const configured = data.agents.find((entry) => entry.id === data.member_start_agent_id);
  const [opening, setOpening] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  async function finish() {
    if (opening) return;
    setOpening(true);
    setFailure(null);
    try {
      await state.save.mutateAsync({ completed: true });
      router.push(firstChat(configured?.id));
    } catch (error) {
      setFailure(getErrorMessage(error, errors));
      setOpening(false);
    }
  }
  // The way on sits under the last message, as wide as it, as the owner's does.
  return (
    <AgentTurn continues>
      {failure && <p>{t("failed", { reason: failure })}</p>}
      <Button
        type="button"
        className={styles.goChat}
        loading={opening}
        disabled={opening}
        onClick={() => void finish()}
      >
        {t("chat")}
        <ArrowRight className="size-4" aria-hidden />
      </Button>
    </AgentTurn>
  );
}

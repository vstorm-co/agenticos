"use client";

import { useSyncExternalStore } from "react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { ArrowUpRight } from "lucide-react";
import { BrandMark } from "@/components/branding/brand-mark";
import { useBranding } from "@/components/branding/branding-provider";
import { Skeleton } from "@/components/ui/skeleton";
import { memberPlanFrom, memberStepFrom } from "@/lib/onboarding/member-start";
import {
  QUICK_STEPS,
  carriedQuickAnswers,
  carriedQuickAnswersRaw,
  quickChapterOf,
  quickStepFrom,
  quickStepsFor,
  type QuickStep,
} from "@/lib/onboarding/quick-start";
import { useAuthStore } from "@/stores";
import { IdleComposer, PersonTurn, StepProgress, ThinkingTurn } from "./start-quick-chat";
import styles from "./start-quick-setup.module.css";

/** The carried answers change only before the page goes; nothing to listen to. */
const subscribeToNothing = () => () => {};

/** A member's questions when the address does not carry them: name, role, first task. */
const MEMBER_SEGMENTS = 3;

/**
 * The setup conversation's steps as its bar will draw them. Who may invite is
 * not known before the permissions load, and an owner nearly always may; an
 * address naming a step outside that guess draws every step instead.
 */
function useQuickShape(): { steps: readonly QuickStep[]; step: QuickStep } {
  const appAdmin = useAuthStore((store) => store.user?.is_app_admin === true);
  const named = useAuthStore((store) => !!store.user?.full_name?.trim());
  const step = quickStepFrom(useSearchParams().get("start-step"));
  const may = { deployment: appAdmin, organization: true, invite: true, named };
  // An owner past whom the deployment is for, on a question a company is
  // asked as well, most likely chose to be alone: a company's start reloads
  // only onto its own questions.
  const alone = quickStepsFor({ ...may, personal: true });
  const personal = appAdmin && step !== null && alone.indexOf(step) > alone.indexOf("usage");
  const mine = personal ? alone : quickStepsFor({ ...may, personal: false });
  const steps = step === null || mine.includes(step) ? mine : QUICK_STEPS;
  return { steps, step: step ?? steps[0]! };
}

/** How many questions a member's conversation in the address has, and which one it is on. */
function useMemberShape(): { total: number; index: number } {
  const search = useSearchParams();
  const plan = memberPlanFrom(search.get("start-plan"));
  const step = memberStepFrom(search.get("start-step"));
  if (plan === null) return { total: MEMBER_SEGMENTS, index: 0 };
  return { total: plan.length, index: step === null ? 0 : Math.max(0, plan.indexOf(step)) };
}

/**
 * A setup conversation while it loads, in its own layout: the same bar,
 * segments filled to the step in the address, the last exchange and the composer.
 * The organization's start reloads after the company is created and after a
 * language change, so this is what stands between two turns; anything shaped
 * differently would read as the page changing under the person.
 */
export function StartQuickSkeleton({ conversation }: { conversation: "quick" | "member" }) {
  const t = useTranslations("states");
  const { appName } = useBranding();
  const quick = useTranslations("start.quick");
  const shape = useQuickShape();
  const member = useMemberShape();
  const index = conversation === "quick" ? shape.steps.indexOf(shape.step) : member.index;
  // Storage only in the browser: the server's render, and the hydration that
  // matches it, draw the answers' bars, and the browser then fills them in.
  const carried = carriedQuickAnswers(
    useSyncExternalStore(subscribeToNothing, carriedQuickAnswersRaw, () => null),
  );
  // The answer the resumed conversation anchors at the top of the view: the
  // last one carried before this step, since only a reload carries one.
  const answered = shape.steps.slice(0, index).findLast((step) => carried[step] !== undefined);
  return (
    <div
      role="status"
      aria-label={t("loading")}
      aria-busy="true"
      data-onboarding-skeleton={conversation}
      className={styles.shell}
    >
      <div className={styles.topbar} aria-hidden>
        <div className={styles.brand}>
          <BrandMark size={28} />
          <span>{appName}</span>
        </div>
        {/* The owner's steps are known from the address, so the bar names
            them as the conversation will; a member's plan is not. */}
        {conversation === "quick" ? (
          <StepProgress
            steps={shape.steps}
            step={shape.step}
            name={(step) => quick(`steps.${step}`)}
            chapter={(step) => quick(`chapters.${quickChapterOf(step)}`)}
          />
        ) : (
          <div className={styles.progress}>
            <Skeleton className="h-3.5 w-24" />
            <span className={styles.segments}>
              {Array.from({ length: member.total }, (_, position) => (
                <span
                  key={position}
                  data-state={
                    position < index ? "done" : position === index ? "current" : undefined
                  }
                />
              ))}
            </span>
          </div>
        )}
        {conversation === "quick" ? (
          <span className={styles.openApp}>
            <span>{quick("openApp")}</span>
            <ArrowUpRight className="size-4" aria-hidden />
          </span>
        ) : (
          <Skeleton className="h-3.5 w-24 justify-self-end" />
        )}
      </div>
      {/* The frame's grid has a row for a notice under the bar; without it
          here the dock would rise into the thread's row, at the top. */}
      <div className={styles.notice} />
      <div className={styles.scroller} aria-hidden>
        {index > 0 ? (
          // Between two turns - after the company is created, after a language
          // change - the conversation stands as it will resume: the last answer,
          // carried across the reload, at the top where the anchored scroll
          // puts it, and the agent typing under it. The same turns, still, so
          // neither swap shows.
          <div className={styles.thread} data-still data-resumed>
            <PersonTurn
              answer={conversation === "quick" && answered ? carried[answered] : undefined}
              fresh={false}
            />
            <ThinkingTurn />
          </div>
        ) : (
          <div className={styles.thread}>
            <div className="grid gap-2">
              <div className="flex items-center gap-2">
                <Skeleton className="size-9 rounded-full" />
                <Skeleton className="h-3.5 w-20" />
              </div>
              <Skeleton className="h-4 w-full max-w-lg" />
              <Skeleton className="h-4 w-2/3 max-w-sm" />
            </div>
          </div>
        )}
      </div>
      <div className={styles.dock} aria-hidden>
        <div className={styles.dockContent}>
          <IdleComposer text={quick("composer.waiting")} />
        </div>
      </div>
    </div>
  );
}

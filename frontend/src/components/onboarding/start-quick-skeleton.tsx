"use client";

import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { BrandMark } from "@/components/branding/brand-mark";
import { useBranding } from "@/components/branding/branding-provider";
import { Skeleton } from "@/components/ui/skeleton";
import { memberPlanFrom, memberStepFrom } from "@/lib/onboarding/member-start";
import { QUICK_STEPS, quickStepFrom } from "@/lib/onboarding/quick-start";
import { PersonTurn, ThinkingTurn } from "./start-quick-chat";
import styles from "./start-quick-setup.module.css";

/** A member's questions when the address does not carry them: name, role, first task. */
const MEMBER_SEGMENTS = 3;

/** How many questions the conversation in the address has, and which one it is on. */
function useShape(conversation: "quick" | "member"): { total: number; index: number } {
  const search = useSearchParams();
  if (conversation === "quick") {
    const step = quickStepFrom(search.get("start-step"));
    return { total: QUICK_STEPS.length, index: step === null ? 0 : QUICK_STEPS.indexOf(step) };
  }
  const plan = memberPlanFrom(search.get("start-plan"));
  const step = memberStepFrom(search.get("start-step"));
  if (plan === null) return { total: MEMBER_SEGMENTS, index: 0 };
  return { total: plan.length, index: step === null ? 0 : Math.max(0, plan.indexOf(step)) };
}

/**
 * A setup conversation while it loads, in its own layout: the same bar,
 * segments filled to the step in the address, the last exchange and the dock.
 * The organization's start reloads after the company is created and after a
 * language change, so this is what stands between two turns; anything shaped
 * differently would read as the page changing under the person.
 */
export function StartQuickSkeleton({ conversation }: { conversation: "quick" | "member" }) {
  const t = useTranslations("states");
  const { appName } = useBranding();
  const { total, index } = useShape(conversation);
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
        <div className={styles.progress}>
          <Skeleton className="h-3.5 w-24" />
          <span className={styles.segments}>
            {Array.from({ length: total }, (_, position) => (
              <span key={position} data-state={position < index ? "done" : undefined} />
            ))}
          </span>
        </div>
        <Skeleton className="h-3.5 w-24 justify-self-end" />
      </div>
      <div className={styles.scroller} aria-hidden>
        {index > 0 ? (
          // Between two turns - after the company is created, after a language
          // change - the conversation stands where it will resume: the last
          // answer at the top and the agent typing under it, with nothing in
          // the dock yet. The same turns, still, so the swap does not show.
          <div className={styles.thread} data-still data-resumed>
            <PersonTurn answer={undefined} fresh={false} />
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
        <div className={styles.dockViewport}>
          {index === 0 && (
            <div className="mx-auto max-w-3xl">
              <Skeleton className="h-14 w-full rounded-3xl" />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

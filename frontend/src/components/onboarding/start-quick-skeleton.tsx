"use client";

import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { ArrowUpRight } from "lucide-react";
import { BrandMark } from "@/components/branding/brand-mark";
import { useBranding } from "@/components/branding/branding-provider";
import { Skeleton } from "@/components/ui/skeleton";
import { FIRST_RUN_STEPS, firstRunViewFrom } from "@/lib/onboarding/first-run";
import { memberPlanFrom, memberStepFrom } from "@/lib/onboarding/member-start";
import { IdleComposer, ThinkingTurn } from "./start-quick-chat";
import first from "./first-run.module.css";
import styles from "./start-quick-setup.module.css";

/** A member's questions when the address does not carry them: name, role, first task. */
const MEMBER_SEGMENTS = 3;

/** How many questions a member's conversation in the address has, and which one it is on. */
function useMemberShape(): { total: number; index: number } {
  const search = useSearchParams();
  const plan = memberPlanFrom(search.get("start-plan"));
  const step = memberStepFrom(search.get("start-step"));
  if (plan === null) return { total: MEMBER_SEGMENTS, index: 0 };
  return { total: plan.length, index: step === null ? 0 : Math.max(0, plan.indexOf(step)) };
}

/**
 * A first run while it loads, in its own layout: whoever sets AgenticOS up has
 * the bar and three cards, a member the last exchange and the composer.
 */
export function StartQuickSkeleton({ conversation }: { conversation: "quick" | "member" }) {
  const t = useTranslations("states");
  const { appName } = useBranding();
  const quick = useTranslations("start.quick");
  const search = useSearchParams();
  const member = useMemberShape();
  const setup = conversation === "quick";
  const view = firstRunViewFrom(search.get("start-step"));
  // The view a page opened on "connect" or "result" really starts from.
  const index = setup ? (view === "task" || view === "result" ? 2 : 0) : member.index;
  const total = setup ? FIRST_RUN_STEPS.length : member.total;
  return (
    <div
      role="status"
      aria-label={t("loading")}
      aria-busy="true"
      data-onboarding-skeleton={conversation}
      className={setup ? first.shell : styles.shell}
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
              <span
                key={position}
                data-state={position < index ? "done" : position === index ? "current" : undefined}
              />
            ))}
          </span>
        </div>
        <span className={styles.openApp}>
          <span>{quick("openApp")}</span>
          <ArrowUpRight className="size-4" aria-hidden />
        </span>
      </div>
      {/* The frame's grid has a row for a notice under the bar; without it
          here the dock would rise into the thread's row, at the top. */}
      <div className={styles.notice} />
      {setup ? (
        <div className={first.scroller} aria-hidden>
          <div className={first.step} data-wide>
            <Skeleton className="h-8 w-full max-w-md" />
            <Skeleton className="mt-3 mb-7 h-4 w-2/3 max-w-sm" />
            <div className={first.cards}>
              {[0, 1, 2].map((card) => (
                <Skeleton key={card} className="h-28 rounded-[1.25rem] sm:h-52" />
              ))}
            </div>
          </div>
        </div>
      ) : (
        <>
          <div className={styles.scroller} aria-hidden>
            <div className={styles.thread} data-still data-resumed={index > 0 || undefined}>
              {index > 0 ? (
                <ThinkingTurn />
              ) : (
                <div className="grid gap-2">
                  <div className="flex items-center gap-2">
                    <Skeleton className="size-9 rounded-full" />
                    <Skeleton className="h-3.5 w-20" />
                  </div>
                  <Skeleton className="h-4 w-full max-w-lg" />
                  <Skeleton className="h-4 w-2/3 max-w-sm" />
                </div>
              )}
            </div>
          </div>
          <div className={styles.dock} aria-hidden>
            <div className={styles.dockContent}>
              <IdleComposer text={quick("composer.waiting")} />
            </div>
          </div>
        </>
      )}
    </div>
  );
}

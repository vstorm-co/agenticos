"use client";

import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { BrandMark } from "@/components/branding/brand-mark";
import { useBranding } from "@/components/branding/branding-provider";
import { Skeleton } from "@/components/ui/skeleton";
import { QUICK_STEPS, quickStepFrom } from "@/lib/onboarding/quick-start";
import styles from "./start-quick-setup.module.css";

/**
 * The setup conversation while it loads, in its own layout: the same bar,
 * segments filled to the step in the address, the last exchange and the dock.
 * The organization's start reloads after the company is created and after a
 * language change, so this is what stands between two turns; anything shaped
 * differently would read as the page changing under the person.
 */
export function StartQuickSkeleton() {
  const t = useTranslations("states");
  const { appName } = useBranding();
  const search = useSearchParams();
  const step = quickStepFrom(search.get("start-step"));
  const index = step === null ? 0 : QUICK_STEPS.indexOf(step);
  return (
    <div
      role="status"
      aria-label={t("loading")}
      aria-busy="true"
      data-onboarding-skeleton="quick"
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
            {QUICK_STEPS.map((item, position) => (
              <span key={item} data-state={position < index ? "done" : undefined} />
            ))}
          </span>
        </div>
        <Skeleton className="h-3.5 w-24 justify-self-end" />
      </div>
      <div className={styles.scroller} aria-hidden>
        <div className={styles.thread}>
          <div className="grid gap-2">
            <div className="flex items-center gap-2">
              <Skeleton className="size-9 rounded-full" />
              <Skeleton className="h-3.5 w-20" />
            </div>
            <Skeleton className="h-4 w-full max-w-lg" />
            <Skeleton className="h-4 w-2/3 max-w-sm" />
          </div>
          {index > 0 && (
            <div className="grid justify-items-end gap-2">
              <div className="flex flex-row-reverse items-center gap-2">
                <Skeleton className="size-7 rounded-full" />
                <Skeleton className="h-3.5 w-10" />
              </div>
              <Skeleton className="h-10 w-36 rounded-2xl" />
            </div>
          )}
        </div>
      </div>
      <div className={styles.dock} aria-hidden>
        <div className="mx-auto max-w-3xl">
          <Skeleton className="h-14 w-full rounded-3xl" />
        </div>
      </div>
    </div>
  );
}

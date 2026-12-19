"use client";

import { useTranslations } from "next-intl";
import type { QuickStep } from "@/lib/onboarding/quick-start";
import styles from "./start-quick-setup.module.css";

/**
 * An answered question as the agent asked it, its hint included: the thread
 * that stood while it was the current question, the loading view between two
 * turns and the resumed conversation all draw it alike, so nothing moves when
 * one replaces the other.
 */
export function AskedQuestion({ step, greeting }: { step: QuickStep; greeting?: string }) {
  const t = useTranslations("start.quick");
  return (
    <>
      {greeting && <p>{greeting}</p>}
      <p className={styles.question}>{t(`chat.${step}`)}</p>
      {step !== "task" && <p className={styles.hint}>{t(`${step}.hint`)}</p>}
    </>
  );
}

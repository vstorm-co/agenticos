"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ArrowUpRight } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui";
import { useModelProfiles } from "@/hooks/use-model-providers";
import { useOrganizations } from "@/hooks/use-organizations";
import type { Onboarding } from "@/lib/onboarding-api";
import {
  QUICK_CHAPTERS,
  quickChapterOf,
  quickStepFrom,
  type QuickChapter,
  type QuickStep,
} from "@/lib/onboarding/quick-start";
import { setUrlParam } from "@/lib/utils";
import {
  AgentTurn,
  Answers,
  ConversationFrame,
  Replies,
  useConversation,
} from "./start-quick-chat";
import { ChangeProgress, StartQuickSetup, useAnswer, useQuickSteps } from "./start-quick-setup";
import styles from "./start-quick-setup.module.css";

/**
 * A finished setup, opened again: what was chosen, chapter by chapter, and
 * each answer changed in the conversation on its own. The address keeps the
 * question being changed (`start-step` with `change`), so a reload - the
 * language reloads the page - comes back to it or to the summary.
 */
export function StartQuickReview({ data, notice }: { data: Onboarding; notice?: ReactNode }) {
  const search = useSearchParams();
  const [changing, setChanging] = useState<QuickStep | null>(() =>
    search.has("change") ? quickStepFrom(search.get("start-step")) : null,
  );
  function change(step: QuickStep | null) {
    setUrlParam("start-step", step === null ? null : `quick.${step}`);
    setUrlParam("change", step === null ? null : "1");
    setChanging(step);
  }
  if (changing !== null)
    return (
      <StartQuickSetup
        key={changing}
        data={data}
        notice={notice}
        change={{ step: changing, onDone: () => change(null) }}
      />
    );
  return <StartQuickSummary notice={notice} onChange={change} />;
}

function StartQuickSummary({
  notice,
  onChange,
}: {
  notice?: ReactNode;
  onChange: (step: QuickStep) => void;
}) {
  const t = useTranslations("start.quick");
  const conversation = useConversation(false);
  const { activeOrg } = useOrganizations();
  // A company is settled by its organization; whom the deployment is for is
  // offered to change only to an owner without one. The first task is
  // something to try, not a setting to change.
  const hasCompany = activeOrg?.is_personal === false;
  const steps = useQuickSteps({ askName: true, personal: !hasCompany }).filter(
    (step) => step !== "task" && (step !== "usage" || !hasCompany),
  );
  // Setup can be finished with no model, and then nothing answers: the
  // summary says what is left, and who has to do it.
  const { profiles, loaded } = useModelProfiles();
  const noModel = loaded && profiles.length === 0;
  const intro = !noModel
    ? "summary.intro"
    : steps.includes("ai")
      ? "summary.noAi"
      : "summary.waitForAi";
  const chapters = (Object.keys(QUICK_CHAPTERS) as QuickChapter[]).filter((chapter) =>
    steps.some((step) => quickChapterOf(step) === chapter),
  );
  return (
    <ConversationFrame
      title={t("summary.title")}
      progress={<ChangeProgress label={t(noModel ? "summary.unfinished" : "summary.done")} />}
      conversation={conversation}
      notice={notice}
      history={null}
    >
      <AgentTurn>
        <p className={styles.question}>{t(intro)}</p>
        <div className={styles.summary} data-start-summary>
          {chapters.map((chapter) => (
            <section key={chapter} aria-labelledby={`summary-${chapter}`}>
              <h2 id={`summary-${chapter}`} className={styles.summaryChapter}>
                {t(`chapters.${chapter}`)}
              </h2>
              <ul className={styles.summaryRows}>
                {steps
                  .filter((step) => quickChapterOf(step) === chapter)
                  .map((step) => (
                    <SummaryRow key={step} step={step} onChange={() => onChange(step)} />
                  ))}
              </ul>
            </section>
          ))}
        </div>
      </AgentTurn>
      <Answers>
        <Replies>
          <Button asChild size="sm">
            <Link href="/chat">
              {t("summary.openApp")}
              <ArrowUpRight className="size-4" aria-hidden />
            </Link>
          </Button>
        </Replies>
      </Answers>
    </ConversationFrame>
  );
}

function SummaryRow({ step, onChange }: { step: QuickStep; onChange: () => void }) {
  const t = useTranslations("start.quick");
  const answer = useAnswer(step);
  const name = t(`steps.${step}`);
  return (
    <li className={styles.summaryRow}>
      <span className={styles.summaryName}>{name}</span>
      <span className={styles.summaryAnswer} data-unset={answer === null || undefined}>
        {answer === undefined ? "…" : (answer ?? t("summary.notSet"))}
      </span>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        aria-label={`${t("summary.change")}: ${name}`}
        onClick={onChange}
      >
        {t("summary.change")}
      </Button>
    </li>
  );
}

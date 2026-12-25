"use client";

import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { ArrowUp, CheckCircle2, FileText, Globe, ListChecks, type LucideIcon } from "lucide-react";

import { Button } from "@/components/ui";
import type { FinishedSetup } from "@/hooks/use-finish-setup";
import { getErrorMessage } from "@/lib/api-error";
import { uploadFile } from "@/lib/file-api";
import { useRouter } from "@/lib/locale-navigation";
import { firstChat } from "@/lib/onboarding-api";
import { FIRST_TASKS, type FirstTask } from "@/lib/onboarding/first-run";
import { cn } from "@/lib/utils";

import type { SentTask } from "./first-run-result";
import { StepTitle } from "./first-run-title";
import styles from "./first-run.module.css";

const ICONS: Record<FirstTask, LucideIcon> = {
  compare: FileText,
  research: Globe,
  plan: ListChecks,
};

/**
 * Step 3: something worth doing, sent to the agent for real. The examples are
 * files and questions of the reader's language; their own files or words do as well.
 */
export function FirstTaskStep({
  connected,
  ready,
  prepare,
  onSent,
}: {
  /** What was just connected, such as ChatGPT; null when the page opened here. */
  connected: string | null;
  ready: boolean;
  prepare: () => Promise<FinishedSetup>;
  onSent: (task: SentTask) => void;
}) {
  const t = useTranslations("start.first.task");
  const errors = useTranslations("errors");
  const router = useRouter();
  const picker = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<FirstTask | "own" | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [words, setWords] = useState("");
  // Finished as the step opens, not when a task is picked: somebody who leaves
  // from here has set the platform up, and is not asked to do it again.
  const finishNow = useEffectEvent(() => {
    prepare().catch((error: unknown) => setFailure(getErrorMessage(error, errors)));
  });
  useEffect(() => {
    if (ready) finishNow();
  }, [ready]);

  const send = async (from: FirstTask | "own", text: string, files: File[] = []) => {
    setBusy(from);
    setFailure(null);
    try {
      const { agentId, closedSignup } = await prepare();
      if (agentId === null) {
        router.push(firstChat());
        return;
      }
      const uploaded = await Promise.all(files.map((file) => uploadFile(file, agentId)));
      onSent({ agentId, closedSignup, prompt: { id: 1, text, files: uploaded } });
    } catch (error) {
      setFailure(getErrorMessage(error, errors));
      setBusy(null);
    }
  };
  const examples = () =>
    (["a", "b"] as const).map(
      (offer) =>
        new File([t(`compare.files.${offer}.text`)], t(`compare.files.${offer}.name`), {
          type: "text/plain",
        }),
    );
  const waiting = busy !== null || !ready;
  return (
    <div>
      {connected && (
        <p className={styles.connected} role="status">
          <CheckCircle2 aria-hidden />
          {t("connected", { name: connected })}
        </p>
      )}
      <StepTitle title={t("ask")} hint={t("hint")} />
      <ul className={styles.cards}>
        {FIRST_TASKS.map((task) => {
          const Icon = ICONS[task];
          return (
            <li key={task} className={styles.card} data-static>
              <span className={styles.mark}>
                <Icon aria-hidden />
              </span>
              <span className={styles.cardText}>
                <h3 className={styles.cardTitle}>{t(`${task}.title`)}</h3>
                <span className={styles.cardHint}>{t(`${task}.hint`)}</span>
              </span>
              <span className={styles.cardActions}>
                {task === "compare" ? (
                  <>
                    <Button
                      type="button"
                      size="sm"
                      loading={busy === "compare"}
                      disabled={waiting}
                      onClick={() => void send("compare", t("compare.prompt"), examples())}
                    >
                      {t("compare.examples")}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={waiting}
                      onClick={() => picker.current?.click()}
                    >
                      {t("compare.choose")}
                    </Button>
                  </>
                ) : (
                  <Button
                    type="button"
                    size="sm"
                    aria-label={`${t("try")}: ${t(`${task}.title`)}`}
                    loading={busy === task}
                    disabled={waiting}
                    onClick={() => void send(task, t(`${task}.prompt`))}
                  >
                    {t("try")}
                  </Button>
                )}
              </span>
            </li>
          );
        })}
      </ul>
      <input
        ref={picker}
        type="file"
        multiple
        hidden
        aria-label={t("compare.choose")}
        accept=".pdf,.docx,.xlsx,.csv,.txt,.md"
        onChange={(event) => {
          const files = [...(event.target.files ?? [])];
          event.target.value = "";
          if (files.length > 0) void send("compare", t("compare.prompt"), files);
        }}
      />
      {failure && (
        <p role="alert" className="text-destructive mt-4 text-sm">
          {failure}
        </p>
      )}
      <form
        className={cn("panel composer-box", styles.own)}
        onSubmit={(event) => {
          event.preventDefault();
          if (words.trim() !== "" && !waiting) void send("own", words.trim());
        }}
      >
        <input
          value={words}
          aria-label={t("own")}
          placeholder={t("own")}
          disabled={busy !== null}
          onChange={(event) => setWords(event.target.value)}
        />
        <Button
          type="submit"
          size="icon-sm"
          className="rounded-full"
          aria-label={t("send")}
          loading={busy === "own"}
          disabled={waiting || words.trim() === ""}
        >
          <ArrowUp aria-hidden />
        </Button>
      </form>
    </div>
  );
}

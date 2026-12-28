"use client";

import { Fragment, useCallback, useEffect, useId, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import {
  ArrowUp,
  Check,
  LayoutDashboard,
  MessagesSquare,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import { useChooseLocale } from "@/hooks/use-choose-locale";
import { useConsoleExperience } from "@/hooks/use-console-experience";
import { getLocaleFlag, getLocaleLabel } from "@/i18n";
import { getErrorMessage } from "@/lib/api-error";
import { locales, type Locale } from "@/lib/locales";
import { roleNavigation, type QuickRole } from "@/lib/onboarding/quick-start";
import { cn } from "@/lib/utils";
import {
  AgentTurn,
  Answers,
  Choices,
  Composer,
  PersonTurn,
  ThinkingTurn,
  useNumberKeys,
  type ChoiceOption,
  type Sent,
} from "./start-quick-chat";
import styles from "./start-quick-setup.module.css";

/**
 * Answers the setup conversations share: a typed answer the agent checks, the
 * language, the role and the first task. The owner's and the member's
 * conversations ask some of the same questions and must answer them alike.
 */

const ROLE_ICONS: Record<QuickRole, LucideIcon> = {
  use: MessagesSquare,
  build: Wrench,
  administer: LayoutDashboard,
};
/** How much of a refused answer the thread shows back. */
const ECHO_LIMIT = 140;

/** The languages the number keys reach: a key is one digit, so 1 to 9 and no further. */
const KEYED_LOCALES = locales.slice(0, 9);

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

export type TypedCheck = { ok: true; value: string } | { ok: false; reply: string };

/**
 * A free-text answer, typed into the chat's own composer.
 *
 * An answer that cannot be right never leaves the page: it is sent as the
 * person's message and the agent says what is wrong and asks again, as a person
 * would. The server's refusal of a plausible answer arrives the same way.
 */
export function TypedAnswer({
  copy,
  autoComplete,
  max,
  check,
  save,
  onSent,
  onDone,
  multiline = false,
  onSkip,
}: {
  copy: {
    label: string;
    placeholder: string;
    send: string;
    enter: string;
    count: (count: number) => string;
    /** The agent's reply when the server refuses the answer. */
    refused: (reason: string) => string;
  };
  autoComplete: string;
  /** The longest answer the server takes; the composer counts down near it. */
  max: number;
  check: (text: string) => TypedCheck;
  /** Keeps the answer; whatever it throws becomes the agent's reply. */
  save: (value: string) => Promise<void>;
  onSent: Sent;
  onDone: () => void;
  /** A few sentences rather than a name: Enter sends, Shift+Enter starts a new line. */
  multiline?: boolean;
  /** Offered when the question may go unanswered; the thread shows it as skipped. */
  onSkip?: () => void;
}) {
  const errors = useTranslations("errors");
  const quick = useTranslations("start.quick");
  const [text, setText] = useState("");
  const [attempts, setAttempts] = useState<Attempt[]>([]);
  const [pending, setPending] = useState<string | null>(null);
  const input = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null);
  const id = useId();
  const length = [...text.trim()].length;
  // The composer arrives once the question is written, after this mounts:
  // it takes the keyboard as it appears, and again after each refused attempt.
  const field = useCallback((element: HTMLInputElement | HTMLTextAreaElement | null) => {
    input.current = element;
    if (element && !touchKeyboard()) element.focus({ preventScroll: true });
  }, []);
  useEffect(() => {
    if (pending === null && !touchKeyboard()) input.current?.focus({ preventScroll: true });
  }, [attempts.length, pending]);
  const refuse = (answer: string, reply: string) => {
    setAttempts((previous) => [...previous, { id: previous.length, text: answer, reply }]);
    onSent();
  };
  async function submit(event?: React.FormEvent) {
    event?.preventDefault();
    if (pending !== null || !text.trim()) return;
    const checked = check(text);
    setText("");
    if (!checked.ok) {
      refuse(text, checked.reply);
      return;
    }
    setPending(checked.value);
    onSent(true);
    try {
      await save(checked.value);
      onDone();
    } catch (failure) {
      setPending(null);
      refuse(checked.value, copy.refused(getErrorMessage(failure, errors)));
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
      <Composer>
        <form onSubmit={submit} noValidate>
          <div className={cn("panel composer-box", styles.composer)}>
            <label htmlFor={`${id}-answer`} className="sr-only">
              {copy.label}
            </label>
            {multiline ? (
              <textarea
                ref={field}
                id={`${id}-answer`}
                className={cn(styles.composerInput, styles.composerArea)}
                rows={1}
                enterKeyHint="send"
                value={text}
                placeholder={copy.placeholder}
                aria-describedby={`${id}-hint`}
                disabled={pending !== null}
                onChange={(event) => setText(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing)
                    return;
                  event.preventDefault();
                  void submit();
                }}
              />
            ) : (
              <input
                ref={field}
                id={`${id}-answer`}
                className={styles.composerInput}
                autoComplete={autoComplete}
                enterKeyHint="send"
                value={text}
                placeholder={copy.placeholder}
                aria-describedby={`${id}-hint`}
                disabled={pending !== null}
                onChange={(event) => setText(event.target.value)}
              />
            )}
            <button
              type="submit"
              className={styles.send}
              aria-label={copy.send}
              title={copy.send}
              disabled={pending !== null || !text.trim()}
            >
              <ArrowUp className="size-4 stroke-[2.5]" aria-hidden />
            </button>
          </div>
          <div className={styles.dockHint}>
            <p id={`${id}-hint`}>
              <span>{copy.enter}</span>
              {length > max - 28 && (
                <span data-over={length > max || undefined}>{copy.count(length)}</span>
              )}
            </p>
            {onSkip && (
              <button
                type="button"
                className={styles.skip}
                disabled={pending !== null}
                onClick={onSkip}
              >
                {quick("skipQuestion")}
              </button>
            )}
          </div>
        </form>
      </Composer>
    </>
  );
}

/**
 * The language, one tap. Choosing another one reloads the page in it; the
 * person's answer and the agent's typing stay on screen until it does, and the
 * conversation carries on from the next question in the new language, which
 * `onLeave` writes into the address before the page goes.
 */
export function LanguageStep({
  onLeave,
  onDone,
}: {
  onLeave: (answer: string) => void;
  onDone: () => void;
}) {
  const t = useTranslations("start.quick.language");
  const quick = useTranslations("start.quick");
  const locale = useLocale();
  const chooseLocale = useChooseLocale();
  // Each language under its own name, and under the one the page is in, so a
  // reader finds theirs whichever of the two they look for.
  const names = new Intl.DisplayNames([locale], { type: "language" });
  const pick = (target: Locale) => {
    if (target === locale) {
      chooseLocale(target, { navigate: false });
      onDone();
      return;
    }
    onLeave(`${getLocaleFlag(target)} ${getLocaleLabel(target)}`);
    chooseLocale(target);
  };
  useNumberKeys(KEYED_LOCALES, pick);
  return (
    <Answers>
      <div className={`panel composer-box ${styles.languagePanel}`}>
        <ul className={styles.languages} aria-label={t("label")}>
          {locales.map((option, index) => {
            const native = getLocaleLabel(option);
            const local = names.of(option);
            const translated =
              local && local.toLocaleLowerCase(locale) !== native.toLocaleLowerCase(option)
                ? local.charAt(0).toLocaleUpperCase(locale) + local.slice(1)
                : null;
            return (
              <li key={option}>
                <button
                  type="button"
                  className={styles.language}
                  aria-pressed={option === locale}
                  aria-keyshortcuts={index < KEYED_LOCALES.length ? String(index + 1) : undefined}
                  onClick={() => pick(option)}
                >
                  <span className={styles.flag} aria-hidden>
                    {getLocaleFlag(option)}
                  </span>
                  <span className={styles.languageText}>
                    <span className={styles.languageName} lang={option}>
                      {native}
                    </span>
                    {translated && <span className={styles.languageHint}>{translated}</span>}
                  </span>
                  {option === locale && <Check className={styles.languageCheck} aria-hidden />}
                </button>
              </li>
            );
          })}
        </ul>
        <p className={styles.keysHint} aria-hidden>
          {quick("keys", { last: KEYED_LOCALES.length })}
        </p>
      </div>
    </Answers>
  );
}

/** What the person will mostly do, among `roles`, which sets their sidebar. */
export function RoleStep({ roles, onDone }: { roles: readonly QuickRole[]; onDone: () => void }) {
  const t = useTranslations("start.quick");
  const errors = useTranslations("errors");
  const experience = useConsoleExperience();
  const presentation = experience.data?.presentation;
  const [busy, setBusy] = useState<QuickRole | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const options: ChoiceOption<QuickRole>[] = roles.map((role) => ({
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
      <Answers>
        <Choices
          label={t("role.label")}
          options={options}
          busy={busy}
          waiting={!presentation}
          onChoose={(role) => void choose(role)}
        />
      </Answers>
    </>
  );
}

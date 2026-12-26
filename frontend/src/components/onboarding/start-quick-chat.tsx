"use client";

import {
  createContext,
  forwardRef,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { createPortal } from "react-dom";
import Link from "next/link";
import { useTranslations } from "next-intl";
import {
  ArrowRight,
  ArrowUp,
  ArrowUpRight,
  Check,
  LoaderCircle,
  type LucideIcon,
} from "lucide-react";
import { BrandMark } from "@/components/branding/brand-mark";
import { useBranding } from "@/components/branding/branding-provider";
import { YouFace } from "@/components/chat/you-face";
import { AvatarFace } from "@/components/ui/avatar-face";
import { Skeleton } from "@/components/ui/skeleton";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import styles from "./start-quick-setup.module.css";

/**
 * The pieces the setup conversation is made of, drawn as `/chat` draws a
 * transcript: the agent's turns at the column's width under its face and name,
 * the person's on the right in a tinted panel, and the current question's
 * options under it in the thread. The dock under the thread holds the composer
 * at one size throughout, as the chat does: a question answered in words types
 * into it, and any other leaves it waiting.
 */

/** How long the agent "types" before a question: long enough to read as a reply. */
const THINKING_MS = 650;

/**
 * The conversation's pace: whether the agent is typing its next question, the
 * answer a reload is about to carry away, and the count of sent turns that
 * moves the scroll anchor. A conversation the page opens in the middle of
 * starts with the agent typing.
 */
export function useConversation(resumed: boolean) {
  const reducedMotion = useReducedMotion();
  const phone = usePhoneLayout();
  const [restored] = useState(takeReload);
  const [paused, setThinking] = useState(resumed && !restored);
  const thinking = paused && !phone;
  const [turn, setTurn] = useState(0);
  const [leaving, setLeaving] = useState<string | null>(null);
  const [ahead, setAhead] = useState(false);
  useEffect(() => {
    if (!thinking) return;
    const timer = window.setTimeout(() => setThinking(false), reducedMotion ? 0 : THINKING_MS);
    return () => window.clearTimeout(timer);
  }, [thinking, reducedMotion]);
  const sent = useCallback<Sent>((advancing = false) => {
    setAhead(advancing);
    setTurn((count) => count + 1);
  }, []);
  return {
    turn,
    thinking,
    phone,
    leaving,
    reducedMotion,
    /** The page was reloaded: its question is shown as it was, not typed again. */
    restored,
    /**
     * An accepted answer is on its way: the progress moves on with the scroll,
     * rather than once it is saved.
     */
    ahead,
    /** The person's message is in the thread; the scroll anchors on it. */
    sent,
    /** The question is answered and the agent types the next one. */
    next: () => {
      setThinking(!phone);
      sent();
    },
    /** The answer leaves with the page, which reloads to apply it. */
    leave: (answer: string) => {
      setLeaving(answer);
      sent(true);
    },
  };
}
export type Conversation = ReturnType<typeof useConversation>;

/**
 * The person's message is in the thread. `advancing` marks an answer that was
 * accepted and is being saved; a refused one, or an aside within the question,
 * leaves the progress where it is.
 */
export type Sent = (advancing?: boolean) => void;

/** Whether this document's first conversation has already read the reload. */
let reloadTaken = false;

/**
 * True once per document, for the first conversation on a page the browser
 * reloaded. A reload is the person looking again at the question they were
 * on: typing it out again, with the dock growing under it, replayed the whole
 * turn on every refresh. Arriving another way - after choosing a language or
 * creating the company - still continues the conversation with the agent
 * typing, and a later conversation in the same document types as usual.
 */
function takeReload(): boolean {
  if (reloadTaken || typeof performance === "undefined") return false;
  reloadTaken = true;
  // Read by shape: not every engine that renders this exposes the
  // PerformanceNavigationTiming constructor.
  const [entry] = performance.getEntriesByType("navigation");
  return entry !== undefined && "type" in entry && entry.type === "reload";
}

/**
 * The page a setup conversation fills: the bar with its progress, the thread
 * and the dock. `history` holds the questions already answered; `children` the
 * current one and whatever answers it, shown once the agent stops typing.
 */
export function ConversationFrame({
  title,
  progress,
  conversation,
  history,
  notice,
  children,
}: {
  title: string;
  progress: ReactNode;
  conversation: Conversation;
  history: ReactNode;
  /**
   * Something about the account rather than this conversation, such as an
   * invitation to accept. It gets a row of its own under the top bar: above the
   * frame it would push the dock off a screen the frame exactly fills.
   */
  notice?: ReactNode;
  children: ReactNode;
}) {
  const t = useTranslations("start.quick");
  const [composer, setComposer] = useState<HTMLDivElement | null>(null);
  const [typing, setTyping] = useState(0);
  // On phones, reveal the question and its answers in one layout pass.
  const instant = conversation.phone || (conversation.restored && conversation.turn === 0);
  const gate = useMemo(
    () => ({
      instant,
      begin: () => {
        setTyping((count) => count + 1);
        let ended = false;
        return () => {
          if (ended) return;
          ended = true;
          setTyping((count) => count - 1);
        };
      },
    }),
    [instant],
  );
  const { scroller, thread } = useFollowingScroll(conversation.turn, !conversation.reducedMotion);
  // While the agent's question is still being typed its answers wait, so they
  // never arrive before the question they answer.
  const writing = typing > 0;
  const waiting = conversation.thinking || conversation.leaving !== null || writing;
  return (
    <div className={styles.shell}>
      <h1 className="sr-only">{title}</h1>
      <SetupTopBar progress={progress} />
      <div className={styles.notice}>{notice}</div>
      <div ref={scroller} className={styles.scroller}>
        <div
          ref={thread}
          className={styles.thread}
          role="log"
          aria-label={t("conversation")}
          // Opened mid-way, the agent's first typing turn continues the
          // loading view, which already showed it, rather than rising again.
          data-still={(conversation.turn === 0 && (conversation.thinking || instant)) || undefined}
        >
          {history}
          {conversation.leaving !== null ? (
            <>
              <PersonTurn answer={conversation.leaving} />
              <ThinkingTurn />
            </>
          ) : conversation.thinking ? (
            <ThinkingTurn />
          ) : (
            <TypingGate.Provider value={gate}>
              <Writing.Provider value={writing}>
                <ComposerTarget.Provider value={writing ? null : composer}>
                  {children}
                </ComposerTarget.Provider>
              </Writing.Provider>
            </TypingGate.Provider>
          )}
        </div>
      </div>
      <div className={styles.dock}>
        <div className={styles.dockContent}>
          <div ref={setComposer} className={styles.composerSlot} />
          <IdleComposer text={t(waiting ? "composer.waiting" : "composer.choose")} />
        </div>
      </div>
    </div>
  );
}

/** The bar over a first run: the product, where the person is, and the way into the app. */
export function SetupTopBar({
  progress,
  language,
}: {
  progress: ReactNode;
  /** The language menu, where the first run does not ask for one. */
  language?: ReactNode;
}) {
  const t = useTranslations("start.quick");
  const { appName } = useBranding();
  return (
    <header className={styles.topbar}>
      <Link href="/chat" className={styles.brand}>
        <BrandMark size={28} />
        <span>{appName}</span>
      </Link>
      {progress}
      <div className={styles.topActions}>
        {language}
        <Link href="/chat" className={styles.openApp}>
          <span>{t("openApp")}</span>
          <ArrowUpRight className="size-4" aria-hidden />
        </Link>
      </div>
    </header>
  );
}

/**
 * Where the conversation is, as a segment per question and the current one's
 * name. With `chapter`, the segments fall into its groups, a little apart, and
 * the label leads with the current chapter's name.
 */
export function StepProgress<T extends string>({
  steps,
  step,
  name,
  chapter,
  ahead = null,
}: {
  steps: readonly T[];
  step: T;
  name: (step: T) => string;
  chapter?: (step: T) => string;
  /** The answer to `step` is accepted and saving: this question, next, is shown already. */
  ahead?: T | null;
}) {
  const t = useTranslations("start.quick");
  const shown = ahead !== null && steps.includes(ahead) ? ahead : step;
  const index = steps.indexOf(shown);
  return (
    <div
      className={styles.progress}
      role="progressbar"
      aria-label={t("progress")}
      aria-valuemin={1}
      aria-valuemax={steps.length}
      aria-valuenow={index + 1}
      aria-valuetext={t("progressValue", {
        step: index + 1,
        total: steps.length,
        name: chapter ? `${chapter(shown)} · ${name(shown)}` : name(shown),
      })}
    >
      <span className={styles.progressLabel} aria-hidden>
        {chapter ? `${chapter(shown)} · ${name(shown)}` : name(shown)}
        <span>
          {index + 1}/{steps.length}
        </span>
      </span>
      <span className={styles.segments} aria-hidden>
        {steps.map((item, position) => (
          <span
            key={item}
            data-state={position < index ? "done" : position === index ? "current" : undefined}
            data-chapter-start={
              (chapter && position > 0 && chapter(item) !== chapter(steps[position - 1]!)) ||
              undefined
            }
          />
        ))}
      </span>
    </div>
  );
}

/** A question already answered, and the person's answer to it. */
export function AnsweredTurn({
  answer,
  fresh,
  children,
}: {
  answer: ReactNode | null | undefined;
  fresh: boolean;
  /** The agent's side of the exchange. */
  children: ReactNode;
}) {
  return (
    <div className={styles.exchange}>
      <AgentTurn>{children}</AgentTurn>
      <PersonTurn answer={answer} fresh={fresh} />
    </div>
  );
}

/** Where a question answered in words puts its composer: the dock, under the thread. */
const ComposerTarget = createContext<HTMLElement | null>(null);

/**
 * Lets an agent's message that is still being typed hold the dock back: it
 * calls `begin` as it starts and the returned function once the last letter is
 * in. Outside a conversation there is no dock to hold, and nothing happens.
 */
export const TypingGate = createContext<{
  begin: () => () => void;
  /** Show the message whole at once: the page was reloaded on this question. */
  instant: boolean;
} | null>(null);

/** Whether the agent's current question is still being typed. */
const Writing = createContext(false);

/**
 * What follows the agent's question - its hint, the material under it - shown
 * once the question is written, so the agent never seems to say the second
 * thing before the first.
 */
export function AfterWriting({ children }: { children: ReactNode }) {
  return useContext(Writing) ? null : children;
}

/**
 * The current question's options, in the thread under it, shown once the
 * question is written.
 */
export function Answers({ children }: { children: ReactNode }) {
  return useContext(Writing) ? null : <div className={styles.answers}>{children}</div>;
}

/**
 * The composer of a question answered in words, put in the dock in place of the
 * waiting one once the question is written.
 */
export function Composer({ children }: { children: ReactNode }) {
  const target = useContext(ComposerTarget);
  return target ? createPortal(children, target) : null;
}

/**
 * The composer as it stands while no question is answered in words: the same
 * box and line under it, so the dock never changes size between questions,
 * with `text` saying why there is nothing to type.
 */
export function IdleComposer({ text }: { text: string }) {
  return (
    <div className={styles.idle} aria-hidden>
      <div className={`panel composer-box ${styles.composer}`}>
        <span className={styles.composerInput}>{text}</span>
        <span className={styles.send}>
          <ArrowUp className="size-4 stroke-[2.5]" />
        </span>
      </div>
      <div className={styles.dockHint} />
    </div>
  );
}

/**
 * One of the agent's turns. `continues` leaves out the face and name, as the
 * chat does for a second message in the same turn, and waits until the
 * question before it is written.
 */
export const AgentTurn = forwardRef<HTMLDivElement, { children: ReactNode; continues?: boolean }>(
  function AgentTurn({ children, continues = false }, ref) {
    const t = useTranslations("start.quick.chat");
    // A second message in the same turn waits for the first to be written.
    if (useContext(Writing) && continues) return null;
    return (
      <div ref={ref} className={styles.agent} data-continues={continues || undefined}>
        {!continues && (
          <div className={styles.speaker}>
            <span className={styles.agentFace} aria-hidden>
              <AvatarFace seed="agenticos" />
            </span>
            <span className={styles.name}>{t("agent")}</span>
          </div>
        )}
        <div className={styles.body}>{children}</div>
      </div>
    );
  },
);

/**
 * The person's turn. The latest one is where the scroll lifts the view to,
 * when the reply under it is short enough to leave it in sight.
 *
 * `answer` is `undefined` while what it says is still loading and `null` for a
 * question that was skipped.
 */
export function PersonTurn({
  answer,
  fresh = true,
}: {
  answer: ReactNode | null | undefined;
  /** Sent just now, so it slides in; an answer the page opened with does not. */
  fresh?: boolean;
}) {
  const t = useTranslations("start.quick.chat");
  const rail = useTranslations("chat.rail");
  return (
    <div className={styles.person} data-anchor data-fresh={fresh || undefined}>
      <div className={styles.speaker} data-end>
        <span className={styles.personFace} aria-hidden>
          <YouFace />
        </span>
        <span className={styles.name}>{rail("you")}</span>
      </div>
      {answer === undefined ? (
        <Skeleton className="h-10 w-40 rounded-2xl" />
      ) : (
        <p className={styles.bubble} data-skipped={answer === null || undefined}>
          {answer ?? t("skipped")}
        </p>
      )}
    </div>
  );
}

/** The agent writing its next turn: the chat's three dots under its face. */
export function ThinkingTurn() {
  const t = useTranslations("start.quick.chat");
  return (
    <AgentTurn>
      <span className={styles.thinking}>
        <span className="sr-only">{t("typing")}</span>
        <span className="typing-dots" aria-hidden>
          <i />
          <i />
          <i />
        </span>
      </span>
    </AgentTurn>
  );
}

/** Nothing to pick by number while an answer is saving or loading. */
const NO_OPTIONS: readonly never[] = [];

export interface ChoiceOption<T extends string> {
  id: T;
  title: string;
  hint?: string;
  icon?: LucideIcon;
}

/**
 * A question's answers as rows under it, each one tap away. Pressing a
 * row's number picks it too, unless a field has the keyboard.
 */
export function Choices<T extends string>({
  label,
  options,
  chosen = null,
  busy = null,
  waiting = false,
  header,
  onChoose,
}: {
  label: string;
  /** A setting the answer is given with, as the card's first row. */
  header?: ReactNode;
  options: readonly ChoiceOption<T>[];
  /** The answer already given, marked as it is. */
  chosen?: T | null;
  /** The answer being saved; every row waits for it. */
  busy?: T | null;
  /** What choosing needs has not loaded yet. */
  waiting?: boolean;
  onChoose: (id: T) => void;
}) {
  const t = useTranslations("start.quick");
  useNumberKeys(busy !== null || waiting ? NO_OPTIONS : options, (option) => onChoose(option.id));
  return (
    <div className={`panel composer-box ${styles.choices}`}>
      {header}
      <ul aria-label={label}>
        {options.map(({ id, title, hint, icon: Icon }, index) => (
          <li key={id}>
            <button
              type="button"
              className={styles.choice}
              aria-pressed={chosen === id}
              aria-busy={busy === id || undefined}
              aria-keyshortcuts={String(index + 1)}
              disabled={busy !== null || waiting}
              onClick={() => onChoose(id)}
            >
              <kbd className={styles.key} aria-hidden>
                {index + 1}
              </kbd>
              {Icon && <Icon className={styles.choiceIcon} aria-hidden />}
              <span className={styles.choiceText}>
                <span className={styles.choiceTitle}>{title}</span>
                {hint && <span className={styles.choiceHint}>{hint}</span>}
              </span>
              {busy === id ? (
                <LoaderCircle className={styles.spin} aria-hidden />
              ) : chosen === id ? (
                <Check className={styles.go} aria-hidden />
              ) : (
                <ArrowRight className={styles.go} data-hover aria-hidden />
              )}
            </button>
          </li>
        ))}
      </ul>
      <p className={styles.keysHint} aria-hidden>
        {t("keys", { last: options.length })}
      </p>
    </div>
  );
}

/**
 * Pressing 1 to 9 picks that item of `items`, unless a field has the keyboard
 * or a modifier is held. An empty list listens to nothing.
 */
export function useNumberKeys<T>(items: readonly T[], onPick: (item: T) => void) {
  const pick = useRef(onPick);
  useLayoutEffect(() => {
    pick.current = onPick;
  });
  useEffect(() => {
    if (items.length === 0) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey || event.repeat) return;
      const target = event.target;
      if (
        target instanceof HTMLElement &&
        (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
      )
        return;
      const item = items[Number.parseInt(event.key, 10) - 1];
      if (item === undefined) return;
      event.preventDefault();
      pick.current(item);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [items]);
}

/** Small answers beside the main ones: skip, go back, carry on. */
export function Replies({ children }: { children: ReactNode }) {
  return <div className={styles.replies}>{children}</div>;
}

/** Gap kept between the top of the thread's viewport and the person's answer at most. */
const ANCHOR_GAP_PX = 16;

/** How close to where it should rest the view counts as still following the conversation. */
const FOLLOW_SLACK_PX = 24;

/**
 * How long the view glides to the next answer. The browser's own smooth scroll
 * is over in a blink and cannot be timed, which read as a jump rather than a
 * scroll. The progress segments move over the same time on the same curve
 * (`.segments` in the stylesheet), so the two travel together.
 */
const GLIDE_MS = 700;

/** Closer than this the view keeps up at once: a letter typed, a line added. */
const GLIDE_FROM_PX = 48;

/** Slow out of the start and into the end, so the glide reads as one movement. */
function easeInOut(progress: number): number {
  return progress < 0.5 ? 4 * progress ** 3 : 1 - (-2 * progress + 2) ** 3 / 2;
}

/**
 * One exchange at a time, as the chat does.
 *
 * Before anything is sent the thread grows from the top and nothing moves. Once
 * the person answers, the view glides over `GLIDE_MS` to the end of the
 * thread, so the latest question and what answers it are in sight. The thread
 * gets room at its foot (`--follow-room`) so that, under a short reply, the
 * person's latest answer (`[data-anchor]`) rises to the top and the turns
 * before it scroll away above; a reply taller than the screen, such as the
 * subscriptions or the model catalog, is shown down to its end, where its
 * buttons are. Each `turn` moves the view once (gliding after the first, and
 * at once with `smooth` off); after that it holds the end as the reply is typed
 * and its options arrive or change, gliding when they move it far, until the
 * reader scrolls away, and again once they come back. A change of size during
 * the glide moves where it ends.
 * Returns the refs for the scrolling element and the thread.
 */
export function useFollowingScroll(turn: number, smooth: boolean) {
  const scroller = useRef<HTMLDivElement>(null);
  const thread = useRef<HTMLDivElement>(null);
  const first = useRef(true);
  // Outlives a turn: the answer sent and then saved are two turns a moment
  // apart, and the glide the first one started carries on through the second
  // rather than starting its curve again halfway.
  const motion = useRef({ frame: 0, target: 0 });
  useEffect(() => {
    const current = motion.current;
    return () => cancelAnimationFrame(current.frame);
  }, []);
  useLayoutEffect(() => {
    const scrolling = scroller.current;
    const content = thread.current;
    if (!scrolling || !content) return;
    // Carried over from the last turn: the room the thread already has.
    let room = Number.parseFloat(content.style.getPropertyValue("--follow-room")) || 0;
    const rest = () => {
      const anchors = content.querySelectorAll("[data-anchor]");
      const anchor = anchors.item(anchors.length - 1);
      if (!anchor) return Math.max(0, scrolling.scrollHeight - scrolling.clientHeight);
      const from = anchor.getBoundingClientRect().top;
      // What the thread holds from the answer down, without the room added
      // last time; the room makes up the rest of the screen under it.
      const below = content.getBoundingClientRect().bottom - room - from;
      const needed = Math.max(0, Math.ceil(scrolling.clientHeight - ANCHOR_GAP_PX - below));
      if (needed !== room) {
        room = needed;
        content.style.setProperty("--follow-room", `${room}px`);
      }
      // The thread's end at the view's foot: with the room under a short reply
      // that puts the answer at the top, and a taller reply is shown to its end.
      const top =
        content.getBoundingClientRect().bottom -
        scrolling.getBoundingClientRect().bottom +
        scrolling.scrollTop;
      return Math.min(
        Math.max(0, scrolling.scrollHeight - scrolling.clientHeight),
        Math.max(0, top),
      );
    };
    const current = motion.current;
    const glide = (top: number) => {
      current.target = top;
      const from = scrolling.scrollTop;
      const start = performance.now();
      const step = (now: number) => {
        const progress = Math.min(1, (now - start) / GLIDE_MS);
        scrolling.scrollTop = from + (current.target - from) * easeInOut(progress);
        current.frame = progress < 1 ? requestAnimationFrame(step) : 0;
      };
      current.frame = requestAnimationFrame(step);
    };
    const stop = () => {
      cancelAnimationFrame(current.frame);
      current.frame = 0;
    };
    const settle = (animate: boolean) => {
      const top = rest();
      const distance = Math.abs(scrolling.scrollTop - top);
      if (current.frame) current.target = top;
      else if (distance <= 1) return;
      else if (animate && distance > GLIDE_FROM_PX) glide(top);
      else scrolling.scrollTo({ top, behavior: "auto" });
    };
    // Before the first answer - and on a page opened mid-way - the view
    // settles at once; after it, it glides.
    const lively = smooth && !first.current;
    settle(lively);
    first.current = false;
    let following = true;
    // Only the reader's own wheel or swipe stops the following, and the glide
    // with it; reaching the resting place again, by any scroll, resumes it.
    const leave = () => {
      stop();
      following = false;
    };
    const onScroll = () => {
      if (Math.abs(scrolling.scrollTop - rest()) <= FOLLOW_SLACK_PX) following = true;
    };
    scrolling.addEventListener("wheel", leave, { passive: true });
    scrolling.addEventListener("touchmove", leave, { passive: true });
    scrolling.addEventListener("scroll", onScroll, { passive: true });
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => {
            if (following) settle(lively);
          });
    observer?.observe(content);
    observer?.observe(scrolling);
    return () => {
      observer?.disconnect();
      scrolling.removeEventListener("wheel", leave);
      scrolling.removeEventListener("touchmove", leave);
      scrolling.removeEventListener("scroll", onScroll);
    };
  }, [turn, smooth]);
  return { scroller, thread };
}

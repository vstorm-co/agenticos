"use client";

import {
  createContext,
  useContext,
  useEffect,
  useId,
  useMemo,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";
import Link from "next/link";

import { HeldRow, type HeldAnswer } from "@/components/runs/held-answer";
import { SwipeToDecide } from "@/components/ui/swipe-to-decide";
import { cn } from "@/lib/utils";

import styles from "./inbox-entry.module.css";

/** As long as the fold in `inbox-entry.module.css` takes. */
const FOLD_MS = 240;
/** A title this long may be cut in its one line, so the entry opens to all of it. */
const ONE_LINE = 34;

const OpenEntry = createContext<{ id: string | null; set: (id: string | null) => void } | null>(
  null,
);

/** The entries of one Inbox, of which one is open at a time. */
export function InboxEntries({ children }: { children: ReactNode }) {
  const [id, set] = useState<string | null>(null);
  const value = useMemo(() => ({ id, set }), [id]);
  return (
    <OpenEntry.Provider value={value}>
      <div className={styles.entries}>{children}</div>
    </OpenEntry.Provider>
  );
}

export interface EntryState {
  open: boolean;
  toggle: () => void;
}

/** Whether an entry is open. On its own, outside an `InboxEntries`, it keeps count of itself. */
export function useEntry(id: string): EntryState {
  const group = useContext(OpenEntry);
  const [own, setOwn] = useState(false);
  return group
    ? { open: group.id === id, toggle: () => group.set(group.id === id ? null : id) }
    : { open: own, toggle: () => setOwn(!own) };
}

/**
 * One thing that waits: who it is from, what it is about, the fact that decides
 * it, two buttons and "…", each in the same place in every row.
 *
 * Pressing the row opens the rest in the fact's own column, so the buttons stay
 * where they were. A narrow list puts the fact and the buttons under the title.
 */
export function InboxEntry({
  mark,
  title,
  source,
  badge,
  fact,
  actions,
  more,
  entry,
  answer,
  swipe,
  children,
  ...item
}: {
  mark: ReactNode;
  title: string;
  /** Who it is from and when, in one line under the title. */
  source: ReactNode;
  badge?: ReactNode;
  /** What matters most, in two lines at most. */
  fact?: ReactNode;
  /** The step this asks for, then the other one. */
  actions: ReactNode;
  more?: ReactNode;
  entry: EntryState;
  /** An answer kept back for its undo. */
  answer?: HeldAnswer;
  swipe?: Omit<ComponentProps<typeof SwipeToDecide>, "children" | "className">;
  /** Everything else about it, read only when it is opened. */
  children?: ReactNode;
} & Pick<ComponentProps<"li">, "id" | "aria-label">) {
  const panel = useId();
  const { open, toggle } = entry;
  const unfolds = Boolean(children) || title.length > ONE_LINE;
  // Kept while it folds away, and gone for a reader once it has.
  const [present, setPresent] = useState(open);
  if (open && !present) setPresent(true);
  useEffect(() => {
    if (open) return;
    const timer = setTimeout(() => setPresent(false), FOLD_MS);
    return () => clearTimeout(timer);
  }, [open]);

  const row = (
    <div
      className={styles.entry}
      data-open={(unfolds && open) || undefined}
      data-presses={unfolds || undefined}
    >
      <span className={styles.mark}>{mark}</span>
      <div className={styles.head}>
        {unfolds ? (
          <button
            type="button"
            aria-expanded={open}
            aria-controls={present ? panel : undefined}
            onClick={toggle}
            className={cn(styles.title, styles.press)}
          >
            {title}
          </button>
        ) : (
          <p className={styles.title}>{title}</p>
        )}
        <div className={styles.source}>
          {badge}
          <span className="truncate">{source}</span>
        </div>
      </div>
      {fact && (
        <div className={styles.fact}>
          <div className="line-clamp-2">{fact}</div>
        </div>
      )}
      <div className={styles.actions} data-approval-actions>
        {actions}
      </div>
      {more && <div className={styles.more}>{more}</div>}
      {unfolds && present && (
        <div id={panel} className={styles.fold} inert={!open}>
          <div className={styles.panel}>
            <div className={styles.content}>
              {title.length > ONE_LINE && <p className={styles.whole}>{title}</p>}
              {children}
            </div>
          </div>
        </div>
      )}
    </div>
  );
  const moved = swipe ? (
    <SwipeToDecide {...swipe} className="bg-background">
      {row}
    </SwipeToDecide>
  ) : (
    row
  );
  return (
    <li {...item} className={styles.item}>
      {answer ? <HeldRow answer={answer}>{moved}</HeldRow> : moved}
    </li>
  );
}

/** An icon where an entry has no agent of its own to show. */
export function EntryMark({ children }: { children: ReactNode }) {
  return (
    <span
      aria-hidden
      className="bg-muted text-muted-foreground grid size-9 place-items-center rounded-full [&>svg]:size-4"
    >
      {children}
    </span>
  );
}

/** The one step of an entry that is answered on another page: the whole row leads there. */
export function EntryLink({ className, ...link }: ComponentProps<typeof Link>) {
  return <Link {...link} className={cn(styles.through, className)} />;
}

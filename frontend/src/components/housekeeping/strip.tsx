"use client";

import {
  createContext,
  useCallback,
  useContext,
  useId,
  useLayoutEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { ChevronDown, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { cn } from "@/lib/utils";
import { HousekeepingNotice } from "./housekeeping-notice";

interface Strip {
  compact: boolean;
  register: () => () => void;
}

const StripContext = createContext<Strip | null>(null);

/** Columns per number of cells that render; one cell takes the full width. */
const COLUMNS: Readonly<Record<number, string>> = {
  2: "@3xl/strip:grid-cols-2",
  3: "@3xl/strip:grid-cols-3",
};

function storageKey(id: string): string {
  return `housekeeping-strip:${id}`;
}

function storedOpen(id: string): boolean {
  try {
    return window.localStorage.getItem(storageKey(id)) === "open";
  } catch {
    return false;
  }
}

function storeOpen(id: string, open: boolean): void {
  try {
    if (open) window.localStorage.setItem(storageKey(id), "open");
    else window.localStorage.removeItem(storageKey(id));
  } catch {
    return;
  }
}

// Read once per render; nothing else writes the key while the page is open.
const noSubscription = () => () => {};

/**
 * A page's housekeeping banners as one row of one-line summaries, one column per
 * banner that renders, which stack in a narrow container. One button opens the full
 * cards with their actions; whether they are open is remembered per `storageId`,
 * closed until somebody opens them. Nothing renders when no banner does.
 */
export function HousekeepingStrip({
  storageId,
  children,
}: {
  storageId: string;
  children: ReactNode;
}) {
  const t = useTranslations("housekeeping.strip");
  const stored = useSyncExternalStore(
    noSubscription,
    () => storedOpen(storageId),
    () => false,
  );
  // What this page chose, which holds where the browser refuses storage.
  const [chosen, setChosen] = useState<{ id: string; open: boolean } | null>(null);
  const open = chosen?.id === storageId ? chosen.open : stored;
  const [cells, setCells] = useState(0);
  const register = useCallback(() => {
    setCells((count) => count + 1);
    return () => setCells((count) => count - 1);
  }, []);
  const strip = useMemo(() => ({ compact: !open, register }), [open, register]);
  const id = useId();
  const toggle = () => {
    storeOpen(storageId, !open);
    setChosen({ id: storageId, open: !open });
  };

  return (
    <StripContext.Provider value={strip}>
      <div className={cn("@container/strip", cells === 0 && "hidden")}>
        <div className="flex items-start gap-2">
          <div
            id={id}
            data-testid="housekeeping-strip"
            data-columns={cells}
            className={cn("grid min-w-0 flex-1 gap-3", !open && COLUMNS[cells])}
          >
            {children}
          </div>
          {cells > 0 && (
            <Button
              variant="ghost"
              size="sm"
              className="h-11 shrink-0"
              aria-expanded={open}
              aria-controls={id}
              onClick={toggle}
            >
              {open ? t("hide") : t("show")}
              <ChevronDown
                aria-hidden
                className={cn("size-4 transition-transform", open && "rotate-180")}
              />
            </Button>
          )}
        </div>
      </div>
    </StripContext.Provider>
  );
}

/**
 * One banner of a strip: its one-line summary while the strip is closed, its full
 * card otherwise. Outside a strip the full card renders, as it always has.
 */
export function StripCell({ summary, children }: { summary: ReactNode; children: ReactNode }) {
  const strip = useContext(StripContext);
  const register = strip?.register;
  useLayoutEffect(() => register?.(), [register]);
  return strip?.compact ? summary : children;
}

/** A banner's summary: its icon and tone, and one line that truncates rather than wraps. */
export function StripLine({
  icon,
  tone,
  label,
  text,
  trailing,
}: {
  icon: LucideIcon;
  tone?: "warning" | "neutral";
  /** What the banner is, for a screen reader, since the line drops its title. */
  label: string;
  text: string;
  /** Shown beside the text where the cell has room for it. */
  trailing?: ReactNode;
}) {
  return (
    <HousekeepingNotice role="note" aria-label={label} icon={icon} tone={tone}>
      <p className="flex min-w-0 items-center gap-2">
        <span className="min-w-0 truncate" title={text}>
          {text}
        </span>
        {trailing !== undefined && (
          <span className="hidden shrink-0 @md/notice:inline-flex">{trailing}</span>
        )}
      </p>
    </HousekeepingNotice>
  );
}

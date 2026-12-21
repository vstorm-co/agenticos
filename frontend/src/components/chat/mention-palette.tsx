"use client";

import { useEffect, useRef } from "react";
import { useTranslations } from "next-intl";

import { COMMAND_ITEM_FOCUS, MENU_ROW, MENU_LABEL } from "@/components/ui/control-styles";
import { Presence } from "@/components/presence/presence";
import { cn } from "@/lib/utils";
import type { MentionKind, Mentionable } from "@/types/mention";
import { MentionMark } from "./mention-chip";

/**
 * The menu `@` opens above the composer: what the person may point the agent at,
 * grouped by kind, the highlighted row kept in view.
 */
export function MentionPalette({
  items,
  selectedIndex,
  onSelectIndex,
  onPick,
  isLoading,
  failed,
  full,
  more = {},
  placement = "above",
  id,
  labels,
}: {
  placement?: "above" | "inline";
  id?: string;
  /** Comments address people and agents directly, without delegating a task. */
  labels?: { menu: string; agent: string; loading: string; failed: string; nothing: string };
  items: Mentionable[];
  selectedIndex: number;
  onSelectIndex: (index: number) => void;
  onPick: (item: Mentionable) => void;
  isLoading: boolean;
  /** The list could not be read, which is said rather than shown as still loading. */
  failed: boolean;
  /** How many may be picked, when that many already are: said instead of the list. */
  full?: number;
  /** How many of a kind are left out until something is typed. */
  more?: Partial<Record<MentionKind, number>>;
}) {
  const t = useTranslations("chat.mentions");
  const emptyLabel = failed ? "failed" : isLoading ? "loading" : "nothing";
  const listRef = useRef<HTMLUListElement>(null);

  useEffect(() => {
    const row = listRef.current?.querySelector<HTMLElement>(`[data-index="${selectedIndex}"]`);
    const list = listRef.current;
    if (!list || !row) return;
    const bounds = list.getBoundingClientRect();
    const item = row.getBoundingClientRect();
    if (item.top < bounds.top) list.scrollTop += item.top - bounds.top;
    else if (item.bottom > bounds.bottom) list.scrollTop += item.bottom - bounds.bottom;
  }, [selectedIndex]);

  return (
    <div
      id={id}
      role="listbox"
      aria-label={labels?.menu ?? t("menu")}
      className={cn(
        "chat-command-palette border-border bg-popover z-20 w-full overflow-hidden rounded-2xl border shadow-lg",
        placement === "inline"
          ? "relative flex min-h-0 flex-col"
          : "absolute bottom-full left-0 mb-2 max-w-[25rem]",
      )}
    >
      {full !== undefined ? (
        <p className="text-muted-foreground p-3 text-xs">{t("full", { count: full })}</p>
      ) : items.length === 0 ? (
        <p className="text-muted-foreground p-3 text-xs">{labels?.[emptyLabel] ?? t(emptyLabel)}</p>
      ) : (
        <ul
          ref={listRef}
          className="max-h-[min(18rem,calc(var(--app-height,100dvh)*0.4))] scrollbar-thin overflow-y-auto overscroll-contain p-1.5"
        >
          {items.map((item, index) => {
            const heading = index === 0 || items[index - 1]?.kind !== item.kind;
            const last = items[index + 1]?.kind !== item.kind;
            const hidden = last ? (more[item.kind] ?? 0) : 0;
            return (
              <li key={`${item.kind}:${item.id}`}>
                {heading && (
                  <p className={MENU_LABEL}>
                    {item.kind === "agent" && labels ? labels.agent : t(`kind.${item.kind}`)}
                  </p>
                )}
                <div
                  id={id ? `${id}-${index}` : undefined}
                  role="option"
                  aria-selected={index === selectedIndex}
                  data-index={index}
                  tabIndex={-1}
                  onMouseEnter={() => onSelectIndex(index)}
                  onMouseDown={(event) => {
                    event.preventDefault(); // keep the textarea's focus
                    onPick(item);
                  }}
                  className={cn(
                    MENU_ROW,
                    COMMAND_ITEM_FOCUS,
                    "chat-command-palette-row cursor-pointer rounded-lg",
                    index === selectedIndex ? "bg-control" : "hover:bg-muted",
                  )}
                >
                  {item.kind === "member" ? (
                    <Presence kind="person" userId={item.id} surface="popover">
                      <MentionMark item={item} className="h-5 w-5 text-[9px]" />
                    </Presence>
                  ) : (
                    <MentionMark item={item} className="h-5 w-5 text-[9px]" />
                  )}
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm">{item.name}</span>
                    {/* A server's tool prefix is an identifier, not a description. */}
                    {item.detail && item.kind !== "mcp" && (
                      <span className="text-muted-foreground block truncate text-xs">
                        {item.detail}
                      </span>
                    )}
                  </span>
                </div>
                {hidden > 0 && (
                  <p className="text-muted-foreground px-2.5 py-1.5 text-xs">
                    {t("more", { count: hidden })}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

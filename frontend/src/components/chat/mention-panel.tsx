"use client";

import { useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";

import type { Mentionable } from "@/types/mention";
import { CHOICE_ROW, ChoicePanel } from "@/components/ui/choice-panel";
import { MentionMark } from "./mention-chip";

/** What this agent has of one kind - its skills, its connections - put in the message by name. */
export function MentionPanel({
  items,
  onPick,
  more,
}: {
  items: readonly Mentionable[];
  onPick: (item: Mentionable) => void;
  /** Under them, narrowed by the same search. */
  more?: (query: string) => ReactNode;
}) {
  const common = useTranslations("common");
  const t = useTranslations("chat.mentions");
  const [query, setQuery] = useState("");
  const wanted = query.trim().toLocaleLowerCase();
  const found = items.filter((item) => item.name.toLocaleLowerCase().includes(wanted));

  return (
    <ChoicePanel label={common("search")} query={query} onQuery={setQuery}>
      {found.length === 0 ? (
        <p className="text-muted-foreground hidden px-2.5 py-2 text-sm only:block">
          {t("nothing")}
        </p>
      ) : (
        <ul>
          {found.map((item) => (
            <li key={`${item.kind}:${item.id}`}>
              <button
                type="button"
                title={item.detail && item.kind !== "mcp" ? item.detail : undefined}
                onClick={() => onPick(item)}
                className={CHOICE_ROW}
              >
                <MentionMark item={item} className="size-5 text-[9px]" />
                <span className="min-w-0 flex-1 truncate">{item.name}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {more?.(query)}
    </ChoicePanel>
  );
}

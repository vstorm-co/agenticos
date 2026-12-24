"use client";

import { useState } from "react";
import { Plus, SmilePlus } from "lucide-react";
import { useTranslations } from "next-intl";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { MORE_REACTIONS, QUICK_REACTIONS } from "@/lib/reactions";
import { cn } from "@/lib/utils";

interface ReactionStripProps {
  onPick: (emoji: string) => void;
  /** The emoji the reader already put on the message, drawn as chosen. */
  mine: ReadonlySet<string>;
  /** A phone's strip, at finger size. */
  large?: boolean;
}

/**
 * The six reactions offered on every message, and "+" for the rest.
 *
 * One click and it is on - no picker to open first - which is what makes a
 * reaction cheaper than a reply.
 */
export function ReactionStrip({ onPick, mine, large = false }: ReactionStripProps) {
  const t = useTranslations("chat.reactions");
  const [more, setMore] = useState(false);
  const cell = large ? "size-11 text-2xl" : "size-7 text-base";
  const emoji = (value: string) => (
    <button
      key={value}
      type="button"
      onClick={() => onPick(value)}
      aria-label={t("react", { emoji: value })}
      aria-pressed={mine.has(value)}
      className={cn(
        "grid place-items-center rounded-full leading-none transition-transform hover:scale-125 motion-reduce:hover:scale-100",
        cell,
        mine.has(value) && "bg-foreground/[0.08]",
      )}
    >
      <span aria-hidden>{value}</span>
    </button>
  );
  return (
    <div className="flex items-center">
      {QUICK_REACTIONS.map(emoji)}
      <Popover open={more} onOpenChange={setMore}>
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label={t("more")}
            className={cn(
              "text-muted-foreground hover:bg-foreground/[0.06] hover:text-foreground grid place-items-center rounded-full",
              cell,
            )}
          >
            <Plus className={large ? "size-5" : "size-3.5"} aria-hidden />
          </button>
        </PopoverTrigger>
        <PopoverContent className="grid w-auto grid-cols-6 gap-0.5 p-1.5" align="end">
          {MORE_REACTIONS.map((value) => (
            <button
              key={value}
              type="button"
              onClick={() => {
                setMore(false);
                onPick(value);
              }}
              aria-label={t("react", { emoji: value })}
              aria-pressed={mine.has(value)}
              className={cn(
                "hover:bg-foreground/[0.06] grid size-9 place-items-center rounded-lg text-xl leading-none",
                mine.has(value) && "bg-foreground/[0.08]",
              )}
            >
              <span aria-hidden>{value}</span>
            </button>
          ))}
        </PopoverContent>
      </Popover>
    </div>
  );
}

/**
 * A face that opens the six reactions, as Grok and Slack keep them: the row over
 * a message stays three quiet icons, and the emoji show only when asked for.
 */
export function ReactionPicker({
  label,
  onPick,
  mine,
  onOpenChange,
  align = "end",
  className,
}: {
  onPick: (emoji: string) => void;
  mine: ReadonlySet<string>;
  /** Told when the picker opens or closes, so the row holding it stays up while it is open. */
  onOpenChange?: (open: boolean) => void;
  /** The side the emoji open towards from the face: away from the transcript's edge it sits on. */
  align?: "start" | "end";
  className?: string;
  label?: string;
}) {
  const t = useTranslations("chat.reactions");
  const [open, setOpen] = useState(false);
  const change = (next: boolean) => {
    setOpen(next);
    onOpenChange?.(next);
  };
  return (
    <Popover open={open} onOpenChange={change}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={label ?? t("add")}
          title={label ?? t("add")}
          className={className}
        >
          <SmilePlus aria-hidden />
        </button>
      </PopoverTrigger>
      <PopoverContent
        side="bottom"
        align={align}
        className="w-auto rounded-full p-1 shadow-lg"
        onOpenAutoFocus={(event) => event.preventDefault()}
      >
        <ReactionStrip
          onPick={(emoji) => {
            change(false);
            onPick(emoji);
          }}
          mine={mine}
        />
      </PopoverContent>
    </Popover>
  );
}

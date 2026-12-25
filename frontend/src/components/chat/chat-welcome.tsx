"use client";

import { createPortal } from "react-dom";
import type { ReactNode } from "react";
import { ArrowUpRight, X, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";

import { RotatingWorkspaceArt } from "@/components/illustrations/rotating-workspace-art";
import { cn } from "@/lib/utils";

export interface WelcomeSuggestion {
  key: string;
  icon: LucideIcon;
  title: string;
  /** What is sent when it is picked, shown under the title unless `description` is. */
  prompt: string;
  /** What the card says under its title, where that is not the prompt itself; empty for nothing. */
  description?: string;
  /** Offered as a small × on the card - a pinned prompt taken off. */
  onRemove?: () => void;
}

interface ChatWelcomeProps {
  /** Above the title: an icon tile, or the avatar of whoever answers. */
  mark: ReactNode;
  title: string;
  lead: ReactNode;
  suggestions: readonly WelcomeSuggestion[];
  onPick: (prompt: string) => void;
  /** In place of the suggestions: something to settle before the first message. */
  before?: ReactNode;
  /** Under the heading, over the suggestions. */
  note?: ReactNode;
  /** Under the cards: hints, a note. */
  footer?: ReactNode;
  /** A narrow window - the Architect's, the Builder's test panel: one column, tighter. */
  compact?: boolean;
  quiet?: boolean;
  loading?: boolean;
  /** The main chat places hints in its home carousel. Undefined keeps them inline. */
  suggestionsSlot?: HTMLElement | null;
  /** Keep the composer in place while hiding prompts from sight and keyboard. */
  showSuggestions?: boolean;
  /** Reserve the heading slot while hiding optional home greeting copy. */
  showGreeting?: boolean;
  /** Limit inline starters on narrow screens. The dock has a scrollable strip. */
  limitMobileSuggestions?: boolean;
  /** Generic discovery copy can be hidden without moving the composer. */
  showLead?: boolean;
}

/**
 * An empty conversation, the way `/chat` draws one (#2075): a mark, a title, a
 * line saying what answers here, and cards that start a conversation.
 *
 * One component so the main chat, the AI Architect's window and the Builder's
 * test panel open on the same page rather than three that drifted apart.
 */
export function ChatWelcome({
  mark,
  title,
  lead,
  suggestions,
  onPick,
  before,
  note,
  footer,
  compact = false,
  quiet = false,
  loading = false,
  suggestionsSlot,
  showSuggestions = true,
  showGreeting = true,
  showLead = true,
  limitMobileSuggestions = false,
}: ChatWelcomeProps) {
  const t = useTranslations("chat.empty");
  const docked = quiet && suggestionsSlot !== undefined;
  // The centered composer must stay put when agent metadata replaces skeletons.
  // Reserve the same suggestion and header slots in both states.
  const hints = (
    <>
      <div
        data-chat-welcome-hints
        data-no-edge-swipe={docked || undefined}
        data-suggestions-hidden={!showSuggestions || undefined}
        inert={!showSuggestions}
        aria-hidden={!showSuggestions || undefined}
        aria-busy={loading}
        className={cn(
          "chat-welcome-suggestions grid",
          limitMobileSuggestions && !docked && "max-sm:[&>*:nth-child(n+3)]:hidden",
          // A narrow window lists its starts in one column, a title per row.
          quiet && compact
            ? "mt-3 gap-0.5"
            : quiet
              ? "mt-4 auto-rows-fr gap-2 sm:grid-cols-2"
              : compact
                ? "mt-4 auto-rows-fr gap-1.5"
                : "mt-6 auto-rows-fr gap-2 sm:grid-cols-2",
        )}
      >
        {loading
          ? Array.from({ length: 4 }, (_, index) => (
              <div key={index} className="flex h-full min-h-9 items-center gap-3" aria-hidden>
                <span className="bg-muted size-4 animate-pulse rounded" />
                <span className="bg-muted h-3 w-48 animate-pulse rounded" />
              </div>
            ))
          : suggestions.map((suggestion) => (
              <div key={suggestion.key} className="relative h-full">
                <button
                  type="button"
                  // Preserve the dock's geometry until click if the editor is focused.
                  onMouseDown={(event) => {
                    if (
                      docked &&
                      event.button === 0 &&
                      document.activeElement?.getAttribute("contenteditable") === "true"
                    )
                      event.preventDefault();
                  }}
                  onClick={() => onPick(suggestion.prompt)}
                  // A filled card rather than a hairline box: four outlines on a
                  // blank page read as a form to fill in, not as places to start.
                  className={cn(
                    "group hover:bg-muted focus-visible:ring-ring flex h-full w-full items-start gap-3 rounded-lg text-left transition-colors outline-none focus-visible:ring-2",
                    docked
                      ? "text-muted-foreground hover:text-foreground"
                      : quiet
                        ? "bg-transparent"
                        : "bg-muted/60",
                    quiet && compact ? "px-3 py-2" : compact ? "px-3 py-2.5" : "px-3 py-3",
                  )}
                >
                  {/* Off in a narrow column, where it took a third of a card's
                  width and wrapped the title onto two lines. */}
                  <span
                    className={
                      quiet
                        ? cn(
                            "flex size-5 shrink-0 items-center justify-center",
                            !docked && "text-muted-foreground",
                          )
                        : "bg-foreground/[0.045] text-foreground/80 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl @max-xl:hidden"
                    }
                  >
                    <suggestion.icon className="size-4" aria-hidden />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span
                      className={cn(
                        "line-clamp-2 block text-sm",
                        !docked && "text-foreground font-medium",
                      )}
                    >
                      {suggestion.title}
                    </span>
                    {suggestionsSlot === undefined && suggestion.description !== "" && (
                      <span
                        className={cn(
                          "text-muted-foreground mt-0.5 block text-[13px] leading-relaxed",
                          // A narrow window shows four cards and a composer at once only
                          // when each says its prompt in a line.
                          compact ? "line-clamp-1" : "line-clamp-1 md:line-clamp-2",
                        )}
                      >
                        {suggestion.description ?? suggestion.prompt}
                      </span>
                    )}
                  </span>
                  {suggestion.onRemove ? (
                    // Room for the × that sits over this corner.
                    <span className="h-4 w-4 shrink-0" />
                  ) : !docked ? (
                    <ArrowUpRight className="text-muted-foreground group-hover:text-foreground mt-0.5 h-4 w-4 shrink-0 opacity-0 transition-[opacity,color] group-hover:opacity-100 group-focus-visible:opacity-100" />
                  ) : null}
                </button>
                {suggestion.onRemove && (
                  <button
                    type="button"
                    aria-label={t("unpin", { prompt: suggestion.title })}
                    onClick={suggestion.onRemove}
                    className="text-muted-foreground hover:text-foreground hover:bg-accent absolute top-2.5 right-2.5 rounded-md p-1"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            ))}
      </div>

      {footer && (
        // Keyboard hints, so not on a phone - where they also ran into the
        // caption under the composer.
        <div className="text-muted-foreground mt-5 hidden flex-wrap items-center justify-start gap-x-2 gap-y-1 text-xs md:[@media(min-height:761px)]:flex">
          {footer}
        </div>
      )}
    </>
  );
  return (
    <div className={cn("@container mx-auto w-full", compact ? "px-3 py-2" : "py-6 md:py-8")}>
      <div data-chat-welcome-heading className={compact ? "text-center" : "text-left"}>
        <div
          data-chat-welcome-mark
          className={cn(
            "flex",
            compact
              ? "mb-3 justify-center"
              : "relative mb-4 min-h-36 w-full items-center justify-start",
            quiet && !compact && "min-h-0",
          )}
        >
          {!compact && !quiet && <RotatingWorkspaceArt />}
          <span className="relative" data-chat-welcome-avatar={quiet && !compact ? "" : undefined}>
            {mark}
          </span>
        </div>
        <h2
          aria-hidden={!showGreeting || undefined}
          className={cn(
            "text-foreground min-h-9 font-medium tracking-tight",
            !showGreeting && "invisible",
            quiet && "min-h-[2lh] md:min-h-9",
            compact ? "text-lg" : "text-2xl md:text-3xl",
          )}
        >
          {title}
        </h2>
        <p
          aria-hidden={!showLead || undefined}
          className={cn(
            "text-muted-foreground line-clamp-2 max-w-xl leading-relaxed",
            !showLead && "invisible",
            quiet && "min-h-[2lh]",
            compact ? "mt-1 text-[13px]" : "mt-2 text-sm",
          )}
        >
          {lead}
        </p>
      </div>

      {note}
      {before
        ? before
        : suggestionsSlot === undefined
          ? hints
          : suggestionsSlot && createPortal(hints, suggestionsSlot)}
    </div>
  );
}

/** The icon tile `/chat` puts above its title. */
export function WelcomeIcon({ icon: Icon }: { icon: LucideIcon }) {
  return (
    <span className="bg-muted text-foreground flex h-12 w-12 items-center justify-center rounded-2xl">
      <Icon className="h-5 w-5" />
    </span>
  );
}

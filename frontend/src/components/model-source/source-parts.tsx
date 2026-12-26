"use client";

import type { ReactNode } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useTranslations } from "next-intl";

import { Spinner } from "@/components/ui";
import { CONTROL_FOCUS } from "@/components/ui/control-styles";
import { cn } from "@/lib/utils";

/** One choice on the card: its mark, what it is, and what choosing it costs or needs. */
export function SourceRow({
  mark,
  title,
  hint,
  note,
  pending = false,
  disabled = false,
  onClick,
}: {
  mark: ReactNode;
  title: string;
  hint?: string;
  note?: string;
  pending?: boolean;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <li>
      <button
        type="button"
        disabled={disabled || pending}
        aria-busy={pending || undefined}
        onClick={onClick}
        className={cn(
          CONTROL_FOCUS,
          "hover:bg-muted/50 flex min-h-16 w-full min-w-0 items-center gap-3.5 px-4 py-3 text-left transition-colors duration-[var(--duration-fast)] focus-visible:ring-inset disabled:pointer-events-none",
          disabled && !pending && "opacity-50",
        )}
      >
        <span className="bg-muted text-foreground/80 grid size-10 shrink-0 place-items-center rounded-xl [&_svg]:size-5">
          {mark}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-[15px] leading-5 font-semibold">{title}</span>
          {hint && (
            <span className="text-muted-foreground mt-0.5 block text-[13px] leading-[1.125rem]">
              {hint}
            </span>
          )}
          {note && (
            <span className="text-muted-foreground mt-1 block text-[13px] leading-[1.125rem] sm:hidden">
              {note}
            </span>
          )}
        </span>
        {note && (
          <span className="text-muted-foreground shrink-0 text-[13px] max-sm:hidden">{note}</span>
        )}
        {pending ? (
          <Spinner className="size-4 shrink-0" />
        ) : (
          <ChevronRight className="text-muted-foreground size-4 shrink-0" aria-hidden />
        )}
      </button>
    </li>
  );
}

/** A step's first lines: the way back to the three sources, and the one question it asks. */
export function StepHeader({
  title,
  hint,
  onBack,
}: {
  title: string;
  hint?: string;
  onBack: () => void;
}) {
  const t = useTranslations("modelSource");
  return (
    <header className="px-4 pt-3 pb-3.5">
      <button
        type="button"
        onClick={onBack}
        className={cn(
          CONTROL_FOCUS,
          "text-muted-foreground hover:text-foreground touch:min-h-11 -ml-1 inline-flex min-h-8 items-center gap-1 rounded-md pr-2 text-[13px]",
        )}
      >
        <ChevronLeft className="size-4" aria-hidden />
        {t("change")}
      </button>
      <h3 className="mt-1 text-[15px] leading-5 font-semibold">{title}</h3>
      {hint && <p className="text-muted-foreground mt-1 text-[13px] leading-[1.125rem]">{hint}</p>}
    </header>
  );
}

export function StepFailure({ id, children }: { id?: string; children: ReactNode }) {
  return (
    <p id={id} role="alert" className="text-destructive text-[13px] leading-[1.125rem]">
      {children}
    </p>
  );
}

"use client";

import { Check } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId } from "react";

import { PALETTES, type Palette } from "@/lib/appearance";
import { cn } from "@/lib/utils";

/** A miniature sidebar, bubble and input distinguish shades with the same action colour. */
export function PaletteSwatch({ palette, checked }: { palette: Palette; checked: boolean }) {
  return (
    <span
      aria-hidden
      data-palette={palette}
      className="border-foreground/30 relative block h-7 w-11 shrink-0 rounded-md border bg-(--palette-page)"
    >
      <span className="border-foreground/15 absolute inset-y-0 left-0 w-2.5 rounded-l-[5px] border-r bg-(--palette-nav)" />
      <span className="ring-foreground/20 absolute top-1 right-1 h-1.5 w-4 rounded-full bg-(--palette-bubble) ring-1" />
      <span className="ring-foreground/20 absolute right-1 bottom-1 left-3.5 h-1.5 rounded-full bg-(--palette-composer) ring-1" />
      {checked && (
        <span className="ring-border absolute -right-1.5 -bottom-1 grid size-4 place-items-center rounded-full bg-(--palette-fill) text-(--swatch-ink) ring-1">
          <Check className="size-3!" strokeWidth={3} />
        </span>
      )}
    </span>
  );
}

export function PalettePicker({
  value,
  labelledBy,
  onChange,
}: {
  value: Palette | undefined;
  labelledBy: string;
  onChange: (palette: Palette) => void;
}) {
  const name = useId();
  const t = useTranslations("appearance.palettes");
  return (
    <div
      role="radiogroup"
      aria-labelledby={labelledBy}
      className="grid grid-cols-2 gap-1.5 @lg:grid-cols-4"
    >
      {PALETTES.map((option) => (
        <label
          key={option}
          className={cn(
            "focus-within:ring-ring hover:bg-accent/70 flex min-h-11 cursor-pointer flex-col items-center justify-center gap-1.5 rounded-xl border px-1 py-2.5 text-center text-xs focus-within:ring-2 @4xl:gap-3 @4xl:text-sm",
            option === value ? "border-action bg-accent/60 font-medium" : "border-border bg-card",
          )}
        >
          <input
            type="radio"
            className="sr-only"
            name={name}
            value={option}
            checked={option === value}
            onChange={() => onChange(option)}
          />
          <PaletteSwatch palette={option} checked={option === value} />
          <span className="min-w-0 wrap-anywhere">{t(`${option}`)}</span>
        </label>
      ))}
    </div>
  );
}

"use client";

import { Rows3 } from "lucide-react";
import { useTranslations } from "next-intl";

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui";

const ARRANGEMENTS = ["agent", "origin", "category", "none"] as const;

/** How the Skills page lays its library out; `none` is the plain paged grid. */
export type Arrangement = (typeof ARRANGEMENTS)[number];

/** The arrangement an address names, the plain grid when it names none or one we do not know. */
export function parseArrangement(value: string | null): Arrangement {
  return ARRANGEMENTS.find((entry) => entry === value) ?? "none";
}

/**
 * Pick how the skills are laid out.
 *
 * "Arrange", not "group": a group is a department in this product, and the
 * department filter sits right beside this control. Arranging only orders
 * what the reader already sees.
 */
export function ArrangeMenu({
  value,
  onChange,
}: {
  value: Arrangement;
  onChange: (next: Arrangement) => void;
}) {
  const t = useTranslations("pages.skills");
  return (
    <Select value={value} onValueChange={(next) => onChange(parseArrangement(next))}>
      <SelectTrigger icon={Rows3} aria-label={t("arrangeBy")} data-tour="skills-arrange">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {ARRANGEMENTS.map((entry) => (
          <SelectItem key={entry} value={entry}>
            {t(`arrange.${entry}`)}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

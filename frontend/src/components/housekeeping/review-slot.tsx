"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import { ReviewButton } from "./housekeeping-notice";

/**
 * The first place in a table row's actions, holding the row's Review menu. A row
 * with nothing to review holds a hidden, inert Review of the same width, so the
 * actions column is as wide on every row, in every language.
 */
export function ReviewSlot({ children }: { children?: ReactNode }) {
  const t = useTranslations("housekeeping");
  if (children) return children;
  return (
    <div aria-hidden inert className="invisible" data-slot="review-placeholder">
      <ReviewButton tabIndex={-1}>{t("review")}</ReviewButton>
    </div>
  );
}

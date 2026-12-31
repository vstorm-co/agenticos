"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import type { Period } from "@/lib/dashboard/period";
import { runsHref } from "@/lib/runs/filter-params";

/**
 * What platform work is, under a table that counts it apart, and the way to the table
 * of its kinds, over the same period and group.
 */
export function PlatformWorkHint({ period, groupId }: { period: Period; groupId?: string }) {
  const t = useTranslations("pages.runs");
  return (
    <p className="text-muted-foreground px-5 text-xs">
      {t("platformWorkHint")}{" "}
      {t.rich("platformWorkByKind", {
        link: (words) => (
          <Link
            href={runsHref({ tab: "spend", by: "platform", period, filters: { groupId } })}
            className="hover:text-foreground underline underline-offset-2"
          >
            {words}
          </Link>
        ),
      })}
    </p>
  );
}

"use client";

import { UserX } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { Badge } from "@/components/ui";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { ROUTES } from "@/lib/constants";

/** A link to an inactive member's review, beside their row; nothing while none is open. */
export function MemberReviewBadge({ membershipId }: { membershipId: string }) {
  const t = useTranslations("housekeeping.page");
  const { findingFor } = useHousekeepingFindings(["member"]);
  if (findingFor("member", membershipId) === undefined) return null;
  return (
    <Link href={`${ROUTES.HOUSEKEEPING}?item=member:${membershipId}`} className="block w-fit">
      <Badge variant="outline" className="border-warning/40 bg-warning/5 mt-1 gap-1">
        <UserX aria-hidden className="size-3" />
        {t("memberToReview")}
      </Badge>
    </Link>
  );
}

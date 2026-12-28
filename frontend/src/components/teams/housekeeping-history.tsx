"use client";

import Link from "next/link";
import { History } from "lucide-react";
import { useTranslations } from "next-intl";

import { SectionCard } from "@/components/settings/settings-section";
import { Button } from "@/components/ui";
import { usePermissions } from "@/hooks";
import { Perm } from "@/types/permissions";

const HISTORY_TAB = "/housekeeping?tab=history";

/**
 * Where the housekeeping history is read: the Housekeeping page's History tab. Whoever
 * manages the organization's settings reads all of it there; anyone else reads what they
 * did, and what the policy did on its own to their keys, routines and knowledge bases.
 */
export function HousekeepingHistory() {
  const t = useTranslations("teams.housekeeping.history");
  const { can } = usePermissions();
  return (
    <SectionCard
      icon={History}
      tour="org-housekeeping-history"
      title={t("title")}
      description={t(can(Perm.orgSettings) ? "description" : "descriptionOwn")}
      action={
        <Button asChild variant="outline" size="sm">
          <Link href={HISTORY_TAB}>{t("open")}</Link>
        </Button>
      }
    />
  );
}

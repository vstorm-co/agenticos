"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { usePermissions } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";

/**
 * What platform work is, under a table that counts it apart, and the way to the
 * settings that limit it - for a reader who may open them.
 */
export function PlatformWorkHint() {
  const t = useTranslations("pages.runs");
  const tOrgs = useTranslations("pages.orgs");
  const tCapabilities = useTranslations("capabilityGuide");
  const { can } = usePermissions();
  const orgId = useOrgStore((state) => state.activeOrgId);
  // Whoever has the tab. The link takes anybody else to Members.
  const opensServices = can(Perm.budgetsManage) || can(Perm.orgSettings);
  return (
    <p className="text-muted-foreground px-5 text-xs">
      {t("platformWorkHint")}
      {orgId && opensServices ? (
        <>
          {" "}
          {t.rich("platformWorkLimits", {
            tab: tOrgs("tabAssistant"),
            link: (tab) => (
              <Link
                href={`${ROUTES.ORG_MEMBERS(orgId)}?tab=assistant`}
                className="hover:text-foreground underline underline-offset-2"
              >
                {tab}
              </Link>
            ),
          })}{" "}
          {t("followUpsPerAgent", { name: tCapabilities("follow_ups.name") })}
        </>
      ) : null}
    </p>
  );
}

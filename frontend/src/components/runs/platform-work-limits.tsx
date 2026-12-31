"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { usePermissions } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";

/** Where each kind of platform work is limited, with a link where the reader may go. */
export function PlatformWorkLimits() {
  const t = useTranslations("pages.runs");
  const tOrgs = useTranslations("pages.orgs");
  const tNav = useTranslations("nav");
  const { can } = usePermissions();
  const orgId = useOrgStore((state) => state.activeOrgId);
  // Whoever has the tab. The link takes anybody else to Members.
  const opensServices = orgId && (can(Perm.budgetsManage) || can(Perm.orgSettings));
  const opensAgents = can(Perm.agentsView);
  const place = (href: string | null) =>
    function Place(name: ReactNode) {
      if (href === null) return name;
      return (
        <Link href={href} className="hover:text-foreground underline underline-offset-2">
          {name}
        </Link>
      );
    };
  return (
    <p className="text-muted-foreground px-5 text-xs">
      {t.rich("platformWorkLimits", {
        tab: tOrgs("tabAssistant"),
        page: tNav("routines"),
        services: place(opensServices ? `${ROUTES.ORG_MEMBERS(orgId)}?tab=assistant` : null),
        routines: place(opensAgents ? ROUTES.ROUTINES : null),
        agents: place(opensAgents ? ROUTES.AGENTS : null),
      })}
    </p>
  );
}

"use client";

import { History } from "lucide-react";
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { Badge } from "@/components/ui";
import { SectionCard, SettingsSection } from "@/components/settings/settings-section";
import { useMemberAccountActivity, useSecurityActivity } from "@/hooks/use-account-activity";
import { timeAgo } from "@/lib/utils";
import type { AccountActivity } from "@/types/account-activity";

/** Account events, one per row: what happened, how, when, and to whom or from where. */
export function AccountActivityRows({
  items,
  showPerson,
}: {
  items: AccountActivity[];
  showPerson: boolean;
}) {
  const t = useTranslations("accountActivity");
  const tTime = useTranslations("time");
  const locale = useLocale();
  if (items.length === 0) {
    return <p className="text-muted-foreground text-sm">{t("none")}</p>;
  }
  return (
    <ul className="divide-border divide-y rounded-lg border text-sm">
      {items.map((item) => (
        <li key={item.id} className="flex flex-wrap items-center gap-x-2 gap-y-1 px-3 py-2">
          {showPerson && <span className="font-medium wrap-anywhere">{item.user_email}</span>}
          <span>{t(`action.${item.action}`)}</span>
          {item.method !== null && (
            <span className="text-muted-foreground">
              {t.has(`method.${item.method}`) ? t(`method.${item.method}`) : item.method}
            </span>
          )}
          {item.by_administrator && <Badge variant="outline">{t("byAdministrator")}</Badge>}
          {item.ip_address !== null && (
            <span className="text-muted-foreground font-mono text-xs">{item.ip_address}</span>
          )}
          <span className="text-muted-foreground ml-auto text-xs">
            {timeAgo(item.created_at, tTime, locale)}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** What happened to the signed-in person's own account, with where sign-ins came from. */
export function SecurityActivitySection() {
  const t = useTranslations("accountActivity");
  const activity = useSecurityActivity();
  return (
    <SectionCard icon={History} title={t("title")} description={t("description")}>
      {activity.isError ? (
        <p role="alert" className="text-destructive text-sm">
          {t("failedLoad")}
        </p>
      ) : activity.data ? (
        <AccountActivityRows items={activity.data.items} showPerson={false} />
      ) : null}
    </SectionCard>
  );
}

/** What happened to the accounts of an organization's members. The caller gates it on Owners. */
export function MemberAccountActivitySection({ organizationId }: { organizationId: string }) {
  const t = useTranslations("accountActivity");
  const [open, setOpen] = useState(false);
  return (
    <SettingsSection
      title={t("membersTitle")}
      description={t("membersDescription")}
      collapsible
      open={open}
      onOpenChange={setOpen}
    >
      {open && <MemberAccountActivity organizationId={organizationId} />}
    </SettingsSection>
  );
}

function MemberAccountActivity({ organizationId }: { organizationId: string }) {
  const t = useTranslations("accountActivity");
  const activity = useMemberAccountActivity(organizationId);
  if (activity.isError) {
    return (
      <p role="alert" className="text-destructive text-sm">
        {t("failedLoad")}
      </p>
    );
  }
  return activity.data ? <AccountActivityRows items={activity.data.items} showPerson /> : null;
}

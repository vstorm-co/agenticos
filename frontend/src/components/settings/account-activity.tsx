"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { ShieldCheck } from "lucide-react";
import { Badge, Button, DetailSection, ListCard } from "@/components/ui";
import { ContextHelp } from "@/components/ui/context-help";
import { LoadingState } from "@/components/states";
import { SectionCard } from "@/components/settings/settings-section";
import { useMemberAccountActivity, useSecurityActivity } from "@/hooks/use-account-activity";
import { timeAgo } from "@/lib/utils";
import type { AccountActivity } from "@/types/account-activity";

/** How many rows the list shows before **Show all**: the latest few answer "was that me?". */
const SHOWN = 5;

interface ActivityRun {
  item: AccountActivity;
  /** Identical events in a row - twenty sign-ins from one address read as one line. */
  count: number;
}

function sameEvent(a: AccountActivity, b: AccountActivity) {
  return (
    a.user_id === b.user_id &&
    a.action === b.action &&
    a.method === b.method &&
    a.by_administrator === b.by_administrator &&
    a.ip_address === b.ip_address
  );
}

function runsOf(items: AccountActivity[]): ActivityRun[] {
  const runs: ActivityRun[] = [];
  for (const item of items) {
    const last = runs.at(-1);
    if (last && sameEvent(last.item, item)) last.count += 1;
    else runs.push({ item, count: 1 });
  }
  return runs;
}

/**
 * Account events, newest first: what happened and how on one line, who, from where and
 * when beneath it. Repeats of the same event collapse into one row with a count, and the
 * list shows the latest few until somebody asks for the rest.
 */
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
  const [all, setAll] = useState(false);
  if (items.length === 0) {
    return <p className="text-muted-foreground text-sm">{t("none")}</p>;
  }
  const runs = runsOf(items);
  const shown = all ? runs : runs.slice(0, SHOWN);
  return (
    <div>
      <ul className="divide-border divide-y text-sm">
        {shown.map(({ item, count }) => (
          <li key={item.id} className="flex items-start gap-3 py-2.5 first:pt-0">
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
                <span className="font-medium">{t(`action.${item.action}`)}</span>
                {item.method !== null && (
                  <span className="text-muted-foreground">
                    {t.has(`method.${item.method}`) ? t(`method.${item.method}`) : item.method}
                  </span>
                )}
                {item.by_administrator && <Badge variant="outline">{t("byAdministrator")}</Badge>}
              </p>
              <p className="text-muted-foreground mt-0.5 flex flex-wrap gap-x-1.5 text-xs">
                {showPerson && <span className="wrap-anywhere">{item.user_email}</span>}
                {item.ip_address !== null && <span className="font-mono">{item.ip_address}</span>}
                {count > 1 && <span>{t("repeated", { count })}</span>}
              </p>
            </div>
            <span className="text-muted-foreground shrink-0 text-xs">
              {timeAgo(item.created_at, tTime, locale)}
            </span>
          </li>
        ))}
      </ul>
      {runs.length > SHOWN && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="-ms-2 mt-2"
          onClick={() => setAll(!all)}
        >
          {all ? t("showFewer") : t("showAll", { count: runs.length })}
        </Button>
      )}
    </div>
  );
}

/** What happened to the signed-in person's own account, with where sign-ins came from. */
export function SecurityActivitySection() {
  const t = useTranslations("accountActivity");
  const activity = useSecurityActivity();
  return (
    <SectionCard framed title={t("title")} description={t("description")}>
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

/**
 * Recent activity for the organization, as a full-height list like its reports, or for
 * the member whose details are open, as one more section of their panel.
 */
export function MemberAccountActivitySection({
  organizationId,
  memberId,
}: {
  organizationId: string;
  memberId?: string;
}) {
  const t = useTranslations("accountActivity");
  const activity = useMemberAccountActivity(organizationId, memberId);
  const body = activity.isError ? (
    <p role="alert" className="text-destructive text-sm">
      {t("failedLoad")}
    </p>
  ) : activity.data ? (
    <AccountActivityRows items={activity.data.items} showPerson={!memberId} />
  ) : (
    <LoadingState variant="skeleton-list" rows={3} />
  );
  if (memberId) {
    return (
      <DetailSection title={t("title")} icon={ShieldCheck}>
        {body}
      </DetailSection>
    );
  }
  return (
    <ListCard
      fill
      title={t("membersTitle")}
      controls={<ContextHelp>{t("membersDescription")}</ContextHelp>}
      contentClassName="px-4 py-4 sm:px-5"
    >
      {body}
    </ListCard>
  );
}

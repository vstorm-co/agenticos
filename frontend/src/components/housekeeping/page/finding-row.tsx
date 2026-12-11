"use client";

import { createElement } from "react";
import Link from "next/link";
import {
  Archive,
  Broom,
  CircleDashed,
  Coins,
  Equal,
  MailX,
  Pause,
  Repeat,
  Timer,
  type LucideIcon,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { resourceHref } from "@/components/dashboard/widgets/housekeeping-links";
import { HousekeepingRowActions } from "@/components/dashboard/widgets/housekeeping-row-actions";
import { useMoney } from "@/components/providers/currency-provider";
import { Badge } from "@/components/ui/badge";
import { EntityAvatar } from "@/components/ui/entity-avatar";
import { useTenantId } from "@/hooks/use-organizations";
import type { HousekeepingFinding, HousekeepingOwner } from "@/lib/housekeeping-api";
import { formatDate } from "@/lib/utils";
import { useReasonLabel } from "../finding-badge";
import { useResourceIdentity } from "./resource-identity";

// i18n-exempt: the mark for a suggestion with no saving, not copy
const NO_SAVING = "—";

/** What kind of finding a rule raises, drawn on its reason chip. */
const RULE_ICONS: Record<string, LucideIcon> = {
  archived_long: Archive,
  agent_archived_bindings: Archive,
  no_history: CircleDashed,
  workflow_no_history: CircleDashed,
  model_profile_no_history: CircleDashed,
  agent_expensive_model: Coins,
  routine_unread: MailX,
  routine_paused: Pause,
  routine_cadence: Repeat,
  kb_sync_cadence: Repeat,
  routine_unchanged: Equal,
  kb_noop_sync: Equal,
  eval_schedule_unchanged: Equal,
  agent_unused: Timer,
  workflow_unused: Timer,
  knowledge_unsearched: Timer,
  skill_unused: Timer,
  fork_unused: Timer,
  mcp_unused: Timer,
  mcp_personal_unused: Timer,
  bot_unused: Timer,
  api_key_unused: Timer,
  secret_unreferenced: Timer,
};

/** A rule's icon, and housekeeping's own for a rule this console does not know yet. */
export function RuleIcon({ rule, className }: { rule: string; className?: string }) {
  return createElement(RULE_ICONS[rule] ?? Broom, { "aria-hidden": true, className });
}

/**
 * One suggestion on the Housekeeping page: the resource as it looks where it lives,
 * its name linking there, why it is suggested, what it would save, whose it is, and
 * the same Review menu as the dashboard card's.
 */
export function FindingRow({
  finding,
  moneyVisible,
}: {
  finding: HousekeepingFinding;
  moneyVisible: boolean;
}) {
  const t = useTranslations("housekeeping.page.row");
  const tWidget = useTranslations("dashboard.widgets.housekeeping");
  const orgId = useTenantId();
  const money = useMoney();
  const locale = useLocale();
  const { mark, tag } = useResourceIdentity(finding);
  const href = resourceHref(finding, orgId);
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2.5">
      {mark}
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
        <Link href={href} className="min-w-0 truncate font-medium hover:underline">
          {finding.resource_name || tWidget("unnamed")}
        </Link>
        {tag !== null && <span className="text-muted-foreground text-xs">{tag}</span>}
        <ReasonChip finding={finding} />
      </div>
      {moneyVisible && (
        <span className="w-24 text-right text-sm tabular-nums">
          {finding.estimated_monthly_usd === null
            ? NO_SAVING
            : t("perMonth", { amount: money.format(finding.estimated_monthly_usd, locale) })}
        </span>
      )}
      <OwnerAvatar owner={finding.owner ?? null} />
      <HousekeepingRowActions
        finding={finding}
        open={{ key: "open", label: tWidget("open"), href }}
      />
    </li>
  );
}

function ReasonChip({ finding }: { finding: HousekeepingFinding }) {
  const t = useTranslations("housekeeping.page.row");
  const locale = useLocale();
  const label = useReasonLabel()(finding);
  return (
    <Badge
      variant="outline"
      className="border-warning/40 bg-warning/5 max-w-full min-w-0 gap-1"
      title={t("firstSeen", { reason: label, date: formatDate(finding.first_seen_at, locale) })}
    >
      <RuleIcon rule={finding.rule} className="h-3 w-3 shrink-0" />
      <span className="truncate">{label}</span>
    </Badge>
  );
}

/** Whose the resource is; nothing for what the organization owns. */
export function OwnerAvatar({ owner }: { owner: HousekeepingOwner | null }) {
  const t = useTranslations("housekeeping.page.row");
  if (owner === null) return <span aria-hidden className="w-7" />;
  const name = owner.name ?? t("member");
  return (
    <span title={t("owner", { name })} className="inline-flex">
      <EntityAvatar seed={owner.user_id} name={name} size="sm" ariaHidden />
      <span className="sr-only">{t("owner", { name })}</span>
    </span>
  );
}

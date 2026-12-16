"use client";

import { createElement } from "react";
import {
  Archive,
  Broom,
  Building2,
  CircleDashed,
  Coins,
  Equal,
  MailX,
  Pause,
  Repeat,
  Timer,
  UserX,
  type LucideIcon,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { EntityAvatar } from "@/components/ui/entity-avatar";
import { useAuthStore } from "@/stores/auth-store";
import type { HousekeepingOwner } from "@/lib/housekeeping-api";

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
  member_inactive: UserX,
};

/** A rule's icon, and housekeeping's own for a rule this console does not know yet. */
export function RuleIcon({ rule, className }: { rule: string; className?: string }) {
  return createElement(RULE_ICONS[rule] ?? Broom, { "aria-hidden": true, className });
}

/**
 * Whose the resource is, as a card's footer names it: the avatar and first name, or
 * the organization's mark for what it owns.
 */
export function OwnerLine({ owner }: { owner: HousekeepingOwner | null }) {
  const t = useTranslations("housekeeping.page");
  const me = useAuthStore((state) => state.user?.id);
  if (owner === null)
    return (
      <span className="text-muted-foreground flex max-w-full shrink-0 items-center gap-1.5 text-xs">
        <span aria-hidden className="bg-muted grid size-6 shrink-0 place-items-center rounded-full">
          <Building2 className="size-3.5" />
        </span>
        <span className="truncate">{t("review.organization")}</span>
      </span>
    );
  const name = owner.name ?? t("row.member");
  const yours = me !== undefined && owner.user_id === me;
  return (
    <span
      className="text-muted-foreground flex max-w-full shrink-0 items-center gap-1.5 text-xs"
      title={yours ? t("row.ownedByYou") : t("row.owner", { name })}
    >
      <EntityAvatar seed={owner.user_id} name={name} size="sm" ariaHidden />
      <span className="truncate">{yours ? t("row.you") : name.split(" ")[0]}</span>
    </span>
  );
}

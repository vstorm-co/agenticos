"use client";

import { createElement, useState } from "react";
import Link from "next/link";
import { Building2, ChevronDown } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { typeHref } from "@/components/dashboard/widgets/housekeeping-links";
import { useMoney } from "@/components/providers/currency-provider";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EntityAvatar } from "@/components/ui/entity-avatar";
import { useTenantId } from "@/hooks/use-organizations";
import { cn } from "@/lib/utils";
import { FindingRow } from "./finding-row";
import { RuleIcon } from "./marks";
import type { Group } from "./sections";

/** How many suggestions a card lists before Show more. */
const SHOWN = 3;

/**
 * One card of the To review tab: what it groups, how many and what they would save,
 * the first three suggestions and Show N more. A card that saves nothing starts
 * folded when the reader may see spending, so what pays off comes first.
 */
export function GroupCard({ group, moneyVisible }: { group: Group; moneyVisible: boolean }) {
  const t = useTranslations("housekeeping.page.review");
  const locale = useLocale();
  const money = useMoney();
  const orgId = useTenantId();
  const [open, setOpen] = useState(!moneyVisible || group.saving > 0);
  const [all, setAll] = useState(false);
  const title = useGroupTitle(group);
  const shown = all ? group.findings : group.findings.slice(0, SHOWN);
  const hidden = group.findings.length - shown.length;
  const id = `housekeeping-group-${group.key || "organization"}`;

  return (
    <Card className="gap-0 py-0">
      <div className="flex flex-wrap items-center gap-3 px-4 py-3">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen(!open)}
          className="flex min-w-0 flex-1 items-center gap-3 text-left"
        >
          <GroupMark group={group} name={title} />
          <span className="min-w-0 flex-1">
            <span className="block truncate font-medium">{title}</span>
            <span className="text-muted-foreground block text-xs">
              {moneyVisible && group.saving > 0
                ? t("countAndSaving", {
                    count: group.findings.length,
                    amount: money.format(String(group.saving), locale),
                  })
                : t("count", { count: group.findings.length })}
            </span>
          </span>
          <ChevronDown
            aria-hidden
            className={cn("size-4 shrink-0 transition-transform", open && "rotate-180")}
          />
        </button>
        {group.section && (
          <Link
            href={typeHref(group.section.types[0], orgId)}
            className="text-primary text-sm underline"
          >
            {t("openList", { list: title })}
          </Link>
        )}
      </div>
      {open && (
        <div id={id} className="border-t px-4">
          <ul className="divide-border divide-y">
            {shown.map((finding) => (
              <FindingRow key={finding.id} finding={finding} moneyVisible={moneyVisible} />
            ))}
          </ul>
          {hidden > 0 && (
            <Button variant="ghost" size="sm" className="my-2" onClick={() => setAll(true)}>
              {t("showMore", { count: hidden })}
            </Button>
          )}
        </div>
      )}
    </Card>
  );
}

/** The card's name: its section, its owner, or its rule. */
function useGroupTitle(group: Group): string {
  const t = useTranslations("housekeeping.page");
  if (group.section) return t(`sections.${group.section.key}`);
  if (group.rule !== undefined) return t(`rules.${group.rule}`);
  if (group.owner) return group.owner.name ?? t("row.member");
  return t("review.organization");
}

function GroupMark({ group, name }: { group: Group; name: string }) {
  if (group.owner) return <EntityAvatar seed={group.owner.user_id} name={name} ariaHidden />;
  return (
    <span
      aria-hidden
      className="bg-muted text-muted-foreground grid size-9 shrink-0 place-items-center rounded-xl"
    >
      {group.rule !== undefined ? (
        <RuleIcon rule={group.rule} className="size-4" />
      ) : (
        createElement(group.section?.icon ?? Building2, { className: "size-4" })
      )}
    </span>
  );
}

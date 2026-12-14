"use client";

import { useState } from "react";
import { Users } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { membersHref } from "@/components/dashboard/widgets/housekeeping-links";
import { ErrorState, LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { useMemberEstate, useWindDown } from "@/hooks/use-housekeeping-findings";
import { useTenantId } from "@/hooks/use-organizations";
import { getErrorMessage } from "@/lib/api-error";
import {
  UNDO_ACTION,
  type EstateItem,
  type WindDownItem,
  type WindDownOutcome,
} from "@/lib/housekeeping-api";
import { SectionTitle } from "./detail-activity";

const key = (item: Pick<EstateItem, "resource_type" | "resource_id">) =>
  `${item.resource_type}:${item.resource_id}`;

/** What one item is wound down with: a routine still running is paused rather than archived. */
const step = (item: EstateItem): WindDownItem => ({
  resource_type: item.resource_type,
  resource_id: item.resource_id,
  action: item.actions[0],
});

/** The inverse of each item that was done, for Undo; a revoked key has none. */
export function undoSteps(outcomes: readonly WindDownOutcome[]): WindDownItem[] {
  return outcomes.flatMap((outcome) => {
    const action = UNDO_ACTION[outcome.action];
    return outcome.done && action !== null
      ? [{ resource_type: outcome.resource_type, resource_id: outcome.resource_id, action }]
      : [];
  });
}

/**
 * An inactive member's review: what they own, which of it others still use, and one step
 * that winds down the items selected. What others use starts unselected.
 */
export function DetailEstate({ membershipId }: { membershipId: string }) {
  const t = useTranslations("housekeeping.detail.estate");
  const tc = useTranslations("common");
  const read = useMemberEstate(membershipId);
  if (read.error)
    return (
      <ErrorState
        description={t("loadFailed")}
        cta={{ label: tc("retry"), onClick: () => void read.refetch() }}
      />
    );
  if (read.data === undefined) return <LoadingState variant="pending" />;
  return (
    <section
      aria-labelledby="hk-detail-estate"
      data-tour="housekeeping-member-estate"
      className="space-y-3"
    >
      <SectionTitle tone="bg-[var(--series-2)]">
        <span id="hk-detail-estate">{t("title")}</span>
      </SectionTitle>
      <Estate
        key={read.data.items.map(key).join()}
        membershipId={membershipId}
        items={read.data.items}
        personal={read.data.personal}
      />
    </section>
  );
}

function Estate({
  membershipId,
  items,
  personal,
}: {
  membershipId: string;
  items: EstateItem[];
  personal: number;
}) {
  const t = useTranslations("housekeeping.detail.estate");
  const tType = useTranslations("teams.housekeeping.history.types");
  const tHk = useTranslations("housekeeping");
  const tErrors = useTranslations("errors");
  const orgId = useTenantId();
  const windDown = useWindDown(membershipId);
  const [chosen, setChosen] = useState(
    () => new Set(items.filter((item) => !item.others_use).map(key)),
  );
  const [refused, setRefused] = useState<{ key: string; name: string; reason: string }[]>([]);
  const picked = items.filter((item) => chosen.has(key(item)));
  const revokes = picked.some((item) => item.actions[0] === "revoke");

  function toggle(item: EstateItem, on: boolean) {
    const next = new Set(chosen);
    if (on) next.add(key(item));
    else next.delete(key(item));
    setChosen(next);
  }

  async function run(steps: WindDownItem[], undoing: boolean) {
    try {
      const outcomes = await windDown.mutateAsync(steps);
      const named = new Map(items.map((item) => [key(item), item.name]));
      setRefused(
        outcomes.flatMap((outcome) =>
          outcome.done
            ? []
            : [{ key: key(outcome), name: named.get(key(outcome))!, reason: outcome.message }],
        ),
      );
      const done = outcomes.filter((outcome) => outcome.done).length;
      const back = undoSteps(outcomes);
      const message = undoing ? t("restored", { count: done }) : t("done", { count: done });
      toast.success(message, {
        action:
          !undoing && back.length > 0
            ? { label: tHk("undo"), onClick: () => void run(back, true) }
            : undefined,
      });
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  }

  return (
    <div className="space-y-3">
      {items.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("empty")}</p>
      ) : (
        <ul className="divide-border divide-y rounded-lg border">
          {items.map((item) => (
            <li key={key(item)} className="flex items-start gap-3 p-3 text-sm">
              <Checkbox
                aria-label={t("choose", { name: item.name || tType(item.resource_type) })}
                checked={chosen.has(key(item))}
                onCheckedChange={(on) => toggle(item, on === true)}
                className="mt-0.5"
              />
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{item.name || tType(item.resource_type)}</p>
                <p className="text-muted-foreground text-xs">
                  {t("line", { kind: tType(item.resource_type), action: item.actions[0] })}
                </p>
                {item.others_use && (
                  <p className="text-warning mt-1 flex items-start gap-1.5 text-xs">
                    <Users aria-hidden className="mt-0.5 size-3.5 shrink-0" />
                    {t("othersUse")}
                  </p>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {personal > 0 && (
        <p className="text-muted-foreground text-xs">{t("personal", { count: personal })}</p>
      )}
      {refused.length > 0 && (
        <ul className="border-destructive/40 bg-destructive/5 space-y-1 rounded-lg border p-3 text-xs">
          {refused.map((outcome) => (
            <li key={outcome.key}>
              {t("refused", { name: outcome.name, reason: outcome.reason })}
            </li>
          ))}
        </ul>
      )}
      {revokes && <p className="text-destructive text-xs">{t("revokeWarning")}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          size="sm"
          disabled={picked.length === 0 || windDown.isPending}
          onClick={() => void run(picked.map(step), false)}
        >
          {t("windDown", { count: picked.length })}
        </Button>
        <Link
          href={membersHref(orgId)}
          className="text-muted-foreground text-xs underline-offset-2 hover:underline"
        >
          {t("remove")}
        </Link>
      </div>
    </div>
  );
}

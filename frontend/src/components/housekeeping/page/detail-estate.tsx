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
  type MemberEstate,
  type WindDownItem,
  type WindDownOutcome,
} from "@/lib/housekeeping-api";
import { displayName } from "@/components/orgs/member-identity";
import type { OrganizationMember } from "@/types";
import { SectionTitle } from "./detail-activity";
import { DetailRemoval } from "./detail-removal";
import { EstateTransfer, transferable, useHandBack } from "./estate-transfer";

/** The most items one wind-down request takes, as the server caps it. */
const WIND_DOWN_BATCH = 200;

const key = (item: Pick<EstateItem, "resource_type" | "resource_id">) =>
  `${item.resource_type}:${item.resource_id}`;

/** What one item is wound down with: a routine still running is paused rather than archived. */
const step = (item: EstateItem): WindDownItem => ({
  resource_type: item.resource_type,
  resource_id: item.resource_id,
  action: item.actions[0],
});

/**
 * The steps in the order the server takes them, across every batch: archiving an agent
 * archives its routines too, so agents go last on the way down and first on the way back.
 * A routine's new creator must be able to run its agent, so an agent changing hands goes
 * before everything else.
 */
export function inStepOrder(steps: readonly WindDownItem[]): WindDownItem[] {
  const rank = (item: WindDownItem) => {
    const agent = item.resource_type === "agent";
    if (agent && item.action === "transfer") return 0;
    return agent !== (item.action === "unarchive" || item.action === "resume") ? 2 : 1;
  };
  return [...steps].sort((a, b) => rank(a) - rank(b));
}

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
export function DetailEstate({
  membershipId,
  onRemoved,
}: {
  membershipId: string;
  onRemoved: () => void;
}) {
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
        membershipId={membershipId}
        estate={read.data}
        removable={read.data.removal !== null}
      />
      {read.data.removal !== null && (
        <DetailRemoval
          membershipId={membershipId}
          name={read.data.name}
          removal={read.data.removal}
          onRemoved={onRemoved}
        />
      )}
    </section>
  );
}

function Estate({
  membershipId,
  estate,
  removable,
}: {
  membershipId: string;
  estate: MemberEstate;
  removable: boolean;
}) {
  const { items, personal } = estate;
  const t = useTranslations("housekeeping.detail.estate");
  const tType = useTranslations("teams.housekeeping.history.types");
  const tHk = useTranslations("housekeeping");
  const tErrors = useTranslations("errors");
  const orgId = useTenantId();
  const windDown = useWindDown(membershipId);
  const handBack = useHandBack(estate);
  // The items whose box differs from its default, so the list can refetch under it.
  const [flipped, setFlipped] = useState<ReadonlySet<string>>(new Set());
  const [refused, setRefused] = useState<{ key: string; name: string; reason: string }[]>([]);
  const chosen = (item: EstateItem) => !item.others_use !== flipped.has(key(item));
  const picked = items.filter(chosen);
  const revokes = picked.some((item) => item.actions[0] === "revoke");

  function toggle(item: EstateItem) {
    const next = new Set(flipped);
    if (next.has(key(item))) next.delete(key(item));
    else next.add(key(item));
    setFlipped(next);
  }

  // A batch that fails leaves the earlier ones done, so their outcomes and Undo still show.
  async function send(steps: WindDownItem[], named: ReadonlyMap<string, string>) {
    const ordered = inStepOrder(steps);
    const outcomes: WindDownOutcome[] = [];
    let failure: { error: unknown } | null = null;
    for (let start = 0; start < ordered.length && failure === null; start += WIND_DOWN_BATCH) {
      try {
        outcomes.push(
          ...(await windDown.mutateAsync(ordered.slice(start, start + WIND_DOWN_BATCH))),
        );
      } catch (error) {
        failure = { error };
      }
    }
    if (outcomes.length > 0) {
      setFlipped(new Set());
      setRefused(
        outcomes.flatMap((outcome) =>
          outcome.done
            ? []
            : [{ key: key(outcome), name: named.get(key(outcome))!, reason: outcome.message }],
        ),
      );
    }
    if (failure !== null) toast.error(getErrorMessage(failure.error, tErrors));
    return outcomes;
  }

  // Undo runs after the refetch has dropped what it brings back, so it carries the names.
  async function run(steps: WindDownItem[], named: ReadonlyMap<string, string>, undoing: boolean) {
    const outcomes = await send(steps, named);
    if (outcomes.length === 0) return;
    const done = outcomes.filter((outcome) => outcome.done).length;
    const back = undoSteps(outcomes);
    toast.success(undoing ? t("restored", { count: done }) : t("done", { count: done }), {
      action:
        !undoing && back.length > 0
          ? { label: tHk("undo"), onClick: () => void run(back, named, true) }
          : undefined,
    });
  }

  async function transfer(to: OrganizationMember) {
    const moving = picked.filter(transferable);
    const outcomes = await send(
      moving.map((item) => ({ ...step(item), action: "transfer", to_user_id: to.user_id })),
      named(),
    );
    if (outcomes.length === 0) return;
    const done = outcomes.filter((outcome) => outcome.done);
    const back = handBack.targets(done, moving);
    toast.success(t("handedOver", { count: done.length, name: displayName(to) }), {
      action:
        back.length > 0
          ? { label: tHk("undo"), onClick: () => void handBack.run(back) }
          : undefined,
    });
  }

  const named = () => new Map(items.map((item) => [key(item), item.name]));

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
                checked={chosen(item)}
                onCheckedChange={() => toggle(item)}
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
          onClick={() => void run(picked.map(step), named(), false)}
        >
          {t("windDown", { count: picked.length })}
        </Button>
        <EstateTransfer
          member={{ user_id: estate.user_id, name: estate.name }}
          inactive={estate.inactive_user_ids}
          picked={picked}
          pending={windDown.isPending}
          onTransfer={(to) => void transfer(to)}
        />
        {!removable && (
          <Link
            href={membersHref(orgId)}
            className="text-muted-foreground text-xs underline-offset-2 hover:underline"
          >
            {t("remove")}
          </Link>
        )}
      </div>
    </div>
  );
}

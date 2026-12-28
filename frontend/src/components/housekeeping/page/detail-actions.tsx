"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { HousekeepingRowActions } from "@/components/dashboard/widgets/housekeeping-row-actions";
import { useMoney } from "@/components/providers/currency-provider";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { useHousekeepingDecisions } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import { negateUsd, sumUsd } from "@/lib/money";
import { scheduleText } from "@/lib/trigger-format";
import type { HousekeepingFinding, HousekeepingItem } from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";
import { type FindingAction, useFindingDecisions } from "../finding-actions";
import { useStopKeeping } from "../stop-keeping";
import { SectionTitle } from "./detail-activity";

/**
 * What can be done about the resource: exactly the Review menu's actions for its lead
 * suggestion, each with the one sentence of what it does, then Keep it, Remind me later
 * and Never. A resource set aside offers what undoes that instead.
 */
export function DetailActions({
  item,
  lead,
  open,
  moneyVisible,
}: {
  item: HousekeepingItem;
  /** The suggestion the menu would act on: the one with the largest saving. */
  lead: HousekeepingFinding | null;
  open: FindingAction;
  moneyVisible: boolean;
}) {
  const t = useTranslations("housekeeping.detail.actions");
  const reviewing = lead !== null && lead.snoozed_until === null && !item.muted;
  return (
    <section aria-labelledby="hk-detail-actions">
      <SectionTitle>
        <span id="hk-detail-actions">{t("title")}</span>
      </SectionTitle>
      <div className="space-y-2.5">
        {reviewing ? (
          <HousekeepingRowActions
            finding={lead}
            open={open}
            render={(actions) => <Rows actions={actions} lead={lead} moneyVisible={moneyVisible} />}
          />
        ) : (
          <ActionRow action={open} effect={t("effect.open")} />
        )}
        {reviewing && <CadenceProposal lead={lead} />}
        <hr className="border-border my-3" />
        {reviewing && <Decisions item={item} lead={lead} />}
        <SetAside item={item} lead={lead} />
      </div>
    </section>
  );
}

function Rows({
  actions,
  lead,
  moneyVisible,
}: {
  actions: FindingAction[];
  lead: HousekeepingFinding;
  moneyVisible: boolean;
}) {
  const t = useTranslations("housekeeping.detail.actions");
  const locale = useLocale();
  const money = useMoney();
  const saves =
    moneyVisible && lead.estimated_monthly_usd !== null
      ? t("saves", { amount: money.format(lead.estimated_monthly_usd, locale) })
      : null;
  return actions.map((action, index) => (
    <ActionRow
      key={action.key}
      action={action}
      primary={index === 0 && action.key !== "open"}
      effect={[t(`effect.${action.key}`), action.key !== "open" ? saves : null]
        .filter(Boolean)
        .join(" ")}
    />
  ));
}

/**
 * The schedule a cadence suggestion proposes and how its saving is worked out: a
 * month at the current pace less a month at the proposed one. The amounts are absent
 * for a reader who may not see spending.
 */
function CadenceProposal({ lead }: { lead: HousekeepingFinding }) {
  const t = useTranslations("housekeeping.detail.actions.cadence");
  const tTriggers = useTranslations("triggers");
  const locale = useLocale();
  const money = useMoney();
  const proposed = lead.params.proposed_interval_seconds;
  if (typeof proposed !== "number") return null;
  const schedule = scheduleText(
    { schedule_kind: "interval", interval_seconds: proposed, cron_expression: null },
    tTriggers,
  );
  const monthly = lead.params.monthly_cost;
  const saving = lead.estimated_monthly_usd;
  const lessSaving = saving === null ? null : negateUsd(saving);
  const after =
    typeof monthly === "string" && lessSaving !== null ? sumUsd(monthly, lessSaving) : null;
  return (
    <div className="text-muted-foreground space-y-1 text-xs">
      <p>{t("proposed", { schedule })}</p>
      {typeof monthly === "string" && saving !== null && after !== null && (
        <p>
          {t("saving", {
            now: money.format(monthly, locale),
            after: money.format(after, locale),
            saving: money.format(saving, locale),
          })}
        </p>
      )}
    </div>
  );
}

/** One action as a full button and the sentence saying what it changes and how to undo it. */
function ActionRow({
  action,
  effect,
  primary = false,
}: {
  action: FindingAction;
  effect: string;
  primary?: boolean;
}) {
  const variant = primary ? "default" : "outline";
  const tone = action.destructive && "text-destructive hover:text-destructive";
  return (
    <div className="grid gap-x-3 gap-y-1 @md:grid-cols-[10rem_minmax(0,1fr)] @md:items-center">
      {action.href !== undefined ? (
        <Button asChild variant={variant} size="sm" className={cn("w-full", tone)}>
          <Link href={action.href}>{action.label}</Link>
        </Button>
      ) : (
        <Button
          type="button"
          variant={variant}
          size="sm"
          className={cn("w-full", tone)}
          onClick={action.onSelect}
        >
          {action.label}
        </Button>
      )}
      <p className="text-muted-foreground text-xs">{effect}</p>
    </div>
  );
}

/** Keep it, Remind me later and Never, with what each leaves of a planned action. */
function Decisions({ item, lead }: { item: HousekeepingItem; lead: HousekeepingFinding }) {
  const t = useTranslations("housekeeping.detail.actions");
  const tActions = useTranslations("housekeeping.actions");
  const locale = useLocale();
  const { remindLater, neverRemind, keeping, setKeeping, keepDialog } = useFindingDecisions(lead);
  const planned =
    item.planned_action !== null && item.planned_action.done_at === null
      ? item.planned_action
      : null;
  const kind = planned?.kind ?? "pause";
  const due =
    planned &&
    new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(planned.due_at));
  return (
    <>
      <ActionRow
        action={{ key: "keep", label: tActions("keep"), onSelect: () => setKeeping(true) }}
        effect={[
          lead.personal ? t("keepPersonal") : t("keepEffect"),
          planned && t("callsOff", { kind }),
        ]
          .filter(Boolean)
          .join(" ")}
      />
      <div className="grid gap-x-3 gap-y-1 @md:grid-cols-[10rem_minmax(0,1fr)] @md:items-center">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button type="button" variant="outline" size="sm" className="w-full">
              {tActions("remindLater")}
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            <DropdownMenuItem onSelect={() => void remindLater("1w")}>
              {tActions("remindWeek")}
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => void remindLater("1m")}>
              {tActions("remindMonth")}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <p className="text-muted-foreground text-xs">
          {[t("remindEffect"), due && t("stillHappens", { kind, date: due })]
            .filter(Boolean)
            .join(" ")}
        </p>
      </div>
      <div className="grid gap-x-3 gap-y-1 @md:grid-cols-[10rem_minmax(0,1fr)] @md:items-center">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="w-full"
          onClick={() => void neverRemind()}
        >
          {t("never")}
        </Button>
        <p className="text-muted-foreground text-xs">{t("neverEffect")}</p>
      </div>
      {keeping && keepDialog}
    </>
  );
}

/** What undoes the resource being set aside: Remind me now, Undo a Never, Stop keeping. */
function SetAside({ item, lead }: { item: HousekeepingItem; lead: HousekeepingFinding | null }) {
  const t = useTranslations("housekeeping.detail.actions");
  const th = useTranslations("housekeeping");
  const tErrors = useTranslations("errors");
  const { unsnooze, unmute, revoke } = useHousekeepingDecisions();
  const run = async (undoing: Promise<unknown>, done: string) => {
    try {
      await undoing;
      toast.success(done);
    } catch (failure) {
      toast.error(getErrorMessage(failure, tErrors));
    }
  };
  const stopKeeping = useStopKeeping((kept) =>
    run(revoke.mutateAsync(kept.id), th("kept.stopped")),
  );
  const snoozed = lead !== null && lead.snoozed_until !== null ? lead : null;
  const keep = item.keep;
  return (
    <>
      {snoozed !== null && (
        <ActionRow
          action={{
            key: "remindNow",
            label: th("hidden.remindNow"),
            onSelect: () => void run(unsnooze.mutateAsync(snoozed.id), th("unmuted")),
          }}
          effect={t("remindNowEffect")}
        />
      )}
      {item.muted && (
        <ActionRow
          action={{
            key: "unmute",
            label: th("usage.unmute"),
            onSelect: () =>
              void run(
                unmute.mutateAsync({
                  resourceType: item.resource_type,
                  resourceId: item.resource_id,
                }),
                th("unmuted"),
              ),
          }}
          effect={t("unmuteEffect")}
        />
      )}
      {keep !== null && (
        <ActionRow
          action={{
            key: "stopKeeping",
            label: th("kept.stop"),
            onSelect: () => stopKeeping.request(keep),
          }}
          effect={t("stopKeepingEffect")}
        />
      )}
      {stopKeeping.confirm}
    </>
  );
}

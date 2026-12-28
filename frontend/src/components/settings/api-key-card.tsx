"use client";

import { KeyRound } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import {
  FindingActions,
  FindingBadge,
  PlannedActionBadge,
  PlannedActionMenu,
  type FindingAction,
} from "@/components/housekeeping";
import { Badge, Button } from "@/components/ui";
import type { HousekeepingFinding, PlannedPause } from "@/lib/housekeeping-api";
import { formatDate } from "@/lib/utils";
import type { ApiKey, ApiKeyStatus } from "@/types/api-keys";

export const STATUS_VARIANT: Record<ApiKeyStatus, "success" | "warning" | "destructive"> = {
  active: "success",
  expired: "warning",
  revoked: "destructive",
};

/** How long a key has gone unused and who created it, under its review badge. */
export function KeyUsage({ apiKey: key }: { apiKey: ApiKey }) {
  const t = useTranslations("apiKeys");
  const locale = useLocale();
  const created = formatDate(key.created_at, locale);
  return (
    <p className="text-muted-foreground text-xs [overflow-wrap:anywhere]">
      {key.last_used_at
        ? t("usageLastUsed", {
            used: formatDate(key.last_used_at, locale),
            created,
            issuer: key.issuer_email,
          })
        : t("usageNeverUsed", { created, issuer: key.issuer_email })}
    </p>
  );
}

/** A key's review badge and usage, shown while housekeeping suggests revoking it. */
export function KeyReviewNote({
  apiKey: key,
  finding,
}: {
  apiKey: ApiKey;
  finding: HousekeepingFinding;
}) {
  return (
    <div className="mt-1.5 space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <FindingBadge finding={finding} />
        {finding.planned_action && (
          <PlannedActionBadge planned={finding.planned_action} resourceType="api_key" />
        )}
      </div>
      <KeyUsage apiKey={key} />
    </div>
  );
}

export function ApiKeyCard({
  apiKey: key,
  manages,
  canRevoke,
  onRevoke,
  review,
  planned,
}: {
  apiKey: ApiKey;
  manages: boolean;
  /** The caller's own key, or `api_keys:revoke`. */
  canRevoke: boolean;
  onRevoke: (key: ApiKey) => void;
  /** The open housekeeping suggestion about the key, and what its review menu offers. */
  review?: { finding: HousekeepingFinding; actions: FindingAction[] };
  /** The revocation housekeeping announced for a key with no suggestion of the reader's. */
  planned?: { revocation: PlannedPause; mine: boolean };
}) {
  const t = useTranslations("apiKeys");
  const locale = useLocale();
  return (
    <li className="min-w-0 rounded-xl border p-4">
      <div className="flex items-start gap-3">
        <span className="bg-muted text-muted-foreground grid size-9 shrink-0 place-items-center rounded-lg">
          <KeyRound className="size-4" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold [overflow-wrap:anywhere]">{key.name}</h3>
          <p className="text-muted-foreground mt-1 font-mono text-xs">{key.prefix}…</p>
          {review && <KeyReviewNote apiKey={key} finding={review.finding} />}
          {!review && planned && (
            <div className="mt-1.5">
              <PlannedActionMenu planned={planned.revocation} personal={planned.mine} />
            </div>
          )}
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Badge variant={STATUS_VARIANT[key.status]}>{t(`state.${key.status}`)}</Badge>
        <span className="text-muted-foreground text-xs">
          {t("scopeCount", { count: key.scopes.length })}
        </span>
      </div>
      <dl className="mt-3 grid gap-2 text-xs">
        {manages && (
          <div className="space-y-0.5">
            <dt className="text-muted-foreground">{t("issuer")}</dt>
            <dd className="[overflow-wrap:anywhere]">{key.issuer_email}</dd>
          </div>
        )}
        <div className="flex flex-wrap justify-between gap-x-3 gap-y-1">
          <dt className="text-muted-foreground">{t("expires")}</dt>
          <dd>{key.expires_at ? formatDate(key.expires_at, locale) : t("noExpiry")}</dd>
        </div>
        <div className="flex flex-wrap justify-between gap-x-3 gap-y-1">
          <dt className="text-muted-foreground">{t("lastUsed")}</dt>
          <dd>{key.last_used_at ? formatDate(key.last_used_at, locale) : t("never")}</dd>
        </div>
      </dl>
      {review ? (
        <div className="mt-4 flex justify-end">
          <FindingActions finding={review.finding} actions={review.actions} />
        </div>
      ) : (
        key.status === "active" &&
        canRevoke && (
          <Button className="mt-4 w-full" size="sm" variant="outline" onClick={() => onRevoke(key)}>
            {t("revoke")}
          </Button>
        )
      )}
    </li>
  );
}
